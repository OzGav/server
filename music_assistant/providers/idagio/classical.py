"""Helpers to read the works, movements and credits IDAGIO gives for its tracks."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from music_assistant.helpers.credit_roles import is_known_role, track_role_credits
from music_assistant.helpers.util import is_placeholder_artist
from music_assistant.helpers.work_titles import TrackWork, parent_work_name, work_with_movement

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from music_assistant_models.media_items import Artist, Credit, ItemMapping

# the credit role of each author of a work IDAGIO names, the others, such as the one who
# completed a work or the composer of the work an arrangement is based on, add no credit
_AUTHOR_ROLES = {
    "composer": "composer",
    "arrangement": "arranger",
    "transcription": "arranger",
    "text": "lyricist",
    "libretto": "librettist",
}
# the credit role of each ensemble function IDAGIO names, any other is an ensemble
_ENSEMBLE_ROLES = {"orchestra": "orchestra", "choir": "choir"}
# IDAGIO names a voice on its own, as in "Soprano", where the role helpers expect "Soprano Vocals"
_VOICES = frozenset(
    (
        "soprano",
        "alto",
        "contralto",
        "countertenor",
        "tenor",
        "baritone",
        "bass-baritone",
        "bass",
        "boy soprano",
        "treble",
    )
)
# the voices whose IDAGIO name differs from the one MusicBrainz credits
_VOICE_ROLES = {
    "mezzo soprano": "Mezzo-Soprano Vocals",
    "voice": "Vocals",
    "child's voice": "Vocals",
    "speaker": "Spoken Vocals",
}


def ensemble_roles(participants: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """
    Return the credit role of each ensemble an album names, keyed by its IDAGIO id.

    Only the album tells an orchestra from a choir, its tracks name both as ensembles.

    :param participants: The participants of an IDAGIO album.
    """
    return {
        str(x["id"]): _ENSEMBLE_ROLES.get(
            str((x.get("ensemble") or {}).get("function")), "ensemble"
        )
        for x in participants
        if x.get("type") == "ensemble" and x.get("id")
    }


def performers(recording: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """
    Return the conductor, soloists and ensembles of a recording, in the order IDAGIO lists them.

    A soloist IDAGIO names no person for is left out, as are placeholder names.

    :param recording: The IDAGIO recording.
    """
    people = [
        recording.get("conductor"),
        *((x or {}).get("person") for x in recording.get("soloists") or []),
        *(recording.get("ensembles") or []),
    ]
    return [x for x in people if x and _is_named(x)]


def track_work(piece: Mapping[str, Any], title: str) -> TrackWork | None:
    """
    Return the work and movement of an IDAGIO track, or None when IDAGIO names no work.

    An act or part of the work, such as "Act I", is part of the work's name, any other part,
    such as "Sequentia", opens the movement's name. A track that is a whole work, or an excerpt
    IDAGIO files as a work of its own, has no movement.

    :param piece: The piece of the track, with its work part and work.
    :param title: The title of the piece without its version, such as "I. Maestoso".
    """
    workpart = piece.get("workpart") or {}
    work = clean_text(((workpart.get("work") or {}).get("title")) or "")
    if not work:
        return None
    if not title or _names_piece(work, title):
        return TrackWork(work)
    if (part := clean_text(workpart.get("title") or "")) and part.casefold() != title.casefold():
        if parent_work_name(f"{work}, {part}"):
            work = f"{work}, {part}"
        else:
            title = f"{part}: {title}"
    result = work_with_movement(work, title)
    if not result.movement_number and isinstance(number := piece.get("number"), int) and number > 0:
        result = replace(result, movement_number=number)
    return result


def track_credits(
    recording: Mapping[str, Any],
    work: Mapping[str, Any],
    roles_of_ensembles: Mapping[str, str],
    main_artists: Sequence[Artist | ItemMapping],
    parse_artist: Callable[[Mapping[str, Any]], Artist],
) -> list[Credit]:
    """
    Return the credits of an IDAGIO track, each linked to the IDAGIO artist it credits.

    The track is credited with the composers, arrangers and lyricists of its work, and the
    conductor, ensembles and soloists of its recording, a soloist with its voice or instrument.

    :param recording: The recording of the track.
    :param work: The work of the track.
    :param roles_of_ensembles: The credit role of each ensemble, see ensemble_roles.
    :param main_artists: The main artists of the track.
    :param parse_artist: Returns the artist for an IDAGIO person or ensemble.
    """
    artists: dict[str, Artist | ItemMapping] = {x.item_id: x for x in main_artists}
    roles_by_artist: dict[str, list[str]] = {}

    def add(person: Mapping[str, Any] | None, role: str) -> None:
        if not person or not role or not _is_named(person):
            return
        key = str(person["id"])
        artists.setdefault(key, parse_artist(person))
        roles_by_artist.setdefault(key, []).append(role)

    for author in work.get("authors") or []:
        for person in author.get("persons") or []:
            add(person, _AUTHOR_ROLES.get(author.get("key") or "", ""))
    if not any("composer" in roles for roles in roles_by_artist.values()):
        add(work.get("composer"), "composer")
    add(recording.get("conductor"), "conductor")
    for ensemble in recording.get("ensembles") or []:
        add(ensemble, roles_of_ensembles.get(str(ensemble.get("id")), "ensemble"))
    for soloist in recording.get("soloists") or []:
        add((soloist or {}).get("person"), _soloist_role((soloist or {}).get("instrument")))
    return track_role_credits(roles_by_artist, {x.item_id for x in main_artists}, artists.get)


def person_name(person: Mapping[str, Any]) -> str:
    """Return the name of an IDAGIO person or ensemble."""
    name = person.get("name") or " ".join(
        x for x in (person.get("forename"), person.get("surname")) if x
    )
    return clean_text(str(name))


def clean_text(text: str) -> str:
    """Return a text from IDAGIO with its no-break and repeated spaces made single spaces."""
    return " ".join(text.split())


def _soloist_role(instrument: Mapping[str, Any] | None) -> str:
    """Return the role of a soloist playing an instrument or singing a voice, as IDAGIO names it."""
    title = clean_text((instrument or {}).get("title") or "")
    voice = title.casefold()
    role = _VOICE_ROLES.get(voice) or (f"{title} Vocals" if voice in _VOICES else title)
    # an instrument the role helpers do not know still makes a soloist
    return role if role and is_known_role(role) else "soloist"


def _is_named(person: Mapping[str, Any]) -> bool:
    """Return whether an IDAGIO person or ensemble has an id and a name that is no placeholder."""
    name = person_name(person)
    return bool(person.get("id")) and bool(name) and not is_placeholder_artist(name)


def _names_piece(work: str, title: str) -> bool:
    """Return whether a work title names the piece, as a whole work or an excerpt filed as one."""
    _, separator, excerpt = work.rpartition(": ")
    return title.casefold() == work.casefold() or (
        bool(separator) and title.casefold() in excerpt.casefold()
    )
