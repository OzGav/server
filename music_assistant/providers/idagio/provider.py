"""The IDAGIO music provider: search, browse and play IDAGIO's classical catalogue."""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING, Any, cast

from music_assistant_models.config_entries import ConfigEntry, ConfigValueOption
from music_assistant_models.enums import ConfigEntryType, ContentType, MediaType, StreamType
from music_assistant_models.errors import (
    InvalidDataError,
    LoginFailed,
    MediaNotFoundError,
    RateLimited,
    ResourceTemporarilyUnavailable,
    SetupFailedError,
)
from music_assistant_models.media_items import AudioFormat, MediaItemType, SearchResults
from music_assistant_models.streamdetails import StreamDetails

from music_assistant.constants import CONF_ENTRY_UNOFFICIAL_PROVIDER, CONF_PASSWORD
from music_assistant.controllers.cache import use_cache
from music_assistant.helpers.app_vars import app_var
from music_assistant.helpers.datetime import utc_timestamp
from music_assistant.helpers.json import json_loads
from music_assistant.helpers.throttle_retry import (
    ThrottlerManager,
    parse_retry_after,
    throttle_with_retries,
)
from music_assistant.helpers.util import lock
from music_assistant.models.music_provider import ARTIST_ALBUMS_LIMIT, MusicProvider

from .constants import (
    API_URL,
    APP_VERSION,
    CACHE_ITEM_SECONDS,
    CACHE_LISTING_SECONDS,
    CLIENT_TYPE,
    CONF_ACCESS_TOKEN,
    CONF_DEVICE_ID,
    CONF_EMAIL,
    CONF_QUALITY,
    CONF_TOKEN_EXPIRY,
    FAVORITES_PAGE_SIZE,
    PLAN_CHECK_INTERVAL,
    QUALITY_HIGH,
    QUALITY_LOSSLESS,
    QUALITY_NORMAL,
    RECORDING_ALBUMS_LIMIT,
    REQUIRE_PAID_PLAN,
    TOKEN_EXPIRY_MARGIN,
    USER_AGENT,
)
from .parsers import parse_album, parse_album_tracks, parse_artist, parse_track
from .streaming import stream_audio

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Mapping

    from music_assistant_models.media_items import Album, Artist, Track

OAUTH_PATH = "v2.1/oauth"
FAVORITES_PATH = "v2.0/me/favorites"
# the favourites list of each media type the library holds
_FAVORITE_KINDS = {
    MediaType.ALBUM: "albums",
    MediaType.TRACK: "tracks",
    MediaType.ARTIST: "artists",
}


class IdagioAuthError(LoginFailed):
    """Raised when IDAGIO does not accept the login or the access token."""


class IdagioProvider(MusicProvider):
    """Play and browse the classical catalogue of IDAGIO."""

    # one rate limit for all IDAGIO accounts, as they share the app's client id
    throttler = ThrottlerManager(rate_limit=1, period=1)

    _device_id: str = ""
    _access_token: str | None = None
    _token_expiry: float = 0
    _plan_checked_at: float = 0
    # the favourite tracks, and the favourite recordings that hold each track, as last read
    _favorite_track_ids: set[str] | None = None
    _recordings_of_track: dict[str, set[str]] | None = None

    @property
    def max_concurrent_streams(self) -> int:
        """Return 1: IDAGIO plays on one device of an account at a time."""
        return 1

    async def get_config_entries(self) -> tuple[ConfigEntry, ...]:
        """Return the options of an IDAGIO instance."""
        return (
            CONF_ENTRY_UNOFFICIAL_PROVIDER,
            ConfigEntry(
                key=CONF_QUALITY,
                type=ConfigEntryType.STRING,
                default_value=QUALITY_LOSSLESS,
                options=[
                    ConfigValueOption(QUALITY_LOSSLESS),
                    ConfigValueOption(QUALITY_HIGH),
                    ConfigValueOption(QUALITY_NORMAL),
                ],
            ),
        )

    async def handle_async_init(self) -> None:
        """Log in to IDAGIO, or reuse the stored login, and check the plan of the account."""
        if not self.get_setup_value(CONF_EMAIL) or not self.get_setup_value(CONF_PASSWORD):
            raise LoginFailed("No IDAGIO email or password set")
        if not app_var("idagio_client_id") or not app_var("idagio_client_secret"):
            raise SetupFailedError(
                "This build has no IDAGIO app values",
                translation_key="app_values_missing",
                translation_owner=self.translation_owner,
            )
        self._device_id = str(self.get_setup_value(CONF_DEVICE_ID) or "")
        if not self._device_id:
            # IDAGIO knows the apps by their device, so this instance keeps the same one
            self._device_id = secrets.token_hex(8)
            self._update_setup_data(CONF_DEVICE_ID, self._device_id)
        self._access_token = str(self.get_setup_value(CONF_ACCESS_TOKEN) or "") or None
        self._token_expiry = float(cast("float", self.get_setup_value(CONF_TOKEN_EXPIRY) or 0))
        await self._check_plan()

    async def search(
        self, search_query: str, media_types: list[MediaType], limit: int = 5
    ) -> SearchResults:
        """
        Search IDAGIO for albums and artists.

        :param search_query: The words to search for.
        :param media_types: The media types to return.
        :param limit: The most items to return of each media type.
        """
        result = SearchResults()
        if not {MediaType.ALBUM, MediaType.ARTIST} & set(media_types):
            return result
        data = await self._get_search_data(search_query)
        if MediaType.ALBUM in media_types:
            result.albums = [parse_album(self, x) for x in (data.get("albums") or [])[:limit]]
        if MediaType.ARTIST in media_types:
            artists = data.get("artists") or {}
            artist_objs = [
                *(artists.get("persons") or []),
                *(artists.get("ensembles") or []),
                *(x for x in data.get("top_hits") or [] if x.get("kind") in ("person", "ensemble")),
            ]
            unique: dict[str, dict[str, Any]] = {}
            for artist_obj in artist_objs:
                if artist_obj.get("id"):
                    unique.setdefault(str(artist_obj["id"]), artist_obj)
            result.artists = [parse_artist(self, x) for x in list(unique.values())[:limit]]
        return result

    async def get_library_artists(self) -> AsyncGenerator[Artist]:
        """Yield the artists of the account's IDAGIO favourites."""
        async for artist_obj in self._get_favorites("artists"):
            if artist_obj.get("id"):
                yield parse_artist(self, artist_obj)

    async def get_library_albums(self) -> AsyncGenerator[Album]:
        """Yield the albums of the account's IDAGIO favourites."""
        async for album_obj in self._get_favorites("albums"):
            if album_obj.get("id"):
                yield parse_album(self, album_obj)

    async def get_library_tracks(self) -> AsyncGenerator[Track]:
        """
        Yield the tracks of the account's IDAGIO favourites, and those of its favourite recordings.

        Each track comes with its album, the first IDAGIO lists for its recording that holds it.
        """
        album_tracks: dict[str, dict[str, Track]] = {}
        yielded: set[str] = set()
        favorite_track_ids: set[str] = set()
        recordings_of_track: dict[str, set[str]] = {}
        async for track_obj in self._get_favorites("tracks"):
            track_id = str(track_obj.get("id") or "")
            if not track_id or track_id in yielded:
                continue
            favorite_track_ids.add(track_id)
            tracks = await self._get_album_tracks_holding(
                track_obj.get("recording"), track_id, album_tracks
            )
            # a track on none of those albums still comes in, without its album
            yield tracks.get(track_id) or parse_track(self, track_obj)
            yielded.add(track_id)
        async for recording_obj in self._get_favorites("recordings"):
            track_ids = _add_recording_tracks(recordings_of_track, recording_obj)
            if not track_ids:
                continue
            tracks = await self._get_album_tracks_holding(recording_obj, track_ids[0], album_tracks)
            if not tracks:
                self.logger.debug(
                    "No album of favourite recording %s holds its tracks", recording_obj.get("id")
                )
            for track_id in track_ids:
                if track_id in tracks and track_id not in yielded:
                    yield tracks[track_id]
                    yielded.add(track_id)
        self._favorite_track_ids = favorite_track_ids
        self._recordings_of_track = recordings_of_track

    async def library_add(self, item: MediaItemType) -> bool:
        """Add an album, track or artist to the account's IDAGIO favourites."""
        if not (kind := _FAVORITE_KINDS.get(item.media_type)):
            return False
        await self._change_favorite("POST", kind, item.item_id)
        if item.media_type == MediaType.TRACK and self._favorite_track_ids is not None:
            self._favorite_track_ids.add(item.item_id)
        return True

    async def library_remove(self, prov_item_id: str, media_type: MediaType) -> bool:
        """
        Remove an album, track or artist from the account's IDAGIO favourites.

        A track the library holds because its recording is a favourite takes that recording out
        of the favourites, with all of its tracks. A track that is no favourite, such as one of
        an album's tracks, is left as it is.
        """
        if not (kind := _FAVORITE_KINDS.get(media_type)):
            return False
        if media_type == MediaType.TRACK:
            await self._remove_track(prov_item_id)
        else:
            await self._change_favorite("DELETE", kind, prov_item_id)
        return True

    async def get_artist(self, prov_artist_id: str) -> Artist:
        """Return the IDAGIO person or ensemble with the given id."""
        data = await self._get_artist_data(prov_artist_id)
        artist_obj = data.get("result") or data
        return parse_artist(self, {"id": prov_artist_id, **artist_obj})

    async def get_artist_albums(self, prov_artist_id: str) -> list[Album]:
        """Return the albums of an IDAGIO artist, at most ARTIST_ALBUMS_LIMIT of them."""
        data = await self._get_artist_albums_data(prov_artist_id)
        album_objs = data.get("results") or data.get("result") or []
        return [parse_album(self, x) for x in album_objs[:ARTIST_ALBUMS_LIMIT] if x.get("id")]

    async def get_album(self, prov_album_id: str) -> Album:
        """Return the IDAGIO album with the given id."""
        return parse_album(self, await self._get_album_data(prov_album_id))

    async def get_album_tracks(self, prov_album_id: str) -> list[Track]:
        """Return the tracks of an IDAGIO album, with their works and credits."""
        return parse_album_tracks(self, await self._get_album_data(prov_album_id))

    async def get_track(self, prov_track_id: str) -> Track:
        """Return the IDAGIO track with the given id, with its album when IDAGIO lists one."""
        track_obj = await self._get_track_data(prov_track_id)
        tracks = await self._get_album_tracks_holding(track_obj.get("recording"), prov_track_id, {})
        return tracks.get(prov_track_id) or parse_track(self, track_obj)

    async def get_stream_details(
        self, item_id: str, media_type: MediaType = MediaType.TRACK
    ) -> StreamDetails:
        """Return the details to stream an IDAGIO track."""
        if utc_timestamp() - self._plan_checked_at > PLAN_CHECK_INTERVAL:
            await self._check_plan()
        data = await self._api_request(
            "POST",
            "v2.0/streams/bulk",
            params={
                "quality": str(self.config.get_value(CONF_QUALITY)),
                "client_type": CLIENT_TYPE,
                "client_version": APP_VERSION,
                "device_id": self._device_id,
            },
            json={"ids": [int(item_id) if item_id.isdecimal() else item_id]},
        )
        url = next(
            (
                x["url"]
                for x in data.get("results") or []
                if str(x.get("id")) == item_id and x.get("url")
            ),
            None,
        )
        if not url:
            raise MediaNotFoundError(f"IDAGIO has no audio for track {item_id}")
        return StreamDetails(
            item_id=item_id,
            provider=self.instance_id,
            # IDAGIO may give another format than asked for, ffmpeg reads it from the audio
            audio_format=AudioFormat(content_type=ContentType.UNKNOWN),
            stream_type=StreamType.CUSTOM,
            data={"url": url},
            # the file is only read from its start, ffmpeg skips to the position
            can_seek=False,
            allow_seek=True,
        )

    async def get_audio_stream(
        self, streamdetails: StreamDetails, seek_position: int = 0
    ) -> AsyncGenerator[bytes]:
        """Return the audio of an IDAGIO track, decrypted in memory."""
        async for chunk in stream_audio(self.mass.http_session, streamdetails.data["url"]):
            yield chunk

    @use_cache(CACHE_LISTING_SECONDS, allow_expired_cache=True)
    async def _get_search_data(self, search_query: str) -> dict[str, Any]:
        """Return what IDAGIO finds for the search words."""
        return await self._api_request(
            "GET", "v1.8/lucene/search", params={"term": search_query, "full": "true"}
        )

    @use_cache(CACHE_ITEM_SECONDS, allow_expired_cache=True)
    async def _get_album_data(self, prov_album_id: str) -> dict[str, Any]:
        """Return an IDAGIO album with its tracks, their works and recordings."""
        data = await self._api_request("GET", f"v2.0/metadata/albums/{prov_album_id}")
        if not (result := data.get("result")):
            raise MediaNotFoundError(f"IDAGIO album {prov_album_id} not found")
        return cast("dict[str, Any]", result)

    @use_cache(CACHE_ITEM_SECONDS, allow_expired_cache=True)
    async def _get_track_data(self, prov_track_id: str) -> dict[str, Any]:
        """Return an IDAGIO track with its work and recording."""
        data = await self._api_request("GET", f"v2.0/metadata/tracks/{prov_track_id}")
        if not (result := data.get("result")):
            raise MediaNotFoundError(f"IDAGIO track {prov_track_id} not found")
        return cast("dict[str, Any]", result)

    @use_cache(CACHE_ITEM_SECONDS, allow_expired_cache=True)
    async def _get_artist_data(self, prov_artist_id: str) -> dict[str, Any]:
        """Return an IDAGIO person or ensemble."""
        return await self._api_request("GET", f"artists.v3/{prov_artist_id}")

    @use_cache(CACHE_LISTING_SECONDS, allow_expired_cache=True)
    async def _get_artist_albums_data(self, prov_artist_id: str) -> dict[str, Any]:
        """Return the first page of the albums of an IDAGIO artist."""
        return await self._api_request(
            "GET",
            "v2.0/metadata/albums/filter",
            params={
                "artist": prov_artist_id,
                "sort": "copyrightYear",
                "limit": str(ARTIST_ALBUMS_LIMIT),
            },
        )

    async def _get_favorites(self, kind: str) -> AsyncGenerator[dict[str, Any]]:
        """Yield every item of one of the account's favourites lists, page by page."""
        cursor: str | None = None
        previous_ids: list[Any] = []
        while True:
            params = {"limit": str(FAVORITES_PAGE_SIZE)}
            if cursor:
                params["cursor"] = cursor
            data = await self._api_request("GET", f"{FAVORITES_PATH}/{kind}", params=params)
            results = data.get("results") or []
            ids = [x.get("id") for x in results]
            if results and ids == previous_ids:
                self.logger.warning(
                    "IDAGIO gave the same page of favourite %s twice, the rest is not read", kind
                )
                return
            for item in results:
                yield item
            next_cursor = ((data.get("meta") or {}).get("cursor") or {}).get("next")
            if not results or not next_cursor or str(next_cursor) == cursor:
                return
            previous_ids, cursor = ids, str(next_cursor)

    async def _change_favorite(self, method: str, kind: str, item_id: str) -> None:
        """Add (POST) or remove (DELETE) one item of the account's favourites."""
        self.logger.debug("%s IDAGIO favourite %s %s", method, kind, item_id)
        try:
            await self._api_request(
                method,
                f"{FAVORITES_PATH}/{kind}",
                # IDAGIO wants the ids as text, also the numeric ones of tracks and artists
                json=[item_id],
            )
        except InvalidDataError as err:
            raise InvalidDataError(
                f"IDAGIO refused to change the favourite {item_id}: {err}",
                translation_key="favorite_refused",
                translation_owner=self.translation_owner,
            ) from err

    @lock
    async def _remove_track(self, prov_track_id: str) -> None:
        """Remove a track from the favourites, with the favourite recordings that hold it."""
        if self._favorite_track_ids is None or self._recordings_of_track is None:
            favorite_track_ids = {
                str(x["id"]) async for x in self._get_favorites("tracks") if x.get("id")
            }
            recordings_of_track: dict[str, set[str]] = {}
            async for recording_obj in self._get_favorites("recordings"):
                _add_recording_tracks(recordings_of_track, recording_obj)
            self._favorite_track_ids = favorite_track_ids
            self._recordings_of_track = recordings_of_track
        recording_ids = self._recordings_of_track.pop(prov_track_id, set())
        for recording_id in recording_ids:
            await self._change_favorite("DELETE", "recordings", recording_id)
        for other_recording_ids in self._recordings_of_track.values():
            other_recording_ids.difference_update(recording_ids)
        if prov_track_id in self._favorite_track_ids:
            await self._change_favorite("DELETE", "tracks", prov_track_id)
            self._favorite_track_ids.discard(prov_track_id)
        elif not recording_ids:
            self.logger.debug("IDAGIO track %s is no favourite, nothing to remove", prov_track_id)

    async def _get_album_tracks_holding(
        self, recording: Any, track_id: str, album_tracks: dict[str, dict[str, Track]]
    ) -> dict[str, Track]:
        """
        Return the tracks of the first album IDAGIO lists for a recording that holds the track.

        :param recording: The recording, with the ids of the albums it is on.
        :param track_id: The track to find.
        :param album_tracks: The albums already read, see _get_tracks_of_album.
        """
        albums = recording.get("albums") if isinstance(recording, dict) else None
        # each album gives a recording its own track ids, so the track is on one of them
        for album_id in (albums or [])[:RECORDING_ALBUMS_LIMIT]:
            tracks = await self._get_tracks_of_album(str(album_id), album_tracks)
            if track_id in tracks:
                return tracks
        return {}

    async def _get_tracks_of_album(
        self, album_id: str, album_tracks: dict[str, dict[str, Track]]
    ) -> dict[str, Track]:
        """Return the tracks of an album by id, parsed once for each album_tracks given."""
        if album_id not in album_tracks:
            try:
                album_data = await self._get_album_data(album_id)
            except MediaNotFoundError:
                self.logger.debug("Album %s of a favourite is not on IDAGIO", album_id)
                album_data = {}
            tracks = parse_album_tracks(self, album_data) if album_data else []
            album_tracks[album_id] = {x.item_id: x for x in tracks}
        return album_tracks[album_id]

    async def _check_plan(self) -> None:
        """Check that the account has a paid plan, which playing IDAGIO on demand needs."""
        user = (await self._api_request("GET", "v2.1/user")).get("result") or {}
        self._plan_checked_at = utc_timestamp()
        if REQUIRE_PAID_PLAN and not user.get("premium"):
            raise LoginFailed(
                "This provider requires a Premium Audio plan",
                translation_key="paid_plan_required",
                translation_owner=self.translation_owner,
            )

    async def _api_request(
        self, method: str, path: str, *, params: dict[str, str] | None = None, json: Any = None
    ) -> dict[str, Any]:
        """Send a request to the IDAGIO API as the logged in account, logging in when needed."""
        token = await self._get_access_token()
        try:
            return await self._send(method, path, token=token, params=params, json=json)
        except IdagioAuthError:
            # the token was revoked before it expired
            if self._access_token == token:
                self._access_token = None
            token = await self._get_access_token()
            return await self._send(method, path, token=token, params=params, json=json)

    @lock
    async def _get_access_token(self) -> str:
        """Return a valid access token, logging in when there is none."""
        if self._access_token and self._token_expiry > utc_timestamp() + TOKEN_EXPIRY_MARGIN:
            return self._access_token
        try:
            data = await self._send(
                "POST",
                OAUTH_PATH,
                form={
                    "client_id": app_var("idagio_client_id"),
                    "client_secret": app_var("idagio_client_secret"),
                    "username": str(self.get_setup_value(CONF_EMAIL)),
                    "password": str(self.get_setup_value(CONF_PASSWORD)),
                    "grant_type": "password",
                },
            )
        except IdagioAuthError as err:
            raise LoginFailed(
                "IDAGIO did not accept the email or password.",
                translation_key="login_rejected",
                translation_owner=self.translation_owner,
            ) from err
        if not (token := data.get("access_token")):
            raise LoginFailed("IDAGIO gave no access token")
        self._access_token = str(token)
        self._token_expiry = utc_timestamp() + float(data.get("expires_in") or 0)
        self._update_setup_data(CONF_ACCESS_TOKEN, self._access_token)
        self._update_setup_data(CONF_TOKEN_EXPIRY, int(self._token_expiry))
        self.logger.debug("Logged in to IDAGIO")
        return self._access_token

    @throttle_with_retries
    async def _send(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        params: dict[str, str] | None = None,
        json: Any = None,
        form: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Send one request to the IDAGIO API and return its answer."""
        headers = {
            "User-Agent": USER_AGENT,
            "X-Client": "android",
            "X-Client-Version": APP_VERSION,
            "X-Device-ID": self._device_id,
            "X-Device-Class": "PHONE",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        async with self.mass.http_session.request(
            method, f"{API_URL}{path}", headers=headers, params=params, json=json, data=form
        ) as response:
            if response.status == 429:
                retry_after = response.headers.get("Retry-After")
                raise RateLimited(
                    "Rate limited by IDAGIO", backoff_time=parse_retry_after(retry_after)
                )
            if response.status in (502, 503, 504):
                raise ResourceTemporarilyUnavailable(backoff_time=30)
            # a rejected login answers 400 or 401, a rejected token 401
            if response.status == 401 or (path == OAUTH_PATH and response.status in (400, 403)):
                raise IdagioAuthError(f"IDAGIO refused the login ({response.status})")
            if response.status == 404:
                raise MediaNotFoundError(f"{path} not found on IDAGIO")
            if response.status >= 400:
                raise InvalidDataError(f"IDAGIO answered {response.status} for {path}")
            # a change of the favourites may answer without a body
            body = await response.read()
            return cast("dict[str, Any]", json_loads(body)) if body.strip() else {}


def _add_recording_tracks(
    recordings_of_track: dict[str, set[str]], recording_obj: Mapping[str, Any]
) -> list[str]:
    """Note a favourite recording against each of its tracks and return their ids."""
    track_ids = [
        track_id
        for track_ref in recording_obj.get("tracks") or []
        if (track_id := str((track_ref or {}).get("id") or ""))
    ]
    if recording_id := str(recording_obj.get("id") or ""):
        for track_id in track_ids:
            recordings_of_track.setdefault(track_id, set()).add(recording_id)
    return track_ids
