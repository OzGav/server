"""Tests for the IDAGIO library sync and the changes to the account's favourites."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, Mock

import pytest
from music_assistant_models.enums import MediaType, ProviderFeature
from music_assistant_models.errors import InvalidDataError, MediaNotFoundError

from music_assistant.providers.idagio import SUPPORTED_FEATURES
from music_assistant.providers.idagio.parsers import parse_album

from .conftest import load_fixture

if TYPE_CHECKING:
    from music_assistant.providers.idagio import IdagioProvider

FAVORITES: dict[str, dict[str, Any]] = load_fixture("favorites.json")
TRACKS_ALBUM = "f78e86ad-fed0-473a-8a9e-570563357858"
RECORDING_ALBUM = "6e882d8e-2101-46cb-9d60-a501046cd4c9"
FAVORITE_ALBUM = "4edcb7ea-42bd-43c1-81a3-df6357dfb7e1"


@pytest.fixture
def api(provider: IdagioProvider) -> AsyncMock:
    """Stand in for the API requests of the provider, answering the saved favourites."""

    async def answer(method: str, path: str, **_kwargs: Any) -> dict[str, Any]:
        if method == "GET" and path.startswith("v2.0/me/favorites/"):
            return copy.deepcopy(FAVORITES[path.rpartition("/")[2]])
        return {}

    provider._api_request = AsyncMock(side_effect=answer)  # type: ignore[method-assign]
    return provider._api_request


@pytest.fixture
def album_data(provider: IdagioProvider) -> AsyncMock:
    """Stand in for the cached album request, with the albums of the favourite tracks."""
    albums = {TRACKS_ALBUM: _tracks_album(), RECORDING_ALBUM: _recording_album()}

    async def album(album_id: str) -> dict[str, Any]:
        if album_id not in albums:
            raise MediaNotFoundError(album_id)
        return albums[album_id]

    provider._get_album_data = AsyncMock(side_effect=album)  # type: ignore[method-assign]
    return provider._get_album_data


def test_library_and_its_changes_are_offered() -> None:
    """The library sync settings and the heart button need the library features."""
    assert {
        ProviderFeature.LIBRARY_ALBUMS,
        ProviderFeature.LIBRARY_TRACKS,
        ProviderFeature.LIBRARY_ARTISTS,
        ProviderFeature.LIBRARY_ALBUMS_EDIT,
        ProviderFeature.LIBRARY_TRACKS_EDIT,
        ProviderFeature.LIBRARY_ARTISTS_EDIT,
    } <= SUPPORTED_FEATURES
    assert ProviderFeature.LIBRARY_PLAYLISTS not in SUPPORTED_FEATURES


async def test_favourite_albums_and_artists_are_synced(
    provider: IdagioProvider, api: AsyncMock
) -> None:
    """The favourite albums and artists come in as they are, one request each."""
    albums = [x async for x in provider.get_library_albums()]
    artists = [x async for x in provider.get_library_artists()]

    assert [(x.item_id, x.name, x.version) for x in albums] == [
        (FAVORITE_ALBUM, "Brahms \u2013 Reger: Song Transcriptions", "Extended Edition")
    ]
    assert [x.name for x in albums[0].artists] == ["Rudolf Buchbinder"]
    assert [(x.item_id, x.name) for x in artists] == [("12436493", "Víkingur Ólafsson")]
    assert api.await_count == 2


async def test_favourites_are_read_page_by_page(provider: IdagioProvider, api: AsyncMock) -> None:
    """A list is read with the cursor of each page until IDAGIO gives no next one."""
    artist = FAVORITES["artists"]["results"][0]
    api.side_effect = [
        {"results": [artist], "meta": {"cursor": {"current": "0", "next": "50"}}},
        {"results": [{**artist, "id": 1, "name": "Second Page"}], "meta": {"cursor": {}}},
    ]

    artists = [x async for x in provider.get_library_artists()]

    assert [x.name for x in artists] == ["Víkingur Ólafsson", "Second Page"]
    first, second = api.await_args_list
    assert first.kwargs["params"] == {"limit": "50"}
    assert second.kwargs["params"] == {"limit": "50", "cursor": "50"}


async def test_repeated_page_is_an_error(provider: IdagioProvider, api: AsyncMock) -> None:
    """A page IDAGIO gives again is an error, so the sync removes nothing from the library."""
    artist = FAVORITES["artists"]["results"][0]
    page = {"results": [artist], "meta": {"cursor": {"current": "0", "next": "50"}}}
    api.side_effect = [page, page]

    with pytest.raises(InvalidDataError, match="same page of favourite artists twice"):
        _ = [x async for x in provider.get_library_artists()]

    assert api.await_count == 2


@pytest.mark.usefixtures("api")
async def test_favourite_tracks_and_recordings_come_with_their_albums(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """Favourite tracks, and the tracks a favourite recording lists, come from their albums."""
    tracks = [x async for x in provider.get_library_tracks()]

    assert [x.item_id for x in tracks] == ["139810736", "139810735", "26252116", "26252126"]
    adagio = tracks[0]
    assert adagio.album is not None
    assert adagio.album.name == "Beethoven: String Quartets"
    assert adagio.track_number == 2
    assert adagio.work is not None
    assert adagio.work.name == "String Quartet No. 1 in F major op. 18/1"
    bach = tracks[2]
    assert bach.album is not None
    assert bach.album.name == "Bach Recital"
    # one request per album, whatever the number of its tracks
    assert sorted(x.args[0] for x in album_data.await_args_list) == [
        RECORDING_ALBUM,
        TRACKS_ALBUM,
    ]


@pytest.mark.usefixtures("api")
async def test_favourite_track_on_a_later_album_of_its_recording_comes_with_it(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """A track on another album of its recording than the first comes with that album."""
    first_album = {"id": "first", "title": "Other Edition", "participants": [], "tracks": []}
    found = album_data.side_effect

    async def album(album_id: str) -> dict[str, Any]:
        if album_id == "first":
            return first_album
        result: dict[str, Any] = await found(album_id)
        return result

    album_data.side_effect = album
    track_obj = copy.deepcopy(FAVORITES["tracks"]["results"][0])
    track_obj["recording"]["albums"] = ["first", TRACKS_ALBUM]
    provider._get_track_data = AsyncMock(return_value=track_obj)  # type: ignore[method-assign]

    track = await provider.get_track(str(track_obj["id"]))

    assert track.album is not None
    assert track.album.name == "Beethoven: String Quartets"
    assert [x.args[0] for x in album_data.await_args_list] == ["first", TRACKS_ALBUM]


@pytest.mark.usefixtures("api")
async def test_favourite_track_missing_from_its_album_comes_without_it(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """A favourite track its album does not hold still comes in, read from the favourite."""
    album_data.side_effect = MediaNotFoundError("gone")

    tracks = [x async for x in provider.get_library_tracks()]

    assert [x.item_id for x in tracks] == ["139810736", "139810735"]
    assert tracks[0].album is None
    assert tracks[0].movement_name == "II. Adagio affettuoso ed appassionato"


@pytest.mark.usefixtures("api")
async def test_tracks_of_a_favourite_recording_without_its_album_are_reported(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """The tracks of a favourite recording that no album holds are reported to the sync."""
    album_data.side_effect = MediaNotFoundError("gone")
    provider.report_skipped_sync_item = Mock()  # type: ignore[method-assign]

    tracks = [x async for x in provider.get_library_tracks()]

    recording = FAVORITES["recordings"]["results"][0]
    assert [x.args[:2] for x in provider.report_skipped_sync_item.call_args_list] == [
        (MediaType.TRACK, str(x["id"])) for x in recording["tracks"]
    ]
    assert len(tracks) == 2


async def test_track_on_its_own_comes_from_its_album(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """A track asked for on its own comes from the album IDAGIO lists for its recording."""
    track_obj = copy.deepcopy(FAVORITES["tracks"]["results"][0])
    provider._get_track_data = AsyncMock(return_value=track_obj)  # type: ignore[method-assign]

    track = await provider.get_track(str(track_obj["id"]))

    assert track.album is not None
    assert track.album.name == "Beethoven: String Quartets"
    assert track.track_number == 2
    album_data.assert_awaited_once_with(TRACKS_ALBUM)


async def test_track_on_its_own_without_its_album_comes_alone(
    provider: IdagioProvider, album_data: AsyncMock
) -> None:
    """A track whose album IDAGIO no longer has still comes in, without the album."""
    album_data.side_effect = MediaNotFoundError("gone")
    track_obj = copy.deepcopy(FAVORITES["tracks"]["results"][0])
    provider._get_track_data = AsyncMock(return_value=track_obj)  # type: ignore[method-assign]

    track = await provider.get_track(str(track_obj["id"]))

    assert track.album is None
    assert track.movement_name == "II. Adagio affettuoso ed appassionato"


@pytest.mark.parametrize(
    ("media_type", "item_id", "kind", "body"),
    [
        (MediaType.ALBUM, FAVORITE_ALBUM, "albums", [FAVORITE_ALBUM]),
        (MediaType.TRACK, "139810736", "tracks", ["139810736"]),
        (MediaType.ARTIST, "12436493", "artists", ["12436493"]),
    ],
)
async def test_heart_adds_and_removes_favourites(
    provider: IdagioProvider,
    api: AsyncMock,
    media_type: MediaType,
    item_id: str,
    kind: str,
    body: list[Any],
) -> None:
    """Adding and removing send the item's id in a list to its favourites address."""
    album = parse_album(provider, FAVORITES["albums"]["results"][0])
    item = album if media_type == MediaType.ALBUM else AsyncMock(media_type=media_type)
    item.item_id = item_id

    assert await provider.library_add(item)
    if media_type != MediaType.TRACK:
        assert await provider.library_remove(item_id, media_type)

    added = api.await_args_list[0]
    assert added.args == ("POST", f"v2.0/me/favorites/{kind}")
    assert added.kwargs["json"] == body
    if media_type != MediaType.TRACK:
        removed = api.await_args_list[1]
        assert removed.args == ("DELETE", f"v2.0/me/favorites/{kind}")
        assert removed.kwargs["json"] == body


async def test_removing_a_track_of_a_favourite_recording_removes_the_recording(
    provider: IdagioProvider, api: AsyncMock
) -> None:
    """A track in the library by its recording takes the recording out of the favourites."""
    assert await provider.library_remove("26252121", MediaType.TRACK)

    calls = [(x.args, x.kwargs.get("json")) for x in api.await_args_list]
    assert calls[2:] == [(("DELETE", "v2.0/me/favorites/recordings"), ["26252108"])]


async def test_removing_tracks_reads_the_favourites_once(
    provider: IdagioProvider, api: AsyncMock
) -> None:
    """Removing several tracks reads the favourites once and removes only what is a favourite."""
    assert await provider.library_remove("26252121", MediaType.TRACK)
    assert await provider.library_remove("26252116", MediaType.TRACK)
    assert await provider.library_remove("139810736", MediaType.TRACK)

    calls = [(x.args, x.kwargs.get("json")) for x in api.await_args_list]
    assert [x[0] for x in calls[:2]] == [
        ("GET", "v2.0/me/favorites/tracks"),
        ("GET", "v2.0/me/favorites/recordings"),
    ]
    assert calls[2:] == [
        (("DELETE", "v2.0/me/favorites/recordings"), ["26252108"]),
        (("DELETE", "v2.0/me/favorites/tracks"), ["139810736"]),
    ]


@pytest.mark.usefixtures("album_data")
async def test_sync_notes_the_favourites_for_removal(
    provider: IdagioProvider, api: AsyncMock
) -> None:
    """After a sync, removing tracks needs no new read, and an album's track sends nothing."""
    _ = [x async for x in provider.get_library_tracks()]
    api.reset_mock()

    assert await provider.library_remove("26252121", MediaType.TRACK)
    assert await provider.library_remove("1", MediaType.TRACK)

    assert [x.args for x in api.await_args_list] == [
        ("DELETE", "v2.0/me/favorites/recordings"),
    ]


async def test_refused_removal_is_a_clear_error(provider: IdagioProvider, api: AsyncMock) -> None:
    """A favourite track IDAGIO refuses to remove fails with a message."""
    answer = api.side_effect

    async def refuse_delete(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if method == "DELETE":
            raise InvalidDataError("IDAGIO answered 400")
        result: dict[str, Any] = await answer(method, path, **kwargs)
        return result

    api.side_effect = refuse_delete

    with pytest.raises(InvalidDataError) as err:
        await provider.library_remove("139810736", MediaType.TRACK)

    assert err.value.translation_key == "favorite_refused"


async def test_refused_change_is_a_clear_error(provider: IdagioProvider, api: AsyncMock) -> None:
    """A change IDAGIO refuses, such as a seventh item on a free plan, fails with a message."""
    api.side_effect = InvalidDataError("IDAGIO answered 403")
    album = parse_album(provider, FAVORITES["albums"]["results"][0])

    with pytest.raises(InvalidDataError) as err:
        await provider.library_add(album)

    assert err.value.translation_key == "favorite_refused"


def _tracks_album() -> dict[str, Any]:
    """Return an album holding the favourite tracks, built from their own answers."""
    tracks = FAVORITES["tracks"]["results"]
    return {
        "id": TRACKS_ALBUM,
        "title": "Beethoven: String Quartets",
        "participants": [],
        "tracks": [
            {**tracks[1], "id": 1},
            copy.deepcopy(tracks[0]),
            copy.deepcopy(tracks[1]),
        ],
    }


def _recording_album() -> dict[str, Any]:
    """Return an album with two of the tracks the favourite recording lists, and another."""
    recording = FAVORITES["recordings"]["results"][0]
    work = recording["work"]

    def track(track_id: int, title: str) -> dict[str, Any]:
        return {
            "id": track_id,
            "duration": 200,
            "piece": {"title": title, "workpart": {"title": "", "work": work}},
            "recording": {k: v for k, v in recording.items() if k != "tracks"},
        }

    return {
        "id": RECORDING_ALBUM,
        "title": "Bach Recital",
        "participants": [],
        "tracks": [
            track(26252116, "I. Allegro"),
            track(1, "Other"),
            track(26252126, "III. Presto"),
        ],
    }
