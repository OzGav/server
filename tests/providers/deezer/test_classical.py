"""Tests for the classical details the Deezer provider reads from its albums and tracks."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import AsyncMock, Mock

import pytest
from deezer_python_gql.generated.fragments import TrackFields
from deezer_python_gql.generated.get_album import GetAlbum, GetAlbumAlbum
from deezer_python_gql.generated.get_track import GetTrackTrack
from music_assistant_models.enums import ArtistRole
from music_assistant_models.media_items import ItemMapping, Work

from music_assistant.constants import CLASSICAL_GENRE_NAME
from music_assistant.providers.deezer.media import DeezerMediaManager
from music_assistant.providers.deezer.parsers import parse_track

if TYPE_CHECKING:
    from music_assistant_models.media_items import Album, Track

    from music_assistant.providers.deezer.provider import DeezerProvider

# albums as the album request returns them, trimmed from real answers
ALBUMS: dict[str, dict[str, Any]] = json.loads(
    (Path(__file__).parent / "fixtures" / "classical_albums.json").read_text()
)
KLEIBER = "361794007"
BOHEME = "734173451"
KINGS = "1075582252"


@pytest.fixture
def gql_client(provider: DeezerProvider) -> Mock:
    """Stand in for the GraphQL client of the provider."""
    provider.gw_client = Mock(formats=[{"format": "FLAC"}])
    provider.gql_client = Mock(get_album=AsyncMock(), get_track=AsyncMock())
    return provider.gql_client


async def test_kleiber_album_tracks_get_composer_conductor_orchestra_and_work(
    provider: DeezerProvider, gql_client: Mock
) -> None:
    """A classical album's tracks get their credits, linked to Deezer artists, and their work."""
    gql_client.get_album.return_value = _album(ALBUMS[KLEIBER])

    tracks = await _get_album_tracks(provider, KLEIBER)

    gql_client.get_album.assert_awaited_once_with(album_id=KLEIBER)
    first, second = tracks[0], tracks[1]
    assert _credits(first) == {
        ArtistRole.COMPOSER: [("6144", "Ludwig van Beethoven")],
        ArtistRole.CONDUCTOR: [("78063", "Carlos Kleiber")],
        ArtistRole.ORCHESTRA: [("298705", "Wiener Philharmoniker")],
    }
    assert [x.name for x in first.artists] == [
        "Wiener Philharmoniker",
        "Carlos Kleiber",
        "Ludwig van Beethoven",
    ]
    assert isinstance(first.work, Work)
    assert first.work.name == "Symphony No. 5 in C Minor, Op. 67"
    assert (first.movement_name, first.movement_number) == ("I. Allegro con brio", 1)
    assert second.movement_number == 2
    assert tracks[4].work is not None
    assert tracks[4].work.name == "Symphony No. 7 in A Major, Op. 92"


async def test_opera_tracks_get_their_librettists_and_singers(
    provider: DeezerProvider, gql_client: Mock
) -> None:
    """Authors are credited as lyricists, and singers listed as main artists perform."""
    gql_client.get_album.return_value = _album(ALBUMS[BOHEME])

    first, _second, musetta = await _get_album_tracks(provider, BOHEME)

    assert (first.name, first.version) == (
        "Puccini: La bohème, Act I: Questo mar rosso",
        "2024 Remaster",
    )
    assert _credits(first) == {
        ArtistRole.COMPOSER: [("8244", "Giacomo Puccini")],
        ArtistRole.CONDUCTOR: [("70476", "Herbert von Karajan")],
        ArtistRole.ORCHESTRA: [("168632", "Berliner Philharmoniker")],
        ArtistRole.LYRICIST: [("1638104", "Luigi Illica"), ("1641262", "Giuseppe Giacosa")],
        ArtistRole.PERFORMER: [
            ("96136", "Rolando Panerai"),
            ("13896", "Luciano Pavarotti"),
            ("1031258", "Nicolai Ghiaurov"),
        ],
    }
    assert first.work is not None
    assert first.work.name == "La bohème, Act I"
    assert (first.movement_name, first.movement_number) == ("Questo mar rosso", None)
    # the composer is credited from its own list when the track does not list it as main artist
    assert "Giacomo Puccini" not in [x.name for x in musetta.artists]
    assert _credits(musetta)[ArtistRole.COMPOSER] == [("8244", "Giacomo Puccini")]
    assert all(isinstance(x.artist, ItemMapping) for x in first.credits)


async def test_choir_album_credits_tracks_without_a_work_title(
    provider: DeezerProvider, gql_client: Mock
) -> None:
    """On a classical album, a track whose title has no work still gets its credits."""
    gql_client.get_album.return_value = _album(ALBUMS[KINGS])

    tracks = await _get_album_tracks(provider, KINGS)

    angelus = tracks[2]
    assert angelus.name == "Angelus ad Virginem"
    assert angelus.work is None
    assert _credits(angelus) == {
        ArtistRole.COMPOSER: [("3413981", "Philippe Le Chancelier")],
        ArtistRole.CONDUCTOR: [("240500", "Sir David Willcocks")],
        ArtistRole.PERFORMER: [("210695", "Choir of King's College, Cambridge")],
    }
    # the title starts with the surname of the credited composer
    adam = tracks[1]
    assert adam.work is not None
    assert adam.work.name == "Adam Lay Ybounden"
    # a featured artist performs, and a conductor not listed as main artist is still credited
    carol = tracks[4]
    assert _credits(carol) == {
        ArtistRole.COMPOSER: [("95239", "Benjamin Britten")],
        ArtistRole.CONDUCTOR: [("240500", "Sir David Willcocks")],
        ArtistRole.PERFORMER: [
            ("210695", "Choir of King's College, Cambridge"),
            ("1182317", "Osian Ellis"),
        ],
    }
    assert (carol.movement_name, carol.movement_number) == ("II. Wolcum Yole!", 2)


async def test_album_is_classical_by_the_first_page_of_its_tracks(
    provider: DeezerProvider, gql_client: Mock
) -> None:
    """The album request comes with the first page of tracks, which shows a classical album."""
    gql_client.get_album.return_value = _album(ALBUMS[KLEIBER])

    album = await _get_album(provider, KLEIBER)

    gql_client.get_album.assert_awaited_once_with(album_id=KLEIBER)
    assert album.metadata.genres == {CLASSICAL_GENRE_NAME}


async def test_pop_album_comes_out_unchanged(provider: DeezerProvider, gql_client: Mock) -> None:
    """A pop album with songwriter credits gets no classical genre, credits or work."""
    data = _pop_album()
    gql_client.get_album.return_value = _album(data)

    tracks = await _get_album_tracks(provider, "302127")
    album = await _get_album(provider, "302127")

    assert not album.metadata.genres
    for parsed, edge in zip(tracks, data["tracks"]["edges"], strict=True):
        assert parsed.credits == []
        assert parsed.work is None
        plain = parse_track(
            provider, TrackFields.model_validate(edge["node"]), parsed.position or 0
        )
        assert parsed.to_dict() == plain.to_dict()


async def test_composer_who_wrote_the_text_is_also_lyricist(
    provider: DeezerProvider, gql_client: Mock
) -> None:
    """A composer Deezer also lists as author of the piece is credited as lyricist as well."""
    data = copy.deepcopy(ALBUMS[KLEIBER])
    node = data["tracks"]["edges"][0]["node"]
    node["title"] = "Wagner: Tristan und Isolde, WWV 90, Act I: Prelude"
    node["composers"] = node["authors"] = _artists(("2040", "Richard Wagner"))
    gql_client.get_album.return_value = _album(data)

    prelude = (await _get_album_tracks(provider, KLEIBER))[0]

    assert _credits(prelude)[ArtistRole.COMPOSER] == [("2040", "Richard Wagner")]
    assert _credits(prelude)[ArtistRole.LYRICIST] == [("2040", "Richard Wagner")]


async def test_placeholder_names_are_not_credited(
    provider: DeezerProvider, gql_client: Mock
) -> None:
    """An anonymous author or a traditional composer or main artist gets no credit."""
    data = copy.deepcopy(ALBUMS[KLEIBER])
    first, second = (x["node"] for x in data["tracks"]["edges"][:2])
    first["authors"] = _artists(("1", "Anonymous"))
    second["composers"] = _artists(("2", "Traditional"))
    second["contributors"]["edges"].append(
        {"roles": ["MAIN"], "node": {"id": "2", "name": "Traditional", "__typename": "Artist"}}
    )
    gql_client.get_album.return_value = _album(data)

    first_track, second_track = (await _get_album_tracks(provider, KLEIBER))[:2]

    assert ArtistRole.LYRICIST not in _credits(first_track)
    assert ArtistRole.COMPOSER in _credits(first_track)
    assert "Traditional" in [x.name for x in second_track.artists]
    assert "Traditional" not in [x.artist.name for x in second_track.credits]


async def test_album_in_several_pages_is_classical_by_all_of_its_tracks(
    provider: DeezerProvider, gql_client: Mock
) -> None:
    """The tracks of every page decide whether an album is classical."""
    first_page = copy.deepcopy(ALBUMS[KLEIBER])
    second_page = copy.deepcopy(ALBUMS[KLEIBER])
    edges = first_page["tracks"]["edges"]
    first_page["tracks"]["edges"], second_page["tracks"]["edges"] = edges[:2], edges[2:]
    first_page["tracks"]["pageInfo"] = {"hasNextPage": True, "endCursor": "2"}
    for edge in edges[:2]:
        edge["node"]["title"] = "Applause"
    gql_client.get_album.side_effect = [_album(first_page), _album(second_page)]

    tracks = await _get_album_tracks(provider, KLEIBER)

    gql_client.get_album.assert_awaited_with(album_id=KLEIBER, tracks_after="2")
    assert len(tracks) == len(edges)
    assert all(ArtistRole.CONDUCTOR in _credits(x) for x in tracks)


@pytest.mark.parametrize(
    ("title", "classical"),
    [
        ("Beethoven: Symphony No. 5 in C Minor, Op. 67: I. Allegro con brio", True),
        ("Get Lucky", False),
        # a classical form word alone does not make a single track classical
        ("Suite: Judy Blue Eyes", False),
        ("2112: Overture", False),
    ],
)
async def test_single_track_is_classical_by_its_title(
    provider: DeezerProvider, gql_client: Mock, title: str, classical: bool
) -> None:
    """A track read on its own gets its credits and work when its title shows a work."""
    node = copy.deepcopy(ALBUMS[KLEIBER]["tracks"]["edges"][0]["node"])
    node.update(title=title, media=None, isAtmos=False, releaseDate=None, lyrics=None)
    gql_client.get_track.return_value = GetTrackTrack.model_validate(node)

    track = await cast("Any", DeezerMediaManager.get_track).__wrapped__(
        DeezerMediaManager(provider), node["id"]
    )

    gql_client.get_track.assert_awaited_once_with(track_id=node["id"])
    assert (ArtistRole.CONDUCTOR in _credits(track)) is classical
    assert (track.work is not None) is classical


async def _get_album_tracks(provider: DeezerProvider, album_id: str) -> list[Track]:
    """Return an album's tracks, read without the cache."""
    get_album_tracks = cast("Any", DeezerMediaManager.get_album_tracks).__wrapped__
    tracks: list[Track] = await get_album_tracks(DeezerMediaManager(provider), album_id)
    return tracks


async def _get_album(provider: DeezerProvider, album_id: str) -> Album:
    """Return an album, read without the cache."""
    get_album = cast("Any", DeezerMediaManager.get_album).__wrapped__
    album: Album = await get_album(DeezerMediaManager(provider), album_id)
    return album


def _album(data: dict[str, Any]) -> GetAlbumAlbum | None:
    """Return the album model the album request gives for the given answer."""
    return GetAlbum.model_validate({"album": data}).album


def _artists(*artists: tuple[str, str]) -> dict[str, Any]:
    """Return a contributors list with the given artist ids and names."""
    return {
        "edges": [
            {"node": {"id": artist_id, "name": name, "__typename": "Artist"}}
            for artist_id, name in artists
        ]
    }


def _pop_album() -> dict[str, Any]:
    """Return a pop album with songwriters credited as composers and authors."""
    data = copy.deepcopy(ALBUMS[KLEIBER])
    data["id"] = "302127"
    edges = data["tracks"]["edges"][:3]
    for edge, title in zip(
        edges,
        ["Get Lucky", "Interlude: Reprise", "Daft Punk: Tiny Desk Concert"],
        strict=True,
    ):
        node = edge["node"]
        node["title"] = title
        node["contributors"] = _artists(("27", "Daft Punk"))
        for edge_ in node["contributors"]["edges"]:
            edge_["roles"] = ["MAIN"]
        node["composers"] = _artists(("27", "Daft Punk"), ("4050205", "Nile Rodgers"))
        node["authors"] = _artists(("860", "Pharrell Williams"))
        node["conductors"] = node["orchestras"] = _artists()
    data["tracks"]["edges"] = edges
    return data


def _credits(track: Track) -> dict[ArtistRole, list[tuple[str, str]]]:
    """Return the Deezer id and name of the artist of each of a track's credits, by role."""
    result: dict[ArtistRole, list[tuple[str, str]]] = {}
    for credit in sorted(track.credits, key=lambda x: x.position):
        result.setdefault(credit.role, []).append((credit.artist.item_id, credit.artist.name))
    return result
