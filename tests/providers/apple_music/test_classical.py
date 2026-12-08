"""Tests for the classical details the Apple Music provider reads from its songs."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from music_assistant_models.enums import ArtistRole, MediaType
from music_assistant_models.media_items import Album, Artist, ItemMapping, Work

from music_assistant.constants import CLASSICAL_GENRE_NAME
from music_assistant.helpers.uri import canonical_mapping_url
from music_assistant.providers.apple_music.media import AppleMusicMediaManager
from music_assistant.providers.apple_music.parsers import parse_album, parse_track

if TYPE_CHECKING:
    from music_assistant_models.media_items import Track

# albums with some of their songs, one song with its artists and albums and a composer, as the
# catalog returns them, trimmed from real answers
FIXTURES: dict[str, dict[str, Any]] = json.loads(
    (Path(__file__).parent / "fixtures" / "classical.json").read_text()
)


@pytest.fixture
def provider() -> MagicMock:
    """Stand in for the Apple Music provider."""
    provider = MagicMock()
    provider.instance_id = "apple_music_test"
    provider.domain = "apple_music"
    provider.storefront = "au"
    provider.api_client.get_data = AsyncMock()
    provider.library_manager.mark_purchases_on_sale = AsyncMock()
    return provider


async def test_opera_songs_get_composer_act_and_movement(provider: MagicMock) -> None:
    """The songs of an opera are credited to their composer and read as numbers of an act."""
    first, duet = await _get_album_tracks(provider, "boheme")

    assert (first.name, first.version) == ("La bohème, Act I: Questo mar rosso", "Remastered 2024")
    assert _credits(first) == {ArtistRole.COMPOSER: [("Giacomo Puccini", "Giacomo Puccini")]}
    assert isinstance(first.credits[0].artist, ItemMapping)
    assert isinstance(first.work, Work)
    assert first.work.name == "La bohème, Act I"
    assert (first.movement_name, first.movement_number) == ("Questo mar rosso", None)
    assert duet.version == "Remastered 2024"
    assert (duet.movement_name, duet.movement_number) == ("O soave fanciulla (Love Duet)", None)


async def test_requiem_songs_get_numbered_movements(provider: MagicMock) -> None:
    """A movement keeps its number, the composer loses its no-break space."""
    introitus, dies_irae, sanctus, laudate = await _get_album_tracks(provider, "requiem")

    assert _credits(introitus) == {
        ArtistRole.COMPOSER: [("Wolfgang Amadeus Mozart", "Wolfgang Amadeus Mozart")]
    }
    assert introitus.work is not None
    assert introitus.work.name == "Requiem in D Minor, K. 626"
    assert (introitus.movement_name, introitus.movement_number) == ("I. Introitus. Requiem", 1)
    assert (dies_irae.movement_name, dies_irae.movement_number) == (
        "IIIa. Sequentia 1, Dies irae",
        None,
    )
    assert (sanctus.movement_name, sanctus.movement_number) == ("V. Sanctus", 5)
    assert laudate.version == "Live"
    assert laudate.work is not None
    assert laudate.work.name == "Vesperae solennes de confessore, K. 339"
    assert laudate.movement_number == 5


async def test_songs_without_work_fields_take_the_work_from_their_title(
    provider: MagicMock,
) -> None:
    """A song Apple Music gives no work fields takes its work and movement from its title."""
    first, second = await _get_album_tracks(provider, "kleiber")

    assert _credits(first) == {
        ArtistRole.COMPOSER: [("Ludwig van Beethoven", "Ludwig van Beethoven")]
    }
    assert first.work is not None
    assert first.work.name == "Symphony No. 5 in C Minor, Op. 67"
    assert (first.movement_name, first.movement_number) == ("I. Allegro con brio", 1)
    assert second.movement_number == 2


async def test_single_song_gets_composer_and_work(provider: MagicMock) -> None:
    """A song read on its own gets its composer and work, next to its performing artists."""
    get_track = cast("Any", AppleMusicMediaManager.get_track).__wrapped__
    provider.api_client.get_data.return_value = {"data": [FIXTURES["requiem"]["song"]]}

    track: Track = await get_track(AppleMusicMediaManager(provider), "1440759195")

    assert [x.name for x in track.artists] == [
        "Karita Mattila",
        "Berlin Philharmonic",
        "Claudio Abbado",
        "Schwedischer Rundfunkchor",
        "Kay Johannsen",
    ]
    assert _credits(track) == {
        ArtistRole.COMPOSER: [("Wolfgang Amadeus Mozart", "Wolfgang Amadeus Mozart")]
    }
    assert track.work is not None
    assert track.work.name == "Requiem in D Minor, K. 626"
    assert (track.movement_name, track.movement_number) == ("I. Introitus. Requiem", 1)


def test_composer_link_credits_the_apple_music_artist(provider: MagicMock) -> None:
    """A song's composer link credits the Apple Music artist, with the link MusicBrainz knows."""
    track = parse_track(provider, _with_composers(FIXTURES["requiem"]["song"]))

    composer = track.credits[0].artist
    assert isinstance(composer, Artist)
    assert _credits(track) == {ArtistRole.COMPOSER: [("12374", "Wolfgang Amadeus Mozart")]}
    mapping = next(iter(composer.provider_mappings))
    assert canonical_mapping_url(mapping, MediaType.ARTIST) == (
        "https://music.apple.com/au/artist/12374"
    )
    assert track.work is not None
    assert track.work.name == "Requiem in D Minor, K. 626"


def test_composer_link_to_a_main_artist_credits_that_artist(provider: MagicMock) -> None:
    """A linked composer who is also a main artist of the song is credited as that artist."""
    song = FIXTURES["requiem"]["song"]
    abbado = next(x for x in song["relationships"]["artists"]["data"] if x["id"] == "322685")

    track = parse_track(provider, _with_composers(song, abbado))

    assert _credits(track) == {ArtistRole.COMPOSER: [("322685", "Claudio Abbado")]}
    assert track.credits[0].artist in track.artists


def test_library_song_reads_its_catalog_song(provider: MagicMock) -> None:
    """A library song is read from its catalog song, a library-only song has no attribution."""
    song = FIXTURES["kleiber"]["song"]
    library_song = {
        "id": "i.kleiber1",
        "type": "library-songs",
        "attributes": {
            "name": song["attributes"]["name"],
            "artistName": song["attributes"]["artistName"],
            "genreNames": song["attributes"]["genreNames"],
            "playParams": {"id": "i.kleiber1", "kind": "song", "catalogId": song["id"]},
        },
    }

    track = parse_track(provider, {**library_song, "relationships": {"catalog": {"data": [song]}}})
    linked = parse_track(
        provider,
        {**library_song, "relationships": {"catalog": {"data": [_with_composers(song)]}}},
    )
    library_only = parse_track(provider, library_song)

    assert _credits(track) == {
        ArtistRole.COMPOSER: [("Ludwig van Beethoven", "Ludwig van Beethoven")]
    }
    assert _credits(linked) == {ArtistRole.COMPOSER: [("12374", "Wolfgang Amadeus Mozart")]}
    assert track.work is not None
    assert track.work.name == "Symphony No. 5 in C Minor, Op. 67"
    assert library_only.credits == []
    assert library_only.work is None
    assert library_only.metadata.genres == set(song["attributes"]["genreNames"])


@pytest.mark.parametrize(
    ("name", "movement_name", "movement_number", "expected"),
    [
        ("Kyrie", "Kyrie", 2, ("Kyrie", 2)),
        (
            "Questo mar rosso (Remastered 2024)",
            "Questo mar rosso (Remastered 2024)",
            0,
            (
                "Questo mar rosso",
                None,
            ),
        ),
        ("Requiem in D Minor, K. 626", None, 0, (None, None)),
    ],
)
def test_title_without_work_takes_apple_music_work_fields(
    provider: MagicMock,
    name: str,
    movement_name: str | None,
    movement_number: int,
    expected: tuple[str | None, int | None],
) -> None:
    """A title naming no work gives way to the work, movement and number Apple Music gives."""
    song = copy.deepcopy(FIXTURES["requiem"]["song"])
    song["attributes"].update(name=name, movementName=movement_name, movementNumber=movement_number)

    track = parse_track(provider, song)

    assert track.work is not None
    assert track.work.name == "Requiem in D Minor, K. 626"
    assert (track.movement_name, track.movement_number) == expected


def test_work_fields_lose_their_no_break_spaces(provider: MagicMock) -> None:
    """Apple Music's work and movement names are cleaned of no-break spaces as titles are."""
    song = copy.deepcopy(FIXTURES["requiem"]["song"])
    song["attributes"].update(
        name="Kyrie",
        workName="Requiem in D Minor, K.\xa0626",
        movementName="Kyrie\xa0eleison",
        movementNumber=2,
    )

    track = parse_track(provider, song)

    assert track.work is not None
    assert track.work.name == "Requiem in D Minor, K. 626"
    assert (track.movement_name, track.movement_number) == ("Kyrie eleison", 2)


@pytest.mark.parametrize(
    ("composer_name", "expected"),
    [
        (
            "Johann Sebastian Bach & Charles Gounod",
            ["Johann Sebastian Bach", "Charles Gounod"],
        ),
        (
            "Wolfgang Amadeus Mozart, Franz Xaver Süssmayr & Joseph Eybler",
            ["Wolfgang Amadeus Mozart", "Franz Xaver Süssmayr", "Joseph Eybler"],
        ),
        ("Bach, J.S.", ["Bach, J.S."]),
        ("Lennon & McCartney", ["Lennon & McCartney"]),
        ("D.R.", []),
        ("John Rutter & Traditional", ["John Rutter"]),
        ("Anonymous & Ralph Vaughan Williams", ["Ralph Vaughan Williams"]),
        ("Traditional (Piae Cantiones)", []),
    ],
)
def test_several_composers_are_each_credited(
    provider: MagicMock, composer_name: str, expected: list[str]
) -> None:
    """Composers listed together are credited apart, only when each is named in full."""
    song = copy.deepcopy(FIXTURES["requiem"]["song"])
    song["attributes"]["composerName"] = composer_name

    track = parse_track(provider, song)

    assert [x.artist.name for x in track.credits if x.role == ArtistRole.COMPOSER] == expected
    assert [x.position for x in track.credits] == list(range(len(expected)))


def test_listed_composer_without_a_link_is_credited_by_name(provider: MagicMock) -> None:
    """A song listing more composers than it links to credits the others by name."""
    song = _with_composers(FIXTURES["requiem"]["song"])
    song["attributes"]["composerName"] = "Wolfgang Amadeus\xa0Mozart & Franz Xaver Süssmayr"

    track = parse_track(provider, song)

    assert _credits(track) == {
        ArtistRole.COMPOSER: [
            (FIXTURES["requiem"]["composer"]["id"], "Wolfgang Amadeus Mozart"),
            ("Franz Xaver Süssmayr", "Franz Xaver Süssmayr"),
        ]
    }


def test_linked_composer_spelled_another_way_is_credited_once(provider: MagicMock) -> None:
    """A composer linked under another spelling than listed gets one credit."""
    song = _with_composers(FIXTURES["requiem"]["song"])
    song["attributes"]["composerName"] = "Wolfgang A. Mozart"

    track = parse_track(provider, song)

    assert _credits(track) == {
        ArtistRole.COMPOSER: [(FIXTURES["requiem"]["composer"]["id"], "Wolfgang Amadeus Mozart")]
    }


def test_attribution_names_the_composer_without_a_composer_name(provider: MagicMock) -> None:
    """A classical song without a composer name is credited to the composer of its attribution."""
    song = copy.deepcopy(FIXTURES["requiem"]["song"])
    del song["attributes"]["composerName"]

    track = parse_track(provider, song)

    assert _credits(track) == {
        ArtistRole.COMPOSER: [("Wolfgang Amadeus Mozart", "Wolfgang Amadeus Mozart")]
    }


def test_composer_who_performs_is_credited_as_that_artist(provider: MagicMock) -> None:
    """A composer who is also a main artist of the song is credited as that Apple Music artist."""
    song = copy.deepcopy(FIXTURES["requiem"]["song"])
    song["attributes"]["composerName"] = "Claudio\xa0Abbado"

    track = parse_track(provider, song)

    composer = track.credits[0].artist
    assert isinstance(composer, Artist)
    assert (composer.item_id, composer.name) == ("322685", "Claudio Abbado")


def test_pop_song_comes_out_unchanged(provider: MagicMock) -> None:
    """A song not filed under classical music gets no composer credit, work or movement."""
    song = copy.deepcopy(FIXTURES["kleiber"]["song"])
    attributes = song["attributes"]
    del attributes["attribution"]
    attributes.update(
        name="Interlude: Reprise",
        genreNames=["Pop", "Music"],
        composerName="Max Martin & Shellback",
    )

    track = parse_track(provider, song)
    linked = parse_track(provider, _with_composers(song))

    assert track.credits == []
    assert track.work is None
    assert (track.movement_name, track.movement_number) == (None, None)
    assert track.metadata.genres == {"Pop", "Music"}
    assert track.metadata.performers == {"Max Martin & Shellback"}
    assert linked.to_dict() == track.to_dict()


def test_song_filed_under_classical_without_a_composer_attribution_is_not_classical(
    provider: MagicMock,
) -> None:
    """A song Apple Music files under Classical but attributes to no composer stays as it is."""
    song = copy.deepcopy(FIXTURES["kleiber"]["song"])
    attributes = song["attributes"]
    # Apple Music files jazz and pop albums such as Kind of Blue under Classical too
    del attributes["attribution"]
    attributes.update(name="So What", genreNames=["Jazz", "Music", "Classical"])

    track = parse_track(provider, song)

    assert track.credits == []
    assert track.work is None
    assert track.metadata.genres == {"Jazz", "Music", "Classical"}


def test_classical_song_gets_the_classical_genre(provider: MagicMock) -> None:
    """A classical song gets the Classical genre next to the genres of its storefront."""
    song = copy.deepcopy(FIXTURES["kleiber"]["song"])
    song["attributes"]["genreNames"] = ["Klassik", "Musik", "Orchester"]

    track = parse_track(provider, song)

    assert track.metadata.genres == {"Klassik", "Musik", "Orchester", CLASSICAL_GENRE_NAME}


def test_album_of_songs_without_attribution_is_not_classical(provider: MagicMock) -> None:
    """An album Apple Music files under Classical, with songs attributed to no composer, is not."""
    album = _album_with_songs(FIXTURES["kleiber"]["album"], attributed=1, unattributed=2)
    album["attributes"]["genreNames"] = ["Jazz", "Musik", "Klassik"]

    parsed = cast("Album", parse_album(provider, album))

    assert parsed.metadata.genres == {"Jazz", "Musik", "Klassik"}


def test_album_of_attributed_songs_is_classical(provider: MagicMock) -> None:
    """An album with more than half of its songs attributed to a composer is classical."""
    album = _album_with_songs(FIXTURES["boheme"]["album"], attributed=2, unattributed=1)
    album["attributes"]["genreNames"] = ["Opera", "Music"]

    parsed = cast("Album", parse_album(provider, album))

    assert parsed.metadata.genres == {"Opera", "Music", CLASSICAL_GENRE_NAME}


def test_pop_album_comes_out_unchanged(provider: MagicMock) -> None:
    """An album outside classical music keeps its genres, with or without its songs."""
    album = _album_with_songs(FIXTURES["kleiber"]["album"], attributed=0, unattributed=2)
    album["attributes"]["genreNames"] = ["Pop", "Music"]
    without_songs = copy.deepcopy(album)
    del without_songs["relationships"]

    parsed = cast("Album", parse_album(provider, album))

    assert parsed.metadata.genres == {"Pop", "Music"}
    assert parsed.to_dict() == cast("Album", parse_album(provider, without_songs)).to_dict()


def _album_with_songs(album: dict[str, Any], attributed: int, unattributed: int) -> dict[str, Any]:
    """Return a copy of a fixture album with as many songs with and without an attribution."""
    result = copy.deepcopy(album)
    song = result["relationships"]["tracks"]["data"][0]
    plain = copy.deepcopy(song)
    del plain["attributes"]["attribution"]
    result["relationships"]["tracks"]["data"] = [song] * attributed + [plain] * unattributed
    return result


def _with_composers(song: dict[str, Any], *composers: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a song with composer links, to the fixture composer when none given."""
    result = copy.deepcopy(song)
    result.setdefault("relationships", {})["composers"] = {
        "data": copy.deepcopy(list(composers or [FIXTURES["requiem"]["composer"]]))
    }
    return result


async def _get_album_tracks(provider: MagicMock, album: str) -> list[Track]:
    """Return the songs of a fixture album as the album track listing gives them."""
    get_album_tracks = cast("Any", AppleMusicMediaManager.get_album_tracks).__wrapped__
    provider.api_client.get_data.return_value = {
        "data": FIXTURES[album]["album"]["relationships"]["tracks"]["data"]
    }
    tracks: list[Track] = await get_album_tracks(
        AppleMusicMediaManager(provider), FIXTURES[album]["album"]["id"]
    )
    return tracks


def _credits(track: Track) -> dict[ArtistRole, list[tuple[str, str]]]:
    """Return the item id and name of the artist of each of a track's credits, by role."""
    result: dict[ArtistRole, list[tuple[str, str]]] = {}
    for credit in sorted(track.credits, key=lambda x: x.position):
        result.setdefault(credit.role, []).append((credit.artist.item_id, credit.artist.name))
    return result
