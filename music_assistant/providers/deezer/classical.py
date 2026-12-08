"""Helpers to read the classical details Deezer gives for its tracks."""

from __future__ import annotations

from typing import TYPE_CHECKING

from music_assistant_models.enums import MediaType
from music_assistant_models.media_items import ItemMapping

from music_assistant.helpers.credit_roles import track_role_credits
from music_assistant.helpers.util import is_placeholder_artist, parse_title_and_version
from music_assistant.helpers.work_titles import is_work_title, parse_work_title

if TYPE_CHECKING:
    from collections.abc import Sequence

    from deezer_python_gql.generated.fragments import TrackCreditsFields
    from deezer_python_gql.generated.get_album import GetAlbumAlbumTracksEdgesNode
    from music_assistant_models.media_items import Artist, Credit

    from .provider import DeezerProvider


def is_classical_album(tracks: Sequence[GetAlbumAlbumTracksEdgesNode]) -> bool:
    """
    Return whether an album is classical, judged by the titles of its tracks.

    An album is classical when more than half of its tracks have the "Work: Piece" form,
    which a classical form word such as "Suite" makes enough, or are classical on their own.

    :param tracks: The tracks of the album.
    """
    titles = [(parse_title_and_version(x.title)[0], x) for x in tracks]
    return sum(
        is_work_title(title) or is_classical_track(title, x) for title, x in titles
    ) * 2 > len(tracks)


def is_classical_track(title: str, track: TrackCreditsFields) -> bool:
    """
    Return whether a track is classical, judged by its title alone.

    A track is classical when its title names a work by a catalog number, an act or part, a
    movement in Roman numerals, or the surname of the composer Deezer credits, as in
    "Ravel: Boléro". A classical form word alone, as in "Suite: Judy Blue Eyes", is not enough.

    :param title: The title of the track, without its version.
    :param track: The track with its credits.
    """
    return parse_work_title(title, _composer_name(track)) is not None


def track_credits(
    provider: DeezerProvider,
    track: TrackCreditsFields,
    main_artists: Sequence[Artist | ItemMapping],
) -> list[Credit]:
    """
    Return the credits of a Deezer track, each linked to the Deezer artist it credits.

    The track is credited with its composers, conductors, orchestras and authors as lyricists. A
    main artist of the track is credited as performer as well, unless it has a performing role
    or composed the track. Placeholder names such as "D.R." add no credit.

    :param provider: The Deezer provider instance.
    :param track: The track with its credits.
    :param main_artists: The main artists of the track.
    """
    artists: dict[str, Artist | ItemMapping] = {x.item_id: x for x in main_artists}
    roles_by_artist: dict[str, list[str]] = {}
    for role, connection in (
        ("composer", track.composers),
        ("conductor", track.conductors),
        ("orchestra", track.orchestras),
        ("lyricist", track.authors),
    ):
        for edge in connection.edges:
            node = edge.node
            if is_placeholder_artist(node.name):
                continue
            artists.setdefault(
                node.id,
                ItemMapping(
                    media_type=MediaType.ARTIST,
                    item_id=node.id,
                    provider=provider.instance_id,
                    name=node.name,
                ),
            )
            roles_by_artist.setdefault(node.id, []).append(role)
    for main_artist in main_artists:
        roles_by_artist.setdefault(main_artist.item_id, [])
    return track_role_credits(roles_by_artist, {x.item_id for x in main_artists}, artists.get)


def _composer_name(track: TrackCreditsFields) -> str | None:
    """Return the name of the first composer Deezer credits for a track."""
    return next(
        (x.node.name for x in track.composers.edges if not is_placeholder_artist(x.node.name)),
        None,
    )
