"""Constants for the IDAGIO provider."""

from __future__ import annotations

from typing import Final

API_URL: Final[str] = "https://api.idagio.com/"
WEB_URL: Final[str] = "https://app.idagio.com"

# IDAGIO only answers its own apps, so the provider presents itself as the Android app
APP_VERSION: Final[str] = "3.3.0"
USER_AGENT: Final[str] = f"Android {APP_VERSION} (Build 3030000) [release]"
CLIENT_TYPE: Final[str] = "android-3"

# IDAGIO plays on demand only on a paid plan, so an account without one is refused at login
REQUIRE_PAID_PLAN: Final[bool] = False  # TEMP: free account test, True before any PR

CONF_EMAIL: Final[str] = "email"
CONF_QUALITY: Final[str] = "quality"
# kept in the setup data, so a restart neither logs in again nor looks like a new device
CONF_ACCESS_TOKEN: Final[str] = "access_token"  # noqa: S105 - config key
CONF_TOKEN_EXPIRY: Final[str] = "token_expiry"  # noqa: S105 - config key
CONF_DEVICE_ID: Final[str] = "device_id"

# the stream qualities IDAGIO knows, FLAC, AAC 320 kbps and AAC 160 kbps
QUALITY_LOSSLESS: Final[str] = "90"
QUALITY_HIGH: Final[str] = "70"
QUALITY_NORMAL: Final[str] = "50"

# log in again this long before the token expires
TOKEN_EXPIRY_MARGIN: Final[int] = 3600
# check the plan of the account again after this long
PLAN_CHECK_INTERVAL: Final[int] = 86400

# a page of a favourites list, IDAGIO's web player asks for 20
FAVORITES_PAGE_SIZE: Final[int] = 50
# the albums of a recording tried for the one a track is on, each a request
RECORDING_ALBUMS_LIMIT: Final[int] = 5

CACHE_ITEM_SECONDS: Final[int] = 3600 * 24 * 30
CACHE_LISTING_SECONDS: Final[int] = 3600 * 24 * 7

DECRYPT_KEY_ERROR: Final[str] = (
    "The IDAGIO decryption key is missing, the audio of this track cannot be played."
)
# the response header of an encrypted audio file, holding its base key and counter start
ENCRYPTION_HEADER: Final[str] = "X-X"
AUDIO_CHUNK_SIZE: Final[int] = 64 * 1024
