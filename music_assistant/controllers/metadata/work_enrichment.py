"""
MusicBrainz work enrichment for the Metadata Controller.

Provides the WorkEnrichmentMixin, mixed into the MetaDataController, which fills library works
in from MusicBrainz: their details, composers, movements, arrangements and the works they are
part of. Library works that turn out to be the same MusicBrainz work are merged.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import replace
from time import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from music_assistant_models.enums import ExternalID, MediaType
from music_assistant_models.errors import InvalidDataError, MediaNotFoundError
from music_assistant_models.helpers import create_safe_string
from music_assistant_models.media_items import Artist, ItemMapping, UniqueList, Work
from music_assistant_models.media_items.metadata import MediaItemMetadata

from music_assistant.constants import (
    DB_TABLE_EXTERNAL_ID_LOOKUP,
    DB_TABLE_TRACKS,
    DB_TABLE_WORKS,
)
from music_assistant.controllers.music.composer_credits import split_joined_composer_credits
from music_assistant.controllers.music.helpers import group_piece, provider_mappings_from_urls
from music_assistant.helpers.compare import compare_strings, is_named_by
from music_assistant.helpers.logging import log_once
from music_assistant.helpers.work_titles import (
    parent_work_name,
    parse_catalog_numbers,
    part_label,
    part_name,
    split_movement_title,
    without_movement_number,
    without_part_subtitle,
)
from music_assistant.providers.musicbrainz.constants import GROUP_ARTIST_TYPES, MUSICBRAINZ_WEB_URL
from music_assistant.providers.musicbrainz.provider import MusicbrainzProvider, relation_urls

from .constants import MAX_MUSICBRAINZ_WORK_DEPTH, MUSICBRAINZ_LINK_DOMAINS
from .helpers import (
    fill_artist_from_musicbrainz,
    is_latin,
    musicbrainz_name,
    musicbrainz_work_name,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Hashable, Sequence

    from music_assistant_models.media_items import Album, MediaItemType, WorkMovement

    from music_assistant import MusicAssistant
    from music_assistant.providers.musicbrainz.models import (
        MusicBrainzArtist,
        MusicBrainzRelation,
        MusicBrainzWork,
    )


class WorkEnrichmentMixin:
    """
    MusicBrainz work enrichment for the MetaDataController.

    Expects to be mixed with a class providing ``mass``, ``logger``, ``_logged_hints``,
    ``preferred_language``, ``schedule_update_metadata``, ``musicbrainz``,
    ``_follow_merged_id`` and ``_name_after_musicbrainz``.
    """

    if TYPE_CHECKING:
        mass: MusicAssistant
        logger: logging.Logger
        _logged_hints: set[Hashable]

        @property
        def preferred_language(self) -> str: ...  # noqa: D102

        def schedule_update_metadata(self, item: MediaItemType) -> None: ...  # noqa: D102

        @property
        def musicbrainz(self) -> MusicbrainzProvider | None: ...  # noqa: D102

        async def _follow_merged_id(self, item: Album | Artist | Work, mbid: str) -> None: ...

        async def _name_after_musicbrainz(
            self, artist: Artist, details: MusicBrainzArtist
        ) -> bool: ...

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
        """
        Fill the empty fields of a library work in from MusicBrainz and mark it looked up.

        :param work: The library work.
        :param reload: Look it up again as on its first lookup, replacing what MusicBrainz
            gives now.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        :param fetched_works: The MusicBrainz works fetched so far in a refresh, by id, read
            first and added to.
        :return: The library work, or the work it merged into.
        """
        if not (musicbrainz := self.musicbrainz):
            return work
        works = self.mass.music.works
        first_lookup = reload or not work.metadata.last_musicbrainz_lookup
        newly_linked = not (reload or work.metadata.last_musicbrainz_lookup)
        hierarchy = await self._musicbrainz_work_hierarchy(
            musicbrainz, work, force_refresh, fetched_works
        )
        if not hierarchy:
            work.metadata.last_musicbrainz_lookup = int(time())
            await works.update_item_in_library(work.item_id, work)
            return work
        given = work
        self._log_part_without_parent(hierarchy[0])
        # MusicBrainz answers a merged work's old id with the work it was merged into
        await self._follow_merged_id(work, hierarchy[0].id)
        # the caller reads the outcome off the work it passed in, which a merge may remove
        _fill_work_from_musicbrainz(work, hierarchy, reload)
        if survivor := await self._merge_duplicate_works(work, hierarchy[0].id):
            work = survivor
            _fill_work_from_musicbrainz(work, hierarchy, reload)
        if first_lookup or not work.metadata.movements:
            # the pieces stored under its groups, such as the scenes of a number, stay
            pieces = [x for x in work.metadata.movements or [] if x.parent is not None]
            work.metadata.movements = [
                *await self._shown_movements(
                    musicbrainz, hierarchy[0], force_refresh, fetched_works
                ),
                *pieces,
            ] or None
        new_composers: list[Artist] = []
        if not work.composers:
            new_composers = await self._get_library_composers(
                _composer_relations(hierarchy), force_refresh
            )
            work.composers = UniqueList(new_composers)
        moved_from = await self._set_parent_work(
            musicbrainz, work, hierarchy, reload, force_refresh, fetched_works
        )
        # a library update keeps the parent a work has, so a move is stored with the work, and it
        # adds to the movements a work has, so on a first lookup these are replaced
        await works.update_from_musicbrainz(
            work, replace=reload, parent=moved_from is not None, movements=first_lookup
        )
        if first_lookup:
            await self._take_musicbrainz_name(work, hierarchy[0], reload)
        await self._link_arrangements(int(work.item_id), hierarchy[0], replace=reload)
        if moved_from:
            await works.remove_if_empty(moved_from.item_id)
        if first_lookup:
            await self._adopt_parts(
                musicbrainz, int(work.item_id), hierarchy, force_refresh, fetched_works
            )
        mb_composers = _composer_relations(hierarchy)
        if new_composers:
            await self.mass.music.tracks.credit_work_composers(int(work.item_id))
        elif not await self._replace_namesake_composers(work, mb_composers, force_refresh):
            await self._identify_sole_composer(musicbrainz, work, mb_composers, force_refresh)
        # read again, as the composers may have been replaced or merged above
        work = await works.get_library_item(work.item_id)
        await self.mass.music.classification.set_composer_periods(
            int(x.item_id) for x in work.composers
        )
        if reload:
            await self._number_movement_tracks(work)
        await self._move_movement_tracks(musicbrainz, work, hierarchy, force_refresh, fetched_works)
        # marked once every step is done, so a lookup cut short is done again on the next run
        looked_up = int(time())
        given.metadata.last_musicbrainz_lookup = work.metadata.last_musicbrainz_lookup = looked_up
        await works.mark_musicbrainz_lookup(int(work.item_id), looked_up)
        # a reload is part of a refresh of the work, which updates its metadata itself
        if newly_linked and work.mbid:
            self.schedule_update_metadata(work)
        return work

    async def _set_parent_work(
        self,
        musicbrainz: MusicbrainzProvider,
        work: Work,
        hierarchy: Sequence[MusicBrainzWork],
        reload: bool,
        force_refresh: bool,
        fetched_works: dict[str, MusicBrainzWork | None] | None = None,
    ) -> Work | None:
        """
        Give a work the library work of the MusicBrainz level above it as its parent.

        A level further up the work's own hierarchy gives way to MusicBrainz's level right above
        it. On a reload MusicBrainz's level always wins, and a work MusicBrainz no longer has as a
        part of another loses its parent.

        :param musicbrainz: The MusicBrainz provider.
        :param work: The library work, given its new parent.
        :param hierarchy: The work's MusicBrainz work followed by the works above it.
        :param reload: Whether the work is looked up again.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        :param fetched_works: The MusicBrainz works fetched so far in a refresh, by id, read
            first and added to.
        :return: The parent the work moved away from, if any.
        """
        old_parent = (
            await self.mass.music.works.get_library_item(work.parent_work.item_id)
            if work.parent_work
            else None
        )
        levels = await self._parent_levels(hierarchy)
        if levels and (
            not old_parent or reload or _gives_way_to_musicbrainz(old_parent, hierarchy)
        ):
            parent = await self._get_or_add_parent_work(
                musicbrainz, levels, work, force_refresh, fetched_works
            )
            work.parent_work = ItemMapping.from_item(parent)
            return old_parent if old_parent and old_parent.item_id != parent.item_id else None
        if reload and old_parent:
            work.parent_work = None
            return old_parent
        return None

    async def _add_track_work(
        self, track_id: str, work_ids: Collection[str], force_refresh: bool = False
    ) -> None:
        """
        Give a classical library track without a work the work its MusicBrainz work ids name.

        A work the library lacks is added from MusicBrainz, named in the user's language, and
        filled in right away. A track that stays on the work its one id names has no movement
        number or name. A track performing several parts of one work, such as the arias of an
        act, becomes a recording of that work without a movement number. A track performing
        parts of different works is left without one.

        :param track_id: Library id of the track.
        :param work_ids: The MusicBrainz ids of the works the track performs, from a source
            that identifies its recording reliably.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        """
        if not work_ids or not (musicbrainz := self.musicbrainz):
            return
        tracks, works = self.mass.music.tracks, self.mass.music.works
        track = await tracks.get_library_item(track_id)
        if track.work or not track.is_classical:
            return
        if not (work_id := await self._work_of_parts(musicbrainz, work_ids, force_refresh)):
            return
        if len(work_ids) > 1:
            track.movement_number = None
            await tracks.set_movement_number(int(track.item_id), None)
        if work := await works.get_library_item_by_external_id(work_id, ExternalID.MB_WORK):
            track.work = ItemMapping.from_item(work)
            await tracks.update_item_in_library(track.item_id, track)
            # a movement's tracks belong on the work above it; a work without a parent yet
            # has them moved there once it gets one
            if work.parent_work:
                await self._move_movement_tracks(
                    musicbrainz,
                    work,
                    await self._musicbrainz_work_hierarchy(musicbrainz, work, force_refresh),
                    force_refresh,
                )
        else:
            try:
                mb_work = await self._get_work_details(musicbrainz, work_id, force_refresh)
            except InvalidDataError:
                return
            if not mb_work:
                return
            track.work = Work(
                item_id=mb_work.id,
                provider="musicbrainz",
                name=musicbrainz_work_name(mb_work, self.preferred_language),
                provider_mappings=set(),
                external_ids={(ExternalID.MB_WORK, mb_work.id)},
                composers=UniqueList(track.composers),
            )
            await tracks.update_item_in_library(track.item_id, track)
            if (stored := await tracks.get_library_item(track.item_id)).work:
                await self._link_work_to_musicbrainz(
                    await works.get_library_item(stored.work.item_id), force_refresh=force_refresh
                )
        if len(work_ids) == 1 and (stored := await tracks.get_library_item(track.item_id)).work:
            named = await works.get_library_items_by_external_id(
                work_id, ExternalID.MB_WORK, limit=None
            )
            # a track left on the work its id names performs that work, not a movement its
            # title names
            if stored.work.item_id in {x.item_id for x in named}:
                await tracks.set_work(int(stored.item_id), int(stored.work.item_id))

    async def _work_of_parts(
        self, musicbrainz: MusicbrainzProvider, work_ids: Collection[str], force_refresh: bool
    ) -> str | None:
        """
        Return the MusicBrainz id of the one work the given MusicBrainz works are, or are parts of.

        That is the work itself for a single id. Several ids name the work right above each of
        them, or one of them when the others are its parts; a work and one of its parts, as tags
        name a movement together with its work, name that part. Ids under different works name
        none.

        :param musicbrainz: The MusicBrainz provider.
        :param work_ids: The MusicBrainz ids of the works a track performs.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        """
        if len(work_ids) == 1:
            return next(iter(work_ids))
        above: dict[str, str | None] = {}
        for work_id in work_ids:
            try:
                mb_work = await self._get_work_details(musicbrainz, work_id, force_refresh)
            except InvalidDataError:
                return None
            relation = await self._parent_to_follow(mb_work) if mb_work else None
            above[work_id] = relation.work.id if relation and relation.work else None
        candidates = sorted({*above, *(x for x in above.values() if x)})
        shared = next((x for x in candidates if all(y == x or above[y] == x for y in above)), None)
        if shared in above and len(above) == 2:
            return next(x for x in above if x != shared)
        return shared

    async def _musicbrainz_work_hierarchy(
        self,
        musicbrainz: MusicbrainzProvider,
        work: Work,
        force_refresh: bool,
        fetched_works: dict[str, MusicBrainzWork | None] | None = None,
    ) -> list[MusicBrainzWork]:
        """
        Return the MusicBrainz work a library work is and the works above it, or nothing.

        :param musicbrainz: The MusicBrainz provider.
        :param work: The library work.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        :param fetched_works: The MusicBrainz works fetched so far in a refresh, by id, read
            first and added to.
        """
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
        """
        Get a MusicBrainz work with its relations, asking again when the refresh is forced.

        :param musicbrainz: The MusicBrainz provider.
        :param work_id: The MusicBrainz work id.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        :param fetched_works: The MusicBrainz works fetched so far in a refresh, by id, read
            first and added to.
        """
        if fetched_works is not None and work_id in fetched_works:
            return fetched_works[work_id]
        async with self.mass.cache.handle_refresh(force_refresh):
            details = await musicbrainz.get_work_details(work_id)
        if fetched_works is not None:
            fetched_works[work_id] = details
        return details

    async def _get_artist_details(
        self,
        musicbrainz: MusicbrainzProvider,
        mbid: str,
        force_refresh: bool,
        fetched_artists: dict[str, MusicBrainzArtist] | None = None,
    ) -> MusicBrainzArtist:
        """
        Get a MusicBrainz artist with its links, asking again when the refresh is forced.

        :param musicbrainz: The MusicBrainz provider.
        :param mbid: The MusicBrainz artist id.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        :param fetched_artists: The MusicBrainz artists fetched so far for an album, by id, read
            first and keeping the artist's.
        """
        if fetched_artists is not None and mbid in fetched_artists:
            return fetched_artists[mbid]
        async with self.mass.cache.handle_refresh(force_refresh):
            details = await musicbrainz.get_artist_details(mbid)
        if fetched_artists is not None:
            fetched_artists[mbid] = details
        return details

    async def _parent_levels(self, hierarchy: Sequence[MusicBrainzWork]) -> list[MusicBrainzWork]:
        """
        Return the levels above a work that are to be library works, the level right above first.

        The levels reach up to the topmost level with a type, or to the top when none has one.
        The level right above the topmost typed level, such as the set of a concerto, is only
        included when the library has it.

        :param hierarchy: The work's MusicBrainz work followed by the works above it.
        """
        typed = [index for index, mb_work in enumerate(hierarchy) if mb_work.type]
        end = typed[-1] + 1 if typed else len(hierarchy)
        if end < len(hierarchy) and await self.mass.music.works.get_library_item_by_external_id(
            hierarchy[end].id, ExternalID.MB_WORK
        ):
            end += 1
        return list(hierarchy[1:end])

    async def _adopt_parts(
        self,
        musicbrainz: MusicbrainzProvider,
        work_id: int,
        hierarchy: Sequence[MusicBrainzWork],
        force_refresh: bool,
        fetched_works: dict[str, MusicBrainzWork | None] | None = None,
        child_id: int | None = None,
    ) -> None:
        """
        Move the library works MusicBrainz lists as parts of the work under it.

        The tracks of a part moving under it become its movements, and a former parent left
        empty leaves the library.

        :param musicbrainz: The MusicBrainz provider.
        :param work_id: Library id of the work.
        :param hierarchy: The work's MusicBrainz work followed by the works above it.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        :param fetched_works: The MusicBrainz works fetched so far in a refresh, by id, read
            first and added to.
        :param child_id: Library id of a work that is left where it is, such as the work being
            linked below the work.
        """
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
            # the MusicBrainz work of a part is read only to move its tracks
            if sibling.mbid not in part_ids or not (
                mb_sibling := await self._get_work_details(
                    musicbrainz, sibling.mbid, force_refresh, fetched_works
                )
            ):
                continue
            await works.set_parent_work(int(sibling.item_id), work_id)
            await self._move_movement_tracks(
                musicbrainz, sibling, [mb_sibling, *hierarchy], force_refresh, fetched_works
            )
            if sibling.parent_work and int(sibling.parent_work.item_id) != work_id:
                await works.remove_if_empty(sibling.parent_work.item_id)

    async def _move_movement_tracks(
        self,
        musicbrainz: MusicbrainzProvider,
        work: Work,
        hierarchy: Sequence[MusicBrainzWork],
        force_refresh: bool,
        fetched_works: dict[str, MusicBrainzWork | None] | None = None,
    ) -> None:
        """
        Move the tracks of a movement work onto the work right above it, if the library has it.

        Only tracks performing the movement alone move, whatever works above it they also name.
        They are numbered by the movement's place in the list of parts of the work above it and
        named as the track names it, else as that list does, both without a number of their own.
        A moved track has the movement's MusicBrainz work id, as the movement it performs.
        A movement that is a group of pieces, such as a scene, leaves its pieces under it in the
        movements of the work above. The movement work leaves the library once empty.

        :param musicbrainz: The MusicBrainz provider.
        :param work: The library work.
        :param hierarchy: The work's MusicBrainz work followed by the works above it.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        :param fetched_works: The MusicBrainz works fetched so far in a refresh, by id, read
            first and added to.
        """
        if len(hierarchy) < 2:
            return
        mb_work, mb_parent = hierarchy[0], hierarchy[1]
        works = self.mass.music.works
        parent = await works.get_library_item_by_external_id(mb_parent.id, ExternalID.MB_WORK)
        if not parent or parent.item_id == work.item_id:
            return
        database = self.mass.music.database
        rows = await database.get_rows_from_query(
            f"SELECT item_id, movement_name FROM {DB_TABLE_TRACKS} t WHERE work_id = :work_id "
            f"AND NOT EXISTS (SELECT 1 FROM {DB_TABLE_EXTERNAL_ID_LOOKUP} e "
            "WHERE e.media_type = :media_type AND e.item_id = t.item_id "
            "AND e.external_id_type = :id_type AND e.external_id NOT IN :chain_ids)",
            {
                "work_id": int(work.item_id),
                "media_type": MediaType.TRACK.value,
                "id_type": ExternalID.MB_WORK.value,
                # the ids of the works above, which tags may name together with the movement
                "chain_ids": [x.id for x in hierarchy],
            },
            limit=0,
        )
        if not rows:
            return
        track_ids = [int(row["item_id"]) for row in rows]
        if movement := mb_parent.part_movement(mb_work.id):
            movement = await self._shown_movement(
                musicbrainz, mb_parent, movement, force_refresh, fetched_works
            )
        number, mb_name = (movement.number, movement.name) if movement else (None, mb_work.title)
        for row in rows:
            # the track's own name of the movement, in its language and setting sections apart
            # that MusicBrainz joins, such as a Christe within the Kyrie
            name = row["movement_name"]
            # a track linked by its file's tags lacks the movement's id, without which a move of
            # the work above would later take it on as performing that whole work
            await self.mass.music.tracks.set_work(
                int(row["item_id"]),
                int(parent.item_id),
                number,
                without_movement_number(name or mb_name),
                mb_work_id=mb_work.id,
            )
        self.logger.debug(
            'Moved %s tracks of work "%s" onto "%s"', len(rows), work.name, parent.name
        )
        if number is not None:
            await self._store_group_pieces(int(parent.item_id), number, mb_work)
        await self.mass.music.classification.update(track_ids=track_ids)
        await self.mass.music.tracks.credit_work_composers(int(parent.item_id))
        await self.mass.music.works.remove_if_empty(work.item_id)

    async def _number_movement_tracks(
        self, work: Work, track_ids: Collection[int] | None = None
    ) -> None:
        """
        Give the tracks of a work performing one movement it lists that movement's number.

        :param work: The library work, with its movements.
        :param track_ids: Library ids of the tracks of the work to number, all of them if None.
        """
        numbers = {
            x.mbid.casefold(): x.number
            for x in work.metadata.movements or []
            if x.parent is None and x.mbid
        }
        if not numbers:
            return
        database = self.mass.music.database
        rows = await database.get_rows_from_query(
            f"SELECT t.item_id, t.movement_number, e.external_id FROM {DB_TABLE_TRACKS} t "
            f"JOIN {DB_TABLE_EXTERNAL_ID_LOOKUP} e ON e.media_type = :media_type "
            "AND e.item_id = t.item_id AND e.external_id_type = :id_type "
            "WHERE t.work_id = :work_id",
            {
                "work_id": int(work.item_id),
                "media_type": MediaType.TRACK.value,
                "id_type": ExternalID.MB_WORK.value,
            },
            limit=0,
        )
        performed: dict[int, tuple[int | None, set[int]]] = {}
        for row in rows:
            found = performed.setdefault(row["item_id"], (row["movement_number"], set()))[1]
            if (number := numbers.get(row["external_id"].casefold())) is not None:
                found.add(number)
        for track_id, (stored, found) in performed.items():
            # a track performing several movements has no number of one
            if (track_ids is None or track_id in track_ids) and len(found) == 1:
                number = found.pop()
                if number != stored:
                    await self.mass.music.tracks.set_movement_number(track_id, number)

    async def _store_group_pieces(
        self, work_id: int, number: int, mb_group: MusicBrainzWork
    ) -> None:
        """
        Store the pieces of a group in the movements of the work listing it, under the group.

        The pieces replace those stored for the group before. A group without pieces, such as a
        single aria, stores nothing.

        :param work_id: Library id of the work listing the group, such as the act.
        :param number: The number of the group in the work's movements.
        :param mb_group: The group's MusicBrainz work, with its parts.
        """
        if not (pieces := mb_group.movements):
            return
        work = await self.mass.music.works.get_library_item(work_id)
        movements = [
            *(x for x in work.metadata.movements or [] if x.parent != number),
            *(group_piece(number, x) for x in pieces),
        ]
        # written as a whole, as a library update would keep the pieces it replaces
        await self.mass.music.works.set_movements(work_id, movements)

    async def _shown_movements(
        self,
        musicbrainz: MusicbrainzProvider,
        mb_work: MusicBrainzWork,
        force_refresh: bool,
        fetched_works: dict[str, MusicBrainzWork | None] | None = None,
    ) -> list[WorkMovement]:
        """
        Return the movements of a MusicBrainz work named as its list of movements shows them.

        Movements that would be named alike, such as two acts of different versions both
        shown as "Act I", keep MusicBrainz's names.

        :param musicbrainz: The MusicBrainz provider.
        :param mb_work: The MusicBrainz work.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        :param fetched_works: The MusicBrainz works fetched so far in a refresh, by id, read
            first and added to.
        """
        movements = mb_work.movements
        shown = [
            await self._shown_movement(musicbrainz, mb_work, x, force_refresh, fetched_works)
            for x in movements
        ]
        counts = Counter(x.name for x in shown)
        return [
            movement if new.name != movement.name and counts[new.name] > 1 else new
            for movement, new in zip(movements, shown, strict=True)
        ]

    async def _shown_movement(
        self,
        musicbrainz: MusicbrainzProvider,
        mb_work: MusicBrainzWork,
        movement: WorkMovement,
        force_refresh: bool,
        fetched_works: dict[str, MusicBrainzWork | None] | None = None,
    ) -> WorkMovement:
        """
        Return a movement of a MusicBrainz work named as the work's list of movements shows it.

        A movement is named in Latin script, if MusicBrainz has such a name. An act or part with
        parts of its own is then named as "Act I" or "Part II", and a single piece named after its
        act, such as an act's intermezzo, by its own name.

        :param musicbrainz: The MusicBrainz provider.
        :param mb_work: The MusicBrainz work the movement is a part of.
        :param movement: The movement, as the work lists it.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        :param fetched_works: The MusicBrainz works fetched so far in a refresh, by id, read
            first and added to.
        """
        name, work_name = movement.name, mb_work.title
        part: MusicBrainzWork | None = None
        if not is_latin(name) and movement.mbid:
            part = await self._get_work_details(
                musicbrainz, movement.mbid, force_refresh, fetched_works
            )
            work_name = musicbrainz_work_name(mb_work, self.preferred_language)
            if part and is_latin(latin := musicbrainz_work_name(part, self.preferred_language)):
                name = part_name(latin, work_name)
        # part_label reads the end of a work's name, which an act's subtitle must not end
        if not (label := part_label(f"{without_part_subtitle(work_name)}: {name}")):
            return replace(movement, name=name)
        if not part and movement.mbid:
            part = await self._get_work_details(
                musicbrainz, movement.mbid, force_refresh, fetched_works
            )
        if not part:
            return replace(movement, name=name)
        if part.movements:
            return replace(movement, name=label)
        # a single piece named after its act, such as "Atto III. Intermezzo"
        own_name = name[len(without_part_subtitle(name)) :]
        return replace(movement, name=own_name[2:] if own_name.startswith(". ") else name)

    async def _with_parent_works(
        self,
        musicbrainz: MusicbrainzProvider,
        mb_work: MusicBrainzWork,
        force_refresh: bool,
        fetched_works: dict[str, MusicBrainzWork | None] | None = None,
    ) -> list[MusicBrainzWork]:
        """
        Return a MusicBrainz work followed by the works it is a part of, top-level last.

        :param musicbrainz: The MusicBrainz provider.
        :param mb_work: The MusicBrainz work.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        :param fetched_works: The MusicBrainz works fetched so far in a refresh, by id, read
            first and added to.
        """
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
        """
        Return the relation to the work a MusicBrainz work is a part of, if any.

        Of a part of several works, such as of a work and of an edition of it, the one the
        library has comes first, then the one without a disambiguation comment on
        MusicBrainz.
        """
        relations = mb_work.parent_relations
        if len(relations) < 2:
            return mb_work.parent_relation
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
        self,
        musicbrainz: MusicbrainzProvider,
        levels: Sequence[MusicBrainzWork],
        child: Work,
        force_refresh: bool,
        fetched_works: dict[str, MusicBrainzWork | None] | None = None,
    ) -> Work:
        """
        Return the library work of a child's parent MusicBrainz work, adding it if needed.

        A parent the library lacks is added, named in the user's language, under the levels
        above it, which are added as well up to the first one the library has. An added level
        takes in the library works MusicBrainz lists as its parts, other than the child.

        :param musicbrainz: The MusicBrainz provider.
        :param levels: The parent MusicBrainz work followed by the levels above it that are to
            be library works.
        :param child: The library work it is the parent of.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        :param fetched_works: The MusicBrainz works fetched so far in a refresh, by id, read
            first and added to.
        """
        mb_work = levels[0]
        works = self.mass.music.works
        if holder := await works.get_library_item_by_external_id(mb_work.id, ExternalID.MB_WORK):
            return holder
        grandparent = (
            await self._get_or_add_parent_work(
                musicbrainz, levels[1:], child, force_refresh, fetched_works
            )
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
                await self._get_library_composers(mb_work.composer_relations, force_refresh)
                or child.composers
            ),
            parent_work=ItemMapping.from_item(grandparent) if grandparent else None,
        )
        _fill_work_from_musicbrainz(parent, levels)
        parent.metadata.movements = (
            await self._shown_movements(musicbrainz, mb_work, force_refresh, fetched_works) or None
        )
        added = await works.create_library_item(parent)
        await self._link_arrangements(int(added.item_id), mb_work)
        await self._adopt_parts(
            musicbrainz,
            int(added.item_id),
            levels,
            force_refresh,
            fetched_works,
            int(child.item_id),
        )
        return added

    async def _link_arrangements(
        self, work_id: int, mb_work: MusicBrainzWork, replace: bool = False
    ) -> None:
        """
        Link a work to the library works MusicBrainz names as its originals or arrangements.

        :param work_id: Library id of the work.
        :param mb_work: Its MusicBrainz work, with its work relations.
        :param replace: Drop the links of the work MusicBrainz no longer names.
        """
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
        self, work: Work, mb_work: MusicBrainzWork, reload: bool = False
    ) -> None:
        """
        Give a work the name MusicBrainz gives it and the catalog numbers that go with it.

        :param work: The library work.
        :param mb_work: Its MusicBrainz work.
        :param reload: Also replace the catalog numbers of a work that keeps its name.
        """
        named = musicbrainz_work_name(mb_work, self.preferred_language)
        if named == work.name and not reload:
            return
        await self.mass.music.works.rename_library_work(
            int(work.item_id),
            named,
            _catalog_numbers(mb_work, named) or parse_catalog_numbers(named),
        )

    async def _get_library_composers(
        self, mb_composers: Sequence[MusicBrainzRelation], force_refresh: bool
    ) -> list[Artist]:
        """
        Return the library artists of MusicBrainz composers, leaving out those it cannot add.

        :param mb_composers: The composer relations of a MusicBrainz work.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        """
        return [
            artist
            for relation in mb_composers
            if relation.artist
            and (artist := await self._get_library_composer(relation.artist, force_refresh))
        ]

    async def _get_library_composer(
        self, mb_artist: MusicBrainzArtist, force_refresh: bool
    ) -> Artist | None:
        """
        Return the library artist of a MusicBrainz composer, adding it when the library lacks it.

        A composer is only added when MusicBrainz links it to a loaded music provider.

        :param mb_artist: The composer as MusicBrainz names it.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        """
        if artist := await self._match_library_artist(mb_artist):
            return artist
        if artist := await self._add_musicbrainz_artist(mb_artist, force_refresh):
            await self._merge_composer_by_aliases(mb_artist.id, force_refresh=force_refresh)
        return artist

    async def _match_library_artist(self, mb_artist: MusicBrainzArtist) -> Artist | None:
        """Return the library artist of a MusicBrainz artist, None when the library lacks it."""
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

    async def _add_musicbrainz_artist(
        self,
        mb_artist: MusicBrainzArtist,
        force_refresh: bool = False,
        fetched_artists: dict[str, MusicBrainzArtist] | None = None,
        album: Album | None = None,
    ) -> Artist | None:
        """
        Add a MusicBrainz artist to the library on the music providers it links to, if any.

        The artist is added with its type, life dates and country, named in Latin script
        where its MusicBrainz name is not.

        :param mb_artist: The MusicBrainz artist.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        :param fetched_artists: The MusicBrainz artists fetched so far for the album, by id,
            which keeps the artist's.
        :param album: The album the artist performs on, named when the artist is not added.
        """
        if not (musicbrainz := self.musicbrainz):
            return None
        # an artist is only added on a music provider MusicBrainz links to
        providers = [
            instances[0].manifest.name
            for domain in MUSICBRAINZ_LINK_DOMAINS
            if (
                instances := self.mass.music.get_provider_instances(domain, return_unavailable=True)
            )
        ]
        if not providers:
            return None
        try:
            details = await self._get_artist_details(
                musicbrainz, mb_artist.id, force_refresh, fetched_artists
            )
        except InvalidDataError:
            return None
        mappings = await provider_mappings_from_urls(
            self.mass, relation_urls(details.relations), MediaType.ARTIST, set()
        )
        if not mappings:
            message = 'Artist "%s" has no link to %s on MusicBrainz, so it is not added'
            args: list[Any] = [details.name, ", ".join(providers)]
            if album:
                message += ' to album "%s"'
                args.append(album.name)
            message += "; add one at %s/artist/%s"
            args += [MUSICBRAINZ_WEB_URL, details.id]
            if album:
                message += ", then use Update metadata on the album"
            log_once(
                self.logger,
                self._logged_hints,
                ("artist", details.id),
                logging.DEBUG,
                message,
                *args,
            )
            return None
        name, sort_name = details.name, details.sort_name
        if not is_latin(name):
            name, sort_name = musicbrainz_name(details, self.preferred_language) or (
                name,
                sort_name,
            )
        artist = Artist(
            item_id=mappings[0].item_id,
            provider=mappings[0].provider_instance,
            name=name,
            sort_name=sort_name,
            provider_mappings=set(mappings),
            external_ids={(ExternalID.MB_ARTIST, details.id)},
        )
        fill_artist_from_musicbrainz(artist, details)
        return await self.mass.music.artists.add_item_to_library(artist)

    async def _replace_namesake_composers(
        self, work: Work, mb_composers: Sequence[MusicBrainzRelation], force_refresh: bool
    ) -> bool:
        """
        Credit MusicBrainz's composers in place of their namesakes with another MusicBrainz id.

        The composer takes the namesake's composer credit on the work and all of the namesake's
        credits on its tracks, and a namesake left without a composer credit loses its period.
        Return whether any composer was replaced.

        :param work: The library work.
        :param mb_composers: The composers MusicBrainz names for the work.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        """
        artists = self.mass.music.artists
        replaced = False
        for composer in work.composers:
            namesake = await artists.get_library_item(composer.item_id)
            if not namesake.mbid:
                continue
            for relation in mb_composers:
                mb_artist = relation.artist
                if (
                    not mb_artist
                    or mb_artist.id == namesake.mbid
                    or not compare_strings(namesake.name, mb_artist.name)
                ):
                    continue
                self.logger.debug(
                    'Work "%s" is by %s/artist/%s, but library artist "%s" holds %s/artist/%s',
                    work.name,
                    MUSICBRAINZ_WEB_URL,
                    mb_artist.id,
                    namesake.name,
                    MUSICBRAINZ_WEB_URL,
                    namesake.mbid,
                )
                artist = await self._get_library_composer(mb_artist, force_refresh)
                if artist and artist.item_id != namesake.item_id:
                    await self._replace_work_composer(
                        int(work.item_id), int(namesake.item_id), int(artist.item_id)
                    )
                    replaced = True
                break
        return replaced

    async def _replace_work_composer(self, work_id: int, old_id: int, new_id: int) -> None:
        """Credit one artist in place of another as composer of a work and on its tracks."""
        await self.mass.music.works.replace_composer(work_id, old_id, new_id)
        await self.mass.music.classification.clear_composer_period(old_id)

    async def _identify_sole_composer(
        self,
        musicbrainz: MusicbrainzProvider,
        work: Work,
        mb_composers: Sequence[MusicBrainzRelation],
        force_refresh: bool,
    ) -> None:
        """
        Give a work's only composer the only MusicBrainz composer's id and life dates.

        :param musicbrainz: The MusicBrainz provider.
        :param work: The library work.
        :param mb_composers: The composers MusicBrainz names for the work.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        """
        if len(work.composers) != 1 or len(mb_composers) != 1 or not mb_composers[0].artist:
            return
        mb_artist = mb_composers[0].artist
        artists = self.mass.music.artists
        artist = await artists.get_library_item(work.composers[0].item_id)
        if artist.mbid or not is_named_by(artist.name, mb_artist):
            return
        # a name such as "Bach" may belong to another confirmed composer of the family
        if any(
            is_named_by(artist.name, x)
            for x in await artists.get_library_composers(with_mbid=True, named_by=artist.name)
            if x.mbid != mb_artist.id
        ):
            return
        try:
            details = await self._get_artist_details(musicbrainz, mb_artist.id, force_refresh)
        except InvalidDataError:
            details = None
        artist.mbid = mb_artist.id
        if details:
            fill_artist_from_musicbrainz(artist, details)
        await artists.update_item_in_library(artist.item_id, artist)
        # the oldest of the artists sharing the id survives
        await artists.merge_library_artists_by_mbid(int(artist.item_id), mb_artist.id)
        await self._merge_composer_by_aliases(mb_artist.id, details, force_refresh)

    async def _confirm_composer(
        self,
        mbid: str,
        details: MusicBrainzArtist | None = None,
        force_refresh: bool = False,
    ) -> None:
        """
        Join a confirmed composer's other spellings and joined credits, and give it its period.

        :param mbid: The MusicBrainz artist id of the composer.
        :param details: The composer's MusicBrainz artist with its aliases, fetched when omitted.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        """
        await self._merge_composer_by_aliases(mbid, details, force_refresh)
        # read again, as the join may have merged the artist into another
        holders = await self.mass.music.artists.get_library_items_by_external_id(
            mbid, ExternalID.MB_ARTIST, limit=None
        )
        await self.mass.music.classification.set_composer_periods(
            int(holder.item_id) for holder in holders
        )

    async def _merge_composer_by_aliases(
        self,
        mbid: str,
        details: MusicBrainzArtist | None = None,
        force_refresh: bool = False,
    ) -> None:
        """
        Merge the library composers with a name of a confirmed composer into it.

        A library composer without a MusicBrainz id is merged only when its whole name is one
        of the composer's MusicBrainz names (never a search hint), no other confirmed composer
        in the library has it, and no other MusicBrainz person has it either. Artists
        already with the composer's id are always merged. The composer then takes the name
        MusicBrainz gives it, in Latin script.

        :param mbid: The MusicBrainz artist id of the composer.
        :param details: The composer's MusicBrainz artist with its aliases, fetched when omitted.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        """
        if not (musicbrainz := self.musicbrainz):
            return
        if not details:
            try:
                details = await self._get_artist_details(musicbrainz, mbid, force_refresh)
            except InvalidDataError:
                return
        alias_names = _alias_names(details)
        artists = self.mass.music.artists
        holders = await artists.get_library_items_by_external_id(
            mbid, ExternalID.MB_ARTIST, limit=None
        )
        approved: list[Artist] = []
        for candidate in await artists.get_library_composers(with_mbid=False, named_by=alias_names):
            if not await self._carries_only_composer_name(
                musicbrainz, candidate.name, alias_names, mbid, force_refresh
            ):
                continue
            # any other confirmed composer sharing a word of the name, such as a family name,
            # leaves it apart
            if any(
                is_named_by(candidate.name, x)
                for x in await artists.get_library_composers(
                    with_mbid=True, named_by=candidate.name
                )
                if x.mbid != mbid
            ):
                self.logger.debug('Not joining "%s" to %s', candidate.name, details.name)
                continue
            self.logger.debug('Joining "%s" to %s', candidate.name, details.name)
            candidate.mbid = mbid
            await artists.update_item_in_library(candidate.item_id, candidate)
            approved.append(candidate)
        if approved or len(holders) > 1:
            self.logger.debug("Joining the artists with the id of %s", details.name)
            # the oldest of the artists sharing the id survives
            await artists.merge_library_artists_by_mbid(int((approved or holders)[0].item_id), mbid)
        for holder in await artists.get_library_items_by_external_id(
            mbid, ExternalID.MB_ARTIST, limit=None
        ):
            await self._name_after_musicbrainz(holder, details)
            # tracks saved before the composer was confirmed may still credit it joined with others
            await split_joined_composer_credits(self.mass, holder, alias_names)

    async def _join_composer_by_name(
        self, musicbrainz: MusicbrainzProvider, artist: Artist
    ) -> None:
        """
        Join a composer its own links did not identify to the confirmed composer of its name.

        Only the one MusicBrainz person with the exact name qualifies, when a library
        composer has that person's id, under the rules of the alias join. Without a join,
        where to add the composer's streaming link on MusicBrainz is logged.

        :param musicbrainz: The MusicBrainz provider.
        :param artist: The library composer without a MusicBrainz id.
        """
        # a composer is a person, so a band of the same name is never them
        persons = [
            x
            for x in await musicbrainz.get_artists_by_name(artist.name)
            if x.type not in GROUP_ARTIST_TYPES
        ]
        person = persons[0] if len(persons) == 1 else None
        artists = self.mass.music.artists
        if person and await artists.get_library_items_by_external_id(
            person.id, ExternalID.MB_ARTIST, limit=None
        ):
            await self._merge_composer_by_aliases(person.id)
            try:
                if (await artists.get_library_item(artist.item_id)).mbid:
                    return
            except MediaNotFoundError:
                # merged into the composer with the id
                return
            person = None
        if not (urls := MusicbrainzProvider.reverse_lookup_urls(artist)):
            return
        message = (
            'Composer "%s" is not on MusicBrainz through %s, add %s to their MusicBrainz page: '
        )
        args: list[Any] = [artist.name, ", ".join(urls), urls[0], MUSICBRAINZ_WEB_URL]
        if person:
            message += "%s/artist/%s"
            args.append(person.id)
        else:
            message += "%s/search?%s"
            args.append(urlencode({"type": "artist", "query": artist.name}))
        log_once(
            self.logger, self._logged_hints, ("artist", artist.uri), logging.INFO, message, *args
        )

    async def _carries_only_composer_name(
        self,
        musicbrainz: MusicbrainzProvider,
        name: str,
        alias_names: set[str],
        mbid: str,
        force_refresh: bool,
    ) -> bool:
        """
        Return whether a name is one of a composer's names and no other MusicBrainz person's.

        :param musicbrainz: The MusicBrainz provider.
        :param name: The name of a library composer.
        :param alias_names: The composer's MusicBrainz names.
        :param mbid: The MusicBrainz artist id of the composer.
        :param force_refresh: Whether to ask MusicBrainz again rather than read a cached answer.
        """
        if not any(compare_strings(name, alias) for alias in alias_names):
            return False
        # a forced refresh asks MusicBrainz again, rather than reading a cached result
        async with self.mass.cache.handle_refresh(force_refresh):
            found = await musicbrainz.get_artists_by_name(name)
        # a composer is a person, so a band of the same name is never them
        namesakes = [x for x in found if x.type not in GROUP_ARTIST_TYPES]
        return bool(namesakes) and all(x.id == mbid for x in namesakes)

    def _log_part_without_parent(self, mb_work: MusicBrainzWork) -> None:
        """Log, once per larger work, a MusicBrainz work titled as its part but part of no work."""
        if mb_work.parent_relation:
            return
        movement = split_movement_title(mb_work.title)
        if not (larger := movement.name if movement else parent_work_name(mb_work.title)):
            return
        log_once(
            self.logger,
            self._logged_hints,
            ("larger_work", larger.casefold()),
            logging.INFO,
            'MusicBrainz work "%s" looks like a part of "%s" but is not linked to it, add its '
            '"part of" relationship, or merge it into the same part listed there; its other '
            "parts may need the same: %s/work/%s",
            mb_work.title,
            larger,
            MUSICBRAINZ_WEB_URL,
            mb_work.id,
        )


def _fill_work_from_musicbrainz(
    work: Work, hierarchy: Sequence[MusicBrainzWork], replace: bool = False
) -> None:
    """
    Fill the empty fields of a work in from its MusicBrainz work and the works above it.

    The work's version is the note MusicBrainz tells same-named works apart by, if any. A work
    MusicBrainz gives no catalog numbers takes those its name has of the work itself.

    :param work: The library work.
    :param hierarchy: Its MusicBrainz work followed by the works above it.
    :param replace: Replace the type, year, language and key by MusicBrainz's where it has them.
    """
    mb_work = hierarchy[0]
    if not work.mbid:
        work.mbid = mb_work.id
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
    """
    Return the catalog numbers a work's name has of the work itself.

    :param name: The name of the work.
    :param above: The MusicBrainz works above it, whose numbers its parts, such as acts, show
        without having them.
    """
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


def _alias_names(mb_artist: MusicBrainzArtist) -> set[str]:
    """Return a MusicBrainz artist's main name and its aliases that are not search hints."""
    aliases = mb_artist.aliases or []
    return {mb_artist.name, *(x.name for x in aliases if (x.type or "").lower() != "search hint")}
