"""Setup flow for the IDAGIO provider."""

from __future__ import annotations

from typing import TYPE_CHECKING

from music_assistant_models.config_entries import ConfigEntry
from music_assistant_models.enums import ConfigEntryType

from music_assistant.constants import CONF_PASSWORD
from music_assistant.models.setup_flow import SetupFlowError

from .constants import CONF_ACCESS_TOKEN, CONF_EMAIL, CONF_TOKEN_EXPIRY

if TYPE_CHECKING:
    from music_assistant.models.setup_flow import SetupSession


async def run_setup(session: SetupSession) -> None:
    """Run the setup flow: collect the email and password and create the provider."""
    errors: dict[str, str | SetupFlowError] | None = None
    setup_data = dict(session.context.setup_data)
    while True:
        submitted = await session.form(
            [
                ConfigEntry(
                    key=CONF_EMAIL,
                    type=ConfigEntryType.STRING,
                    required=True,
                    value=setup_data.get(CONF_EMAIL),
                ),
                ConfigEntry(
                    key=CONF_PASSWORD,
                    type=ConfigEntryType.SECURE_STRING,
                    # the stored password is never sent to the client, an empty field on a
                    # reconfigure means "keep the current one"
                    required=not setup_data.get(CONF_PASSWORD),
                ),
            ],
            step_id="user",
            errors=errors,
            last_step=True,
        )
        setup_data[CONF_EMAIL] = str(submitted.get(CONF_EMAIL) or "").strip()
        if password := str(submitted.get(CONF_PASSWORD) or ""):
            setup_data[CONF_PASSWORD] = password
        # a changed login must not keep the token of the one before
        setup_data[CONF_ACCESS_TOKEN] = None
        setup_data[CONF_TOKEN_EXPIRY] = None
        try:
            await session.finish(setup_data)
            return
        except SetupFlowError as err:
            errors = {"base": err}
