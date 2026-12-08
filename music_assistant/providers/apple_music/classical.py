"""Helpers to read the classical details Apple Music gives for its songs."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from music_assistant_models.enums import ArtistRole, MediaType
from music_assistant_models.media_items import Credit, ItemMapping

from music_assistant.helpers.compare import compare_strings
from music_assistant.helpers.util import (
    is_placeholder_artist,
    normalize_unicode,
    parse_title_and_version,
)
from music_assistant.helpers.work_titles import TrackWork, parse_work_title, work_with_movement

if TYPE_CHECKING:
    from collections.abc import Sequence

    from music_assistant_models.media_items import Artist

    from .provider import AppleMusicProvider

# the separators Apple Music lists several composers with, as in "A, B & C"
_COMPOSER_SEPARATOR = re.compile(r", | & ")


def is_classical_song(attributes: dict[str, Any]) -> bool:
    """
    Return whether a song is classical, as Apple Music attributes it to a composer.

    Apple Music documents its attribution as given for classical music only. Its Classical
    genre is no sign on its own, as it also files jazz and pop albums under it.

    :param attributes: The attributes of a catalog song.
    """
    return bool(attributes.get("attribution"))


def is_classical_album(songs: Sequence[dict[str, Any]]) -> bool:
    """
    Return whether an album is classical, as more than half of its songs are.

    :param songs: The catalog songs of the album, or the first page of them.
    """
    return sum(is_classical_song(x.get("attributes") or {}) for x in songs) * 2 > len(songs)


def composer_names(composer_name: str) -> list[str]:
    """
    Return the names of the composers an Apple Music composer name lists.

    Several composers are listed as "A, B & C". The name is only split when each part has at
    least two words, so a name such as "Bach, J.S." stays whole. Placeholders such as "D.R." or
    "Traditional" are left out.

    :param composer_name: The composer name of a song, such as "Wolfgang Amadeus Mozart".
    """
    name = _clean_text(composer_name)
    parts = [x.strip() for x in _COMPOSER_SEPARATOR.split(name)]
    names = [x for x in parts if x and not _is_placeholder(x)]
    return names if len(names) < 2 or all(len(x.split()) > 1 for x in names) else [name]


def composer_credits(
    provider: AppleMusicProvider,
    composers: Sequence[Artist],
    names: Sequence[str],
    main_artists: Sequence[Artist | ItemMapping],
) -> list[Credit]:
    """
    Return the composer credits of a song.

    The composers are credited as the Apple Music artists the song links to, or else by name. A
    composer who is also a main artist of the song is credited as that artist. Placeholders such
    as "D.R." or "Traditional" add no credit.

    :param provider: The Apple Music provider instance.
    :param composers: The song's composers as Apple Music artists, empty when not given.
    :param names: The names of the song's composers, credited for those not among the composers.
    :param main_artists: The main artists of the song.
    """
    artists: list[Artist | ItemMapping] = [
        next((x for x in main_artists if x.item_id == composer.item_id), None)
        or _with_clean_name(composer)
        for composer in composers
        if not _is_placeholder(_clean_text(composer.name))
    ]
    # as many links as names are the same composers, however each is spelled
    if len(names) > len(artists):
        linked = [x.name for x in artists]
        artists.extend(
            next((x for x in main_artists if compare_strings(x.name, name)), None)
            or ItemMapping(
                media_type=MediaType.ARTIST,
                item_id=name,
                provider=provider.instance_id,
                name=name,
            )
            for name in names
            if not any(compare_strings(x, name) for x in linked)
        )
    return [
        Credit(artist=artist, role=ArtistRole.COMPOSER, position=position)
        for position, artist in enumerate(artists)
    ]


def track_work(title: str, attributes: dict[str, Any], composer: str | None) -> TrackWork | None:
    """
    Return the work and movement of a classical song, from its title or else its work fields.

    :param title: The title of the song without its version, such as
        "Requiem in D Minor, K. 626: I. Introitus. Requiem".
    :param attributes: The attributes of the catalog song.
    :param composer: The name of the song's composer.
    """
    # a title naming its work names it the way the album's other titles and other services do
    if title_work := parse_work_title(title, composer, classical=True):
        return title_work
    if not (work := _clean_text(attributes.get("workName") or "")):
        return None
    movement = parse_title_and_version(_clean_text(attributes.get("movementName") or ""))[0] or (
        # a song that is a whole work has the work as its title
        None if compare_strings(title, work) else title
    )
    result = work_with_movement(work, movement or None)
    # Apple Music gives 0 for a movement without a number
    if isinstance(number := attributes.get("movementNumber"), int) and number > 0:
        result = replace(result, movement_number=number)
    return result


def _is_placeholder(name: str) -> bool:
    """Return whether a composer name is a placeholder, as in "Traditional (Piae Cantiones)"."""
    return is_placeholder_artist(name) or is_placeholder_artist(name.partition(" (")[0])


def _with_clean_name(artist: Artist) -> Artist:
    """Return an artist from Apple Music with its name cleaned of no-break and repeated spaces."""
    artist.name = _clean_text(artist.name)
    return artist


def _clean_text(text: str) -> str:
    """Return a name from Apple Music with its no-break and repeated spaces made single spaces."""
    return " ".join(str(normalize_unicode(text)).split())
