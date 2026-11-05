"""
MusicBrainz work enrichment for the Metadata Controller.

Provides the WorkEnrichmentMixin, mixed into the MetaDataController, which fills the empty
fields of library works in from MusicBrainz: their type, year, language, catalog numbers, key
and composers. Every library work is a MusicBrainz work, found through its own
MusicBrainz id. The composers MusicBrainz names for a work without any are taken from the
library's own artists, and are credited on its tracks without a composer too.

Library works that turn out to be the same MusicBrainz work are merged into the one with
the most tracks. A work gets linked to the library works MusicBrainz lists as its
originals or arrangements, and a part of a larger work, such as an aria or a movement, to
the work right above it, such as the act of an opera; a typed work below no typed level,
such as a concerto of a set, only when the library has that work. A level the library
lacks is added without tracks, named in the user's language, together with the levels above
it up to the topmost typed one, or up to the top when none is typed.
A work looked up for the first time, and a level added, takes in the library works
MusicBrainz lists as its parts, such as the pieces of a set, and a part whose parent is
further up its MusicBrainz hierarchy moves under the level right above it.

A work looked up for the first time takes its MusicBrainz name, in the user's language, and
lists the catalog numbers in its name first.
A work refreshed by hand is looked up again as on its first lookup, taking MusicBrainz's
current name, version, type, year, language, key, catalog numbers, parent, parts and
arrangements; a work MusicBrainz merged into another takes the other's id.
"""

from __future__ import annotations

import logging
import re
from time import time
from typing import TYPE_CHECKING

from music_assistant_models.enums import ExternalID, MediaType
from music_assistant_models.errors import InvalidDataError, MediaNotFoundError
from music_assistant_models.helpers import create_safe_string
from music_assistant_models.media_items import Artist, ItemMapping, UniqueList, Work
from music_assistant_models.media_items.metadata import MediaItemMetadata

from music_assistant.constants import (
    DB_TABLE_EXTERNAL_ID_LOOKUP,
    DB_TABLE_WORKS,
)
from music_assistant.helpers.compare import is_named_by
from music_assistant.helpers.work_titles import parse_catalog_numbers
from music_assistant.providers.musicbrainz.provider import MusicbrainzProvider

from .constants import MAX_MUSICBRAINZ_WORK_DEPTH
from .helpers import fill_artist_from_musicbrainz, musicbrainz_work_name

if TYPE_CHECKING:
    from collections.abc import Sequence

    from music_assistant_models.media_items import Album

    from music_assistant import MusicAssistant
    from music_assistant.providers.musicbrainz.models import (
        MusicBrainzArtist,
        MusicBrainzRelation,
        MusicBrainzWork,
    )


class WorkEnrichmentMixin:
    """
    MusicBrainz work enrichment for the MetaDataController.

    Expects to be mixed with a class providing ``mass``, ``logger``, ``preferred_language``,
    ``musicbrainz`` and ``_follow_merged_id``.
    """

    if TYPE_CHECKING:
        mass: MusicAssistant
        logger: logging.Logger

        @property
        def preferred_language(self) -> str: ...  # noqa: D102

        @property
        def musicbrainz(self) -> MusicbrainzProvider | None: ...  # noqa: D102

        async def _follow_merged_id(self, item: Album | Artist | Work, mbid: str) -> None: ...

    async def refresh_work_tree(self, work: Work) -> Work:
        """
        Look a library work and all the works of its tree up on MusicBrainz again, read fresh.

        The tree is the work's top work in the library and every library work under it. Each
        takes MusicBrainz's current data as on its first lookup.

        :param work: The library work, at any level of its tree.
        :return: The work as it is in the library afterwards, or the work given when it left.
        """
        works = self.mass.music.works
        top, seen = work, {work.item_id}
        while top.parent_work and top.parent_work.item_id not in seen:
            seen.add(top.parent_work.item_id)
            top = await works.get_library_item(top.parent_work.item_id)
        result: Work | None = None
        # a part can move to another parent or leave its old parent empty, so the whole
        # tree is read again to keep every level in step with MusicBrainz
        pending, done = [int(top.item_id)], set[int]()
        # the works of a tree share the works above them, so each is fetched once
        fetched_works: dict[str, MusicBrainzWork | None] = {}
        while pending:
            if (work_id := pending.pop(0)) in done:
                continue
            done.add(work_id)
            try:
                reloaded = await self._link_work_to_musicbrainz(
                    await works.get_library_item(work_id),
                    reload=True,
                    force_refresh=True,
                    fetched_works=fetched_works,
                )
            except MediaNotFoundError:
                # merged into another work or emptied earlier in the reload
                continue
            if str(work_id) == work.item_id:
                result = reloaded
            pending.extend(int(x.item_id) for x in reloaded.parts)
        try:
            return await works.get_library_item((result or work).item_id)
        except MediaNotFoundError:
            return work

    async def _link_work_to_musicbrainz(
        self,
        work: Work,
        reload: bool = False,
        force_refresh: bool = False,
        fetched_works: dict[str, MusicBrainzWork | None] | None = None,
    ) -> Work:
        """Look a library work up on MusicBrainz, as on its first lookup when reloaded."""
        if not (musicbrainz := self.musicbrainz):
            return work
        works = self.mass.music.works
        first_lookup = reload or not work.metadata.last_musicbrainz_lookup
        hierarchy = await self._musicbrainz_work_hierarchy(
            musicbrainz, work, force_refresh, fetched_works
        )
        if not hierarchy:
            work.metadata.last_musicbrainz_lookup = int(time())
            await works.update_item_in_library(work.item_id, work)
            return work
        given = work
        # MusicBrainz answers a merged work's old id with the work it was merged into
        await self._follow_merged_id(work, hierarchy[0].id)
        # the caller reads the outcome off the work it passed in, which a merge may remove
        _fill_work_from_musicbrainz(work, hierarchy, reload)
        if survivor := await self._merge_duplicate_works(work, hierarchy[0].id):
            work = survivor
            _fill_work_from_musicbrainz(work, hierarchy, reload)
        mb_composers = _composer_relations(hierarchy)
        new_composers: list[Artist] = []
        if not work.composers or await self._has_other_composers(work, mb_composers):
            new_composers = await self._get_library_composers(mb_composers)
        if new_composers:
            await works.set_composers(int(work.item_id), new_composers)
            work.composers = UniqueList(new_composers)
        moved_from = await self._set_parent_work(musicbrainz, work, hierarchy, reload)
        # a library update keeps the parent a work has, so a move is stored with the work
        await works.update_from_musicbrainz(work, replace=reload, parent=moved_from is not None)
        if first_lookup:
            await self._take_musicbrainz_name(work, hierarchy, reload)
        await self._link_arrangements(int(work.item_id), hierarchy[0], replace=reload)
        if moved_from:
            await works.remove_if_empty(moved_from.item_id)
        if first_lookup:
            await self._adopt_parts(int(work.item_id), hierarchy)
        if not new_composers:
            await self._identify_sole_composer(musicbrainz, work, mb_composers, force_refresh)
        # read again, as the composers may have been merged above
        work = await works.get_library_item(work.item_id)
        await self.mass.music.classification.set_composer_periods(
            int(x.item_id) for x in work.composers
        )
        # marked once every step is done, so a lookup cut short is done again on the next run
        looked_up = int(time())
        given.metadata.last_musicbrainz_lookup = work.metadata.last_musicbrainz_lookup = looked_up
        await works.mark_musicbrainz_lookup(int(work.item_id), looked_up)
        # a work replaces the composers of its tracks only once it is marked
        await self.mass.music.tracks.credit_work_composers(int(work.item_id))
        return work

    async def _has_other_composers(
        self, work: Work, mb_composers: Sequence[MusicBrainzRelation]
    ) -> bool:
        """Return whether MusicBrainz has other composers for a work than streaming services."""
        mb_artists = [x.artist for x in mb_composers if x.artist]
        if not mb_artists:
            return False
        for composer in work.composers:
            artist = await self.mass.music.artists.get_library_item(composer.item_id)
            if any(artist.mbid == x.id or is_named_by(artist.name, x) for x in mb_artists):
                return False
        return not await self.mass.music.tracks.has_own_composer_credit(int(work.item_id))

    async def _set_parent_work(
        self,
        musicbrainz: MusicbrainzProvider,
        work: Work,
        hierarchy: Sequence[MusicBrainzWork],
        reload: bool,
    ) -> Work | None:
        """Give a work its parent as MusicBrainz has it, return the parent it moved away from."""
        old_parent = (
            await self.mass.music.works.get_library_item(work.parent_work.item_id)
            if work.parent_work
            else None
        )
        levels = await self._parent_levels(hierarchy)
        # a level further up the work's own hierarchy gives way to the one right above it
        if levels and (
            not old_parent or reload or _gives_way_to_musicbrainz(old_parent, hierarchy)
        ):
            parent = await self._get_or_add_parent_work(musicbrainz, levels, work)
            work.parent_work = ItemMapping.from_item(parent)
            return old_parent if old_parent and old_parent.item_id != parent.item_id else None
        if reload and old_parent:
            work.parent_work = None
            return old_parent
        return None

    async def _musicbrainz_work_hierarchy(
        self,
        musicbrainz: MusicbrainzProvider,
        work: Work,
        force_refresh: bool,
        fetched_works: dict[str, MusicBrainzWork | None] | None = None,
    ) -> list[MusicBrainzWork]:
        """Return the MusicBrainz work a library work is and the works above it, or nothing."""
        if not work.mbid or not (
            mb_work := await self._get_work_details(
                musicbrainz, work.mbid, force_refresh, fetched_works
            )
        ):
            return []
        return await self._with_parent_works(musicbrainz, mb_work, force_refresh, fetched_works)

    async def _get_work_details(
        self,
        musicbrainz: MusicbrainzProvider,
        work_id: str,
        force_refresh: bool,
        fetched_works: dict[str, MusicBrainzWork | None] | None = None,
    ) -> MusicBrainzWork | None:
        """Get a MusicBrainz work with its relations, from the works fetched so far if it is there."""
        if fetched_works is not None and work_id in fetched_works:
            return fetched_works[work_id]
        async with self.mass.cache.handle_refresh(force_refresh):
            details = await musicbrainz.get_work_details(work_id)
        if fetched_works is not None:
            fetched_works[work_id] = details
        return details

    async def _parent_levels(self, hierarchy: Sequence[MusicBrainzWork]) -> list[MusicBrainzWork]:
        """Return the levels above a work that are to be library works, the level right above first."""
        # up to the topmost level with a type, or to the top when none has one
        typed = [index for index, mb_work in enumerate(hierarchy) if mb_work.type]
        end = typed[-1] + 1 if typed else len(hierarchy)
        # the level above that, such as the set of a concerto, only when the library has it
        if end < len(hierarchy) and await self.mass.music.works.get_library_item_by_external_id(
            hierarchy[end].id, ExternalID.MB_WORK
        ):
            end += 1
        return list(hierarchy[1:end])

    async def _adopt_parts(
        self,
        work_id: int,
        hierarchy: Sequence[MusicBrainzWork],
        child_id: int | None = None,
    ) -> None:
        """Move the library works MusicBrainz lists as parts of a work under it, except the child."""
        if not (part_ids := _part_ids(hierarchy[0])):
            return
        works = self.mass.music.works
        rows = await self.mass.music.database.get_rows_from_query(
            f"SELECT item_id FROM {DB_TABLE_WORKS} w WHERE item_id NOT IN :skip_ids "
            f"AND EXISTS (SELECT 1 FROM {DB_TABLE_EXTERNAL_ID_LOOKUP} e "
            "WHERE e.media_type = :media_type AND e.item_id = w.item_id "
            "AND e.external_id_type = :id_type AND e.external_id IN :part_ids)",
            {
                "skip_ids": [x for x in (work_id, child_id) if x is not None],
                "media_type": MediaType.WORK.value,
                "id_type": ExternalID.MB_WORK.value,
                "part_ids": sorted(part_ids),
            },
            limit=0,
        )
        for row in rows:
            sibling = await works.get_library_item(row["item_id"])
            if sibling.mbid in part_ids:
                await works.set_parent_work(int(sibling.item_id), work_id)
                if sibling.parent_work and int(sibling.parent_work.item_id) != work_id:
                    await works.remove_if_empty(sibling.parent_work.item_id)

    async def _with_parent_works(
        self,
        musicbrainz: MusicbrainzProvider,
        mb_work: MusicBrainzWork,
        force_refresh: bool,
        fetched_works: dict[str, MusicBrainzWork | None] | None = None,
    ) -> list[MusicBrainzWork]:
        """Return a MusicBrainz work followed by the works it is a part of, top-level last."""
        hierarchy = [mb_work]
        while (
            len(hierarchy) <= MAX_MUSICBRAINZ_WORK_DEPTH
            and (parent := await self._parent_to_follow(hierarchy[-1]))
            and parent.work
        ):
            if not (
                parent_work := await self._get_work_details(
                    musicbrainz, parent.work.id, force_refresh, fetched_works
                )
            ):
                break
            hierarchy.append(parent_work)
        return hierarchy

    async def _parent_to_follow(self, mb_work: MusicBrainzWork) -> MusicBrainzRelation | None:
        """Return the relation to the work a MusicBrainz work is a part of, if any."""
        relations = mb_work.parent_relations
        if len(relations) < 2:
            return mb_work.parent_relation
        # the one the library has comes first, then the one that is not an edition or version
        for relation in relations:
            if await self._get_library_work_id(relation):
                return relation
        return next((x for x in relations if x.work and not x.work.disambiguation), relations[0])

    async def _merge_duplicate_works(self, work: Work, mbid: str) -> Work | None:
        """Merge the library works that are a given MusicBrainz work, return the survivor if any."""
        works = self.mass.music.works
        if (
            survivor_id := await works.merge_library_works_by_mbid(int(work.item_id), mbid)
        ) is None:
            return None
        return await works.get_library_item(survivor_id)

    async def _get_or_add_parent_work(
        self, musicbrainz: MusicbrainzProvider, levels: Sequence[MusicBrainzWork], child: Work
    ) -> Work:
        """Return the library work of the first given level, adding the levels the library lacks."""
        mb_work = levels[0]
        works = self.mass.music.works
        if holder := await works.get_library_item_by_external_id(mb_work.id, ExternalID.MB_WORK):
            return holder
        grandparent = (
            await self._get_or_add_parent_work(musicbrainz, levels[1:], child)
            if len(levels) > 1
            else None
        )
        parent = Work(
            item_id=mb_work.id,
            provider="musicbrainz",
            name=musicbrainz_work_name(mb_work, self.preferred_language),
            provider_mappings=set(),
            # filled in right here, so the link run need not look it up again
            metadata=MediaItemMetadata(last_musicbrainz_lookup=int(time())),
            composers=UniqueList(
                await self._get_library_composers(mb_work.composer_relations) or child.composers
            ),
            parent_work=ItemMapping.from_item(grandparent) if grandparent else None,
        )
        _fill_work_from_musicbrainz(parent, levels)
        added = await works.create_library_item(parent)
        await self._link_arrangements(int(added.item_id), mb_work)
        await self._adopt_parts(int(added.item_id), levels, int(child.item_id))
        return added

    async def _link_arrangements(
        self, work_id: int, mb_work: MusicBrainzWork, replace: bool = False
    ) -> None:
        """Link a work to the library works MusicBrainz names as its originals or arrangements."""
        works = self.mass.music.works
        if replace:
            await works.remove_arrangement_links(work_id)
        for relation in mb_work.arrangement_of_relations:
            if original_id := await self._get_library_work_id(relation):
                await works.add_arrangement(work_id, original_id)
        for relation in mb_work.arrangement_relations:
            if arrangement_id := await self._get_library_work_id(relation):
                await works.add_arrangement(arrangement_id, work_id)

    async def _get_library_work_id(self, relation: MusicBrainzRelation) -> int | None:
        """Return the id of the library work a MusicBrainz work relation points at, if any."""
        if not relation.work:
            return None
        work = await self.mass.music.works.get_library_item_by_external_id(
            relation.work.id, ExternalID.MB_WORK
        )
        return int(work.item_id) if work else None

    async def _take_musicbrainz_name(
        self, work: Work, hierarchy: Sequence[MusicBrainzWork], reload: bool = False
    ) -> None:
        """Give a work its MusicBrainz name and the catalog numbers that go with it."""
        mb_work = hierarchy[0]
        named = musicbrainz_work_name(mb_work, self.preferred_language)
        numbers = _catalog_numbers(mb_work, named) or _named_catalog_numbers(named, hierarchy[1:])
        # a file's tag can give a part the number of the work it belongs to
        keeps_numbers = bool(mb_work.catalog_numbers) or numbers == work.catalog_numbers
        if named == work.name and keeps_numbers and not reload:
            return
        await self.mass.music.works.rename_library_work(int(work.item_id), named, numbers)

    async def _get_library_composers(
        self, mb_composers: Sequence[MusicBrainzRelation]
    ) -> list[Artist]:
        """Return the library artists of MusicBrainz composers, leaving out those it lacks."""
        return [
            artist
            for relation in mb_composers
            if relation.artist and (artist := await self._get_library_composer(relation.artist))
        ]

    async def _get_library_composer(self, mb_artist: MusicBrainzArtist) -> Artist | None:
        """Return the library artist of a MusicBrainz composer, None when the library has none."""
        # the library's own match, by the MusicBrainz id first and else by the exact name
        return await self.mass.music.artists.get_library_item_by_match(
            Artist(
                item_id=mb_artist.id,
                provider="musicbrainz",
                name=mb_artist.name,
                sort_name=mb_artist.sort_name,
                provider_mappings=set(),
                external_ids={(ExternalID.MB_ARTIST, mb_artist.id)},
            )
        )

    async def _identify_sole_composer(
        self,
        musicbrainz: MusicbrainzProvider,
        work: Work,
        mb_composers: Sequence[MusicBrainzRelation],
        force_refresh: bool,
    ) -> None:
        """Give a work's only composer the only MusicBrainz composer's id and life dates."""
        if len(work.composers) != 1 or len(mb_composers) != 1 or not mb_composers[0].artist:
            return
        mb_artist = mb_composers[0].artist
        artists = self.mass.music.artists
        artist = await artists.get_library_item(work.composers[0].item_id)
        if artist.mbid or not is_named_by(artist.name, mb_artist):
            return
        try:
            # a forced refresh asks MusicBrainz again, rather than reading a cached result
            async with self.mass.cache.handle_refresh(force_refresh):
                details = await musicbrainz.get_artist_details(mb_artist.id)
        except InvalidDataError:
            details = None
        artist.mbid = mb_artist.id
        if details:
            fill_artist_from_musicbrainz(artist, details)
        await artists.update_item_in_library(artist.item_id, artist)
        # the oldest of the artists sharing the id survives
        await artists.merge_library_artists_by_mbid(int(artist.item_id), mb_artist.id)


def _fill_work_from_musicbrainz(
    work: Work, hierarchy: Sequence[MusicBrainzWork], replace: bool = False
) -> None:
    """Fill a work in from its MusicBrainz work, listed first, and the works above it."""
    mb_work = hierarchy[0]
    if not work.mbid:
        work.mbid = mb_work.id
    # the note MusicBrainz tells same-named works apart by
    work.version = mb_work.disambiguation or ""
    if work.work_type is None or replace:
        # a part, such as an aria, is typed by the work it belongs to, such as an opera
        work.work_type = (
            next((x.work_type for x in reversed(hierarchy) if x.work_type), None) or work.work_type
        )
    if replace:
        work.composition_year = mb_work.composition_year or work.composition_year
        work.language = mb_work.language or work.language
        work.musical_key = mb_work.musical_key or work.musical_key
    else:
        work.composition_year = work.composition_year or mb_work.composition_year
        work.language = work.language or mb_work.language
        work.musical_key = work.musical_key or mb_work.musical_key
    if not work.catalog_numbers:
        work.catalog_numbers = _catalog_numbers(mb_work, work.name) or _named_catalog_numbers(
            work.name, hierarchy[1:]
        )


def _gives_way_to_musicbrainz(parent: Work, hierarchy: Sequence[MusicBrainzWork]) -> bool:
    """Return whether a work's parent is to make way for the parent MusicBrainz names."""
    # a level further up the work's own hierarchy gives way to the levels below it
    return parent.mbid in {x.id for x in hierarchy[2:]}


def _catalog_numbers(mb_work: MusicBrainzWork, name: str) -> list[str]:
    """Return the catalog numbers of a MusicBrainz work, those in the given name of it first."""
    named = {create_safe_string(x, True, True) for x in parse_catalog_numbers(name)}
    return sorted(
        mb_work.catalog_numbers, key=lambda x: create_safe_string(x, True, True) not in named
    )


def _named_catalog_numbers(name: str, above: Sequence[MusicBrainzWork]) -> list[str]:
    """Return the catalog numbers a work's name has of the work itself, not of those above it."""
    # parts, such as acts, show the numbers of the works above them without having them
    named_above = {
        create_safe_string(x, True, True)
        for level in above
        for x in parse_catalog_numbers(level.title)
    }
    return [
        x
        for x in parse_catalog_numbers(name)
        if create_safe_string(x, True, True) not in named_above
        # the start of a range, as in "HWV 348-350", numbers no single work
        and not re.search(rf"{re.escape(x)}\s*[-\u2010\u2013]\s*\d", name)
    ]


def _part_ids(mb_work: MusicBrainzWork) -> set[str]:
    """Return the MusicBrainz ids of the works MusicBrainz lists as parts of a work."""
    return {x.work.id for x in mb_work.part_relations if x.work}


def _composer_relations(hierarchy: Sequence[MusicBrainzWork]) -> list[MusicBrainzRelation]:
    """Return the composer relations of the lowest work in a hierarchy that has any."""
    return next((x.composer_relations for x in hierarchy if x.composer_relations), [])
