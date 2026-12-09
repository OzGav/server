"""Shared fixtures for the IDAGIO provider tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from music_assistant.constants import CONF_PASSWORD
from music_assistant.providers.idagio import SUPPORTED_FEATURES, IdagioProvider
from music_assistant.providers.idagio.constants import CONF_EMAIL

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> Any:
    """Return a saved IDAGIO answer, trimmed from a real one."""
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture(autouse=True)
def app_values(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the provider stand-in app values, as a build with them has."""
    monkeypatch.setattr(
        "music_assistant.providers.idagio.provider.app_var", lambda name: f"test-{name}"
    )


@pytest.fixture
def setup_data() -> dict[str, Any]:
    """Return the setup data of the provider, as the setup flow stores it."""
    return {CONF_EMAIL: "listener@example.com", CONF_PASSWORD: "not-a-real-password"}


@pytest.fixture
def provider(setup_data: dict[str, Any]) -> IdagioProvider:
    """Return an IDAGIO provider with mocked dependencies and no network."""
    mass = Mock()
    manifest = Mock()
    manifest.domain = "idagio"
    config = Mock()
    config.instance_id = "idagio--test123"
    config.name = "IDAGIO Test"
    config.enabled = True
    config.get_value.side_effect = lambda key, default=None: {
        "log_level": "GLOBAL",
        "quality": "90",
    }.get(key, default)
    provider = IdagioProvider(mass, manifest, config, SUPPORTED_FEATURES)
    provider.get_setup_value = lambda key, default=None: setup_data.get(key, default)  # type: ignore[method-assign]
    provider._update_setup_data = setup_data.__setitem__  # type: ignore[method-assign,assignment]
    return provider
