"""Tests for how the IDAGIO provider reads albums, tracks, artists and their classical details."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, Mock

import pytest
from music_assistant_models.enums import ArtistRole, ContentType, ExternalID, MediaType
from music_assistant_models.media_items import Work

from music_assistant.constants import CLASSICAL_GENRE_NAME
from music_assistant.providers.idagio.classical import track_work
from music_assistant.providers.idagio.parsers import parse_album, parse_track

from .conftest import load_fixture

if TYPE_CHECKING:
    from music_assistant_models.media_items import Track

    from music_assistant.providers.idagio import IdagioProvider

ALBUMS: dict[str, dict[str, Any]] = load_fixture("albums.json")


@pytest.fixture
def album_data(provider: IdagioProvider) -> AsyncMock:
    """Stand in for the cached album request of the provider."""
    provider._get_album_data = AsyncMock()  # type: ignore[method-assign]
    return provider._get_album_data


async def test_album_is_classical_with_its_conductor_ensembles_barcode_and_year(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """An album lists its conductor and ensembles, not its soloists, and keeps its barcode."""
    album_data.return_value = ALBUMS["mozart"]

    album = await provider.get_album("b0e3fbe1-3dfe-4d54-a7aa-92e03551dd72")

    assert album.name == "Mozart: Requiem; Kyrie in D minor"
    assert album.year == 1987
    assert album.metadata.genres == {CLASSICAL_GENRE_NAME}
    assert (ExternalID.BARCODE, "00028942019720") in album.external_ids
    assert [x.name for x in album.artists] == [
        "Sir John Eliot Gardiner",
        "English Baroque Soloists",
        "Monteverdi Choir",
    ]
    assert album.image is not None


async def test_conductor_comes_before_ensembles_listed_after_soloists(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """The conductor leads the album artists, wherever IDAGIO lists the soloists."""
    participants = ALBUMS["mozart"]["participants"]
    album_data.return_value = {
        **ALBUMS["mozart"],
        "participants": [
            *(x for x in participants if x["type"] == "soloist"),
            *(x for x in participants if x["type"] != "soloist"),
        ][::-1],
    }

    album = await provider.get_album("mozart")

    assert [x.name for x in album.artists] == [
        "Sir John Eliot Gardiner",
        "Monteverdi Choir",
        "English Baroque Soloists",
    ]


async def test_soloists_are_album_artists_without_conductor_or_ensemble(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """A recital album lists its soloists, and not its composer."""
    album_data.return_value = ALBUMS["mahler"]

    album = await provider.get_album("mahler")

    assert [x.name for x in album.artists] == ["André Schuen", "Daniel Heide"]


async def test_composers_are_album_artists_when_nobody_performs(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """An album naming no performer lists its composers."""
    album_data.return_value = {
        **ALBUMS["mahler"],
        "participants": [x for x in ALBUMS["mahler"]["participants"] if x["type"] == "composer"],
    }

    album = await provider.get_album("mahler")

    assert [x.name for x in album.artists] == ["Gustav Mahler"]


async def test_requiem_tracks_get_work_part_movement_and_credits(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """A track gets its work, the part opening its movement, and every role of its recording."""
    album_data.return_value = ALBUMS["mozart"]

    introitus, dies_irae, kyrie = await provider.get_album_tracks("mozart")

    album_data.assert_awaited_once_with("mozart")
    assert introitus.name == "Requiem in D minor KV 626: Introitus: Requiem aeternam"
    assert isinstance(introitus.work, Work)
    assert introitus.work.name == "Requiem in D minor KV 626"
    assert introitus.movement_name == "Introitus: Requiem aeternam"
    assert dies_irae.movement_name == "Sequentia: Dies irae"
    assert (introitus.track_number, introitus.disc_number) == (1, 1)
    assert (ExternalID.ISRC, "NLA508542001") in introitus.external_ids
    assert introitus.metadata.genres == {CLASSICAL_GENRE_NAME}
    assert _credits(introitus) == {
        ArtistRole.COMPOSER: [("Wolfgang Amadeus Mozart", None)],
        ArtistRole.CONDUCTOR: [("Sir John Eliot Gardiner", None)],
        ArtistRole.ENSEMBLE: [("English Baroque Soloists", None)],
        ArtistRole.CHOIR: [("Monteverdi Choir", None)],
        ArtistRole.SOLOIST: [
            ("Barbara Bonney", "soprano vocals"),
            ("Anne Sofie von Otter", "alto vocals"),
            ("Susan Addison", "trombone"),
            ("Hans-Peter Blochwitz", "tenor vocals"),
            ("Sir Willard White", "bass vocals"),
        ],
    }
    # Süssmayr completed the work, which is no credit
    assert "Franz Xaver Süssmayr" not in [x.artist.name for x in introitus.credits]
    assert kyrie.work is not None
    assert kyrie.work.name == "Kyrie in D minor KV 341"
    assert (kyrie.movement_name, kyrie.movement_number) == ("I. Kyrie. Andante maestoso", 1)
    assert [x.name for x in kyrie.artists] == [
        "Sir John Eliot Gardiner",
        "English Baroque Soloists",
        "Monteverdi Choir",
    ]


async def test_orchestra_is_told_from_an_ensemble_by_the_album(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """An ensemble the album names as orchestra is credited as orchestra."""
    album = {**ALBUMS["mozart"]}
    album["participants"] = [
        {**x, "ensemble": {"function": "orchestra"}}
        if x["name"] == "English Baroque Soloists"
        else x
        for x in album["participants"]
    ]
    album_data.return_value = album

    track = (await provider.get_album_tracks("mozart"))[0]

    assert _credits(track)[ArtistRole.ORCHESTRA] == [("English Baroque Soloists", None)]


async def test_song_cycle_gets_numbered_songs_voice_and_piano(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """A song is numbered from its title, the singer and pianist are credited as soloists."""
    album_data.return_value = ALBUMS["mahler"]

    first, second = await provider.get_album_tracks("mahler")

    assert first.work is not None
    assert first.work.name == "Lieder eines fahrenden Gesellen (Version for Voice and Piano)"
    assert (first.movement_name, first.movement_number) == ("1. Wenn mein Schatz Hochzeit macht", 1)
    assert second.movement_number == 2
    assert _credits(first) == {
        ArtistRole.COMPOSER: [("Gustav Mahler", None)],
        ArtistRole.LYRICIST: [("Gustav Mahler", None)],
        ArtistRole.SOLOIST: [("André Schuen", "baritone vocals"), ("Daniel Heide", "piano")],
    }


@pytest.mark.parametrize(
    ("instrument", "credited"),
    [
        ("Mezzo Soprano", "mezzo-soprano vocals"),
        ("Boy Soprano", "boy soprano vocals"),
        ("Bass-baritone", "bass-baritone vocals"),
        ("Child's Voice", "vocals"),
        ("Voice", "vocals"),
        ("Speaker", "spoken vocals"),
        ("Violoncello", "violoncello"),
    ],
)
def test_soloist_is_credited_with_the_voice_or_instrument(
    provider: IdagioProvider, instrument: str, credited: str
) -> None:
    """Each voice IDAGIO names is credited as MusicBrainz writes it."""
    soloist = {"person": {"id": 1, "name": "Beth Taylor"}, "instrument": {"title": instrument}}
    track = parse_track(provider, {"id": 2, "recording": {"soloists": [soloist]}})

    assert _credits(track) == {ArtistRole.SOLOIST: [("Beth Taylor", credited)]}


def test_transcriber_is_credited_as_arranger(provider: IdagioProvider) -> None:
    """The author of a transcription is credited as its arranger."""
    work = {
        "title": "Rhapsody in Blue (1924) (Arr. for Piano and Orchestra)",
        "authors": [
            {"key": "composer", "persons": [{"id": 1, "name": "George Gershwin"}]},
            {"key": "transcription", "persons": [{"id": 2, "name": "Ferde Grofé"}]},
        ],
    }
    track = parse_track(provider, {"id": 3, "piece": {"workpart": {"work": work}}})

    assert _credits(track) == {
        ArtistRole.COMPOSER: [("George Gershwin", None)],
        ArtistRole.ARRANGER: [("Ferde Grofé", None)],
    }


@pytest.mark.parametrize(
    ("quality", "content_type", "bit_rate"),
    [
        ("90", ContentType.FLAC, None),
        ("70", ContentType.AAC, 320),
        ("50", ContentType.AAC, 160),
    ],
)
def test_items_have_the_chosen_quality(
    provider: IdagioProvider, quality: str, content_type: ContentType, bit_rate: int | None
) -> None:
    """Albums and tracks are listed in the stream quality the user chose."""
    provider.config.get_value = Mock(return_value=quality)  # type: ignore[method-assign]

    album = parse_album(provider, ALBUMS["mahler"])
    track = parse_track(provider, ALBUMS["mahler"]["tracks"][0])

    for item in (album, track):
        audio_format = next(iter(item.provider_mappings)).audio_format
        assert (audio_format.content_type, audio_format.bit_rate) == (content_type, bit_rate)


async def test_excerpts_and_whole_works_have_no_movement(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """An excerpt filed as a work of its own, and a whole work, are named by the work alone."""
    album_data.return_value = ALBUMS["source"]

    etude, largo, book_etude, silent_fields = await provider.get_album_tracks("source")

    assert etude.name == (
        "The Art of Finger Dexterity, Studies for Piano op. 740: "
        "Etude No. 14 in G minor (Arr. J. Eichhorn)"
    )
    assert etude.movement_name is None
    assert _credits(etude)[ArtistRole.ARRANGER] == [("Justus Eichhorn", None)]
    assert (largo.version, largo.movement_name) == ("Upright Version", None)
    assert book_etude.work is not None
    assert book_etude.work.name == "The Art of Finger Dexterity, Studies for Piano op. 740"
    assert book_etude.movement_name == 'Book 3: Etude No. 19. Vivace "Extension, the hand quiet"'
    assert (silent_fields.name, silent_fields.movement_name) == ("Silent Fields", None)


async def test_title_with_no_break_space_is_one_whole_work(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """A piece titled as its work, written with a no-break space, is the whole work."""
    album_data.return_value = ALBUMS["tristan"]

    potion_scene = (await provider.get_album_tracks("tristan"))[0]

    assert potion_scene.movement_name is None
    assert potion_scene.name.startswith("Tristan und Isolde WWV 90: Tristan! \u2013 Isolde!")


def test_act_is_part_of_the_work() -> None:
    """A piece in an act belongs to that act of the work, as the shared work helpers name it."""
    piece = load_fixture("act_piece.json")

    result = track_work(piece, piece["title"])

    assert result is not None
    assert result.name == (
        "A Midsummer Night's Dream op. 61 MWV M 13 (Incidental Music and Play), Act I"
    )
    assert (result.movement_name, result.movement_number) == ("II. Scene I.", 2)


async def test_search_finds_albums_and_artists(provider: IdagioProvider) -> None:
    """A search returns IDAGIO's albums and the persons among its top hits."""
    provider._get_search_data = AsyncMock(return_value=load_fixture("search.json"))  # type: ignore[method-assign]

    result = await provider.search("Mozart Requiem", [MediaType.ALBUM, MediaType.ARTIST], 5)

    assert [x.item_id for x in result.albums] == [
        "b0e3fbe1-3dfe-4d54-a7aa-92e03551dd72",
        "95541a44-b55f-4f25-861b-68e61deba38a",
    ]
    assert [(x.item_id, x.name) for x in result.artists] == [("61251", "Wolfgang Amadeus Mozart")]
    assert not result.tracks


async def test_search_puts_the_best_match_first(provider: IdagioProvider) -> None:
    """The artist IDAGIO finds the best match is kept when the search finds more than asked for."""
    data = {
        "top_hits": [{"id": 61214, "kind": "person", "name": "George Frideric Handel"}],
        "artists": {
            "persons": [{"id": 1, "name": "Handel Thomas"}, {"id": 2, "name": "Amanda Handel"}],
            "ensembles": [{"id": 3, "name": "London Handel Players"}],
        },
    }
    provider._get_search_data = AsyncMock(return_value=data)  # type: ignore[method-assign]

    result = await provider.search("handel", [MediaType.ARTIST], 2)

    assert [x.name for x in result.artists] == ["George Frideric Handel", "Handel Thomas"]


async def test_search_for_tracks_alone_sends_no_request(provider: IdagioProvider) -> None:
    """IDAGIO's search has no tracks, so a search for tracks only asks nothing."""
    provider._get_search_data = AsyncMock()  # type: ignore[method-assign]

    result = await provider.search("Mozart Requiem", [MediaType.TRACK])

    provider._get_search_data.assert_not_called()
    assert not result.tracks


async def test_artist_albums_stop_at_the_limit(provider: IdagioProvider) -> None:
    """An artist's album listing is one request and keeps at most 100 albums."""
    album = {k: v for k, v in ALBUMS["mozart"].items() if k != "tracks"}
    provider._get_artist_albums_data = AsyncMock(  # type: ignore[method-assign]
        return_value={"results": [{**album, "id": f"album-{x}"} for x in range(120)]}
    )

    albums = await provider.get_artist_albums("11674176")

    provider._get_artist_albums_data.assert_awaited_once_with("11674176")
    assert len(albums) == 100


def _credits(track: Track) -> dict[ArtistRole, list[tuple[str, str | None]]]:
    """Return the names and instruments of a track's credits, by role in credit order."""
    result: dict[ArtistRole, list[tuple[str, str | None]]] = {}
    for credit in sorted(track.credits, key=lambda x: x.position):
        result.setdefault(credit.role, []).append((credit.artist.name, credit.instrument))
    return result
