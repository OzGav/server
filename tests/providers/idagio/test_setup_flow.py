"""Tests for the setup flow of the IDAGIO provider."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, Mock

from music_assistant.constants import CONF_PASSWORD
from music_assistant.models.setup_flow import SetupFlowError
from music_assistant.providers.idagio.constants import (
    CONF_ACCESS_TOKEN,
    CONF_DEVICE_ID,
    CONF_EMAIL,
    CONF_TOKEN_EXPIRY,
)
from music_assistant.providers.idagio.setup_flow import run_setup


async def test_reconfigure_keeps_the_password_and_drops_the_token() -> None:
    """An empty password keeps the stored one, and the login is done again on the same device."""
    session = _session(
        {
            CONF_EMAIL: "old@example.com",
            CONF_PASSWORD: "stored",
            CONF_ACCESS_TOKEN: "old-token",
            CONF_TOKEN_EXPIRY: 123,
            CONF_DEVICE_ID: "0123456789abcdef",
        }
    )
    session.form.return_value = {CONF_EMAIL: " new@example.com ", CONF_PASSWORD: ""}

    await run_setup(session)

    session.finish.assert_awaited_once_with(
        {
            CONF_EMAIL: "new@example.com",
            CONF_PASSWORD: "stored",
            CONF_ACCESS_TOKEN: None,
            CONF_TOKEN_EXPIRY: None,
            CONF_DEVICE_ID: "0123456789abcdef",
        }
    )


async def test_refused_login_shows_the_form_again_with_the_error() -> None:
    """A login IDAGIO refuses brings the form back with the error."""
    session = _session({})
    session.form.return_value = {CONF_EMAIL: "listener@example.com", CONF_PASSWORD: "wrong"}
    error = SetupFlowError("login_rejected")
    session.finish.side_effect = [error, None]

    await run_setup(session)

    assert [x.kwargs["errors"] for x in session.form.await_args_list] == [None, {"base": error}]


def _session(setup_data: dict[str, Any]) -> Mock:
    """Return a setup session with the given stored data."""
    session = Mock(form=AsyncMock(), finish=AsyncMock())
    session.context.setup_data = setup_data
    return session
