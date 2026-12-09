"""Tests for the IDAGIO login, its paid plan check and the stream details."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, call

import pytest
from music_assistant_models.enums import ContentType, StreamType
from music_assistant_models.errors import (
    InvalidDataError,
    LoginFailed,
    MediaNotFoundError,
    SetupFailedError,
)

from music_assistant.helpers.datetime import utc_timestamp
from music_assistant.providers.idagio.constants import (
    CONF_ACCESS_TOKEN,
    CONF_DEVICE_ID,
    CONF_TOKEN_EXPIRY,
)
from music_assistant.providers.idagio.provider import OAUTH_PATH, IdagioAuthError

if TYPE_CHECKING:
    from music_assistant.providers.idagio import IdagioProvider

PREMIUM_USER = {"result": {"premium": True, "plan": "Premium"}}
FREE_USER = {"result": {"premium": False, "plan": "Free"}}
LOGIN = {"access_token": "fresh-token", "expires_in": 31535999}


@pytest.fixture
def send(provider: IdagioProvider) -> AsyncMock:
    """Stand in for the single API request of the provider."""
    provider._send = AsyncMock()  # type: ignore[method-assign]
    return provider._send


async def test_free_account_is_refused(
    provider: IdagioProvider, send: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An account without a paid plan is refused with a plain message."""
    monkeypatch.setattr("music_assistant.providers.idagio.provider.REQUIRE_PAID_PLAN", True)
    send.side_effect = [LOGIN, FREE_USER]

    with pytest.raises(LoginFailed) as err:
        await provider.handle_async_init()

    assert err.value.translation_key == "paid_plan_required"


async def test_free_account_is_allowed_with_the_switch_off(
    provider: IdagioProvider, send: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the paid plan check switched off, a free account loads."""
    monkeypatch.setattr("music_assistant.providers.idagio.provider.REQUIRE_PAID_PLAN", False)
    send.side_effect = [LOGIN, FREE_USER]

    await provider.handle_async_init()


async def test_lapsed_plan_refuses_every_play(
    provider: IdagioProvider, send: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each play is refused while the account has no paid plan, not only the first."""
    monkeypatch.setattr("music_assistant.providers.idagio.provider.REQUIRE_PAID_PLAN", True)
    send.side_effect = [LOGIN, FREE_USER, FREE_USER]

    for _ in range(2):
        with pytest.raises(LoginFailed):
            await provider.get_stream_details("19902029")


async def test_build_without_app_values_says_so(
    provider: IdagioProvider, send: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A build without the IDAGIO app values fails setup with its own message, asking nothing."""
    monkeypatch.setattr("music_assistant.providers.idagio.provider.app_var", lambda _name: "")

    with pytest.raises(SetupFailedError) as err:
        await provider.handle_async_init()

    assert err.value.translation_key == "app_values_missing"
    send.assert_not_awaited()


async def test_login_is_kept_with_a_stable_device(
    provider: IdagioProvider, send: AsyncMock, setup_data: dict[str, Any]
) -> None:
    """The first load logs in once and stores the token and a device id for later loads."""
    send.side_effect = [LOGIN, PREMIUM_USER]

    await provider.handle_async_init()

    login, user = send.await_args_list
    assert login.args == ("POST", OAUTH_PATH)
    assert login.kwargs["form"]["grant_type"] == "password"
    assert login.kwargs["form"]["username"] == "listener@example.com"
    assert user == call("GET", "v2.1/user", token="fresh-token", params=None, json=None)
    assert setup_data[CONF_ACCESS_TOKEN] == "fresh-token"
    assert setup_data[CONF_TOKEN_EXPIRY] > utc_timestamp() + 31000000
    assert len(setup_data[CONF_DEVICE_ID]) == 16


async def test_stored_login_is_reused(
    provider: IdagioProvider, send: AsyncMock, setup_data: dict[str, Any]
) -> None:
    """A load with a stored token that has not expired does not log in again."""
    setup_data.update(
        {
            CONF_ACCESS_TOKEN: "stored-token",
            CONF_TOKEN_EXPIRY: int(utc_timestamp()) + 86400 * 30,
            CONF_DEVICE_ID: "0123456789abcdef",
        }
    )
    send.side_effect = [PREMIUM_USER]

    await provider.handle_async_init()

    send.assert_awaited_once_with("GET", "v2.1/user", token="stored-token", params=None, json=None)
    assert provider._device_id == "0123456789abcdef"


async def test_rejected_token_logs_in_again(
    provider: IdagioProvider, send: AsyncMock, setup_data: dict[str, Any]
) -> None:
    """A token IDAGIO no longer accepts is replaced by a new login, and the request repeated."""
    setup_data.update(
        {CONF_ACCESS_TOKEN: "revoked-token", CONF_TOKEN_EXPIRY: int(utc_timestamp()) + 86400}
    )
    send.side_effect = [IdagioAuthError("refused"), LOGIN, PREMIUM_USER]

    await provider.handle_async_init()

    assert [x.args for x in send.await_args_list] == [
        ("GET", "v2.1/user"),
        ("POST", OAUTH_PATH),
        ("GET", "v2.1/user"),
    ]
    assert setup_data[CONF_ACCESS_TOKEN] == "fresh-token"


async def test_wrong_password_is_reported(provider: IdagioProvider, send: AsyncMock) -> None:
    """A login IDAGIO refuses is reported as such."""
    send.side_effect = [IdagioAuthError("refused")]

    with pytest.raises(LoginFailed) as err:
        await provider.handle_async_init()

    assert err.value.translation_key == "login_rejected"


async def test_stream_details_keep_the_address_on_the_server(
    provider: IdagioProvider, send: AsyncMock
) -> None:
    """One request gives the audio address, which ffmpeg reads from the start."""
    send.side_effect = [LOGIN, PREMIUM_USER]
    await provider.handle_async_init()
    send.reset_mock(side_effect=True)
    send.return_value = {"results": [{"id": 19902029, "url": "https://audio.example/1"}]}

    details = await provider.get_stream_details("19902029")

    send.assert_awaited_once()
    assert send.await_args is not None
    assert send.await_args.args == ("POST", "v2.0/streams/bulk")
    assert send.await_args.kwargs["json"] == {"ids": [19902029]}
    assert send.await_args.kwargs["params"]["quality"] == "90"
    assert details.stream_type == StreamType.CUSTOM
    assert details.data == {"url": "https://audio.example/1"}
    assert details.path is None
    assert details.audio_format.content_type == ContentType.UNKNOWN
    assert (details.can_seek, details.allow_seek) == (False, True)
    assert provider.max_concurrent_streams == 1


@pytest.mark.parametrize(
    ("status", "path", "error"),
    [
        (400, OAUTH_PATH, IdagioAuthError),
        (401, "v2.1/user", IdagioAuthError),
        (403, "v2.0/me/favorites/albums", InvalidDataError),
        (404, "v2.0/metadata/albums/x", MediaNotFoundError),
    ],
)
async def test_refused_request_raises_its_error(
    provider: IdagioProvider, status: int, path: str, error: type[Exception]
) -> None:
    """Each error answer of IDAGIO raises the error that tells what is wrong."""
    _answer(provider, status, b"")

    with pytest.raises(error):
        await provider._send("GET", path)


async def test_empty_answer_is_accepted(provider: IdagioProvider) -> None:
    """A change IDAGIO answers without a body is no error."""
    _answer(provider, 200, b"")

    assert await provider._send("POST", "v2.0/me/favorites/albums") == {}


async def test_track_without_audio_is_not_found(provider: IdagioProvider, send: AsyncMock) -> None:
    """A track IDAGIO gives no address for is not found."""
    send.side_effect = [LOGIN, PREMIUM_USER, {"results": []}]
    await provider.handle_async_init()

    with pytest.raises(MediaNotFoundError):
        await provider.get_stream_details("19902029")


def _answer(provider: IdagioProvider, status: int, body: bytes) -> None:
    """Make every request of the provider get the given answer."""
    response = MagicMock(status=status, headers={}, read=AsyncMock(return_value=body))
    request = MagicMock()
    request.return_value.__aenter__.return_value = response
    provider.mass.http_session.request = request  # type: ignore[method-assign]
