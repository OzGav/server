"""Read the audio files of IDAGIO, decrypting them in memory while they play."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from aiohttp import ClientTimeout
from Crypto.Cipher import AES
from music_assistant_models.errors import AudioError, MediaNotFoundError

from music_assistant.helpers.app_vars import app_var

from .constants import AUDIO_CHUNK_SIZE, DECRYPT_KEY_ERROR, ENCRYPTION_HEADER, USER_AGENT

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from aiohttp import ClientSession
    from Crypto.Cipher._mode_ctr import CtrMode


async def stream_audio(http_session: ClientSession, url: str) -> AsyncGenerator[bytes]:
    """
    Yield the audio of an IDAGIO file from its start, decrypted when IDAGIO encrypted it.

    :param http_session: The HTTP session to fetch the file with.
    :param url: The address IDAGIO gave for the file.
    """
    timeout = ClientTimeout(total=None, connect=30, sock_read=600)
    async with http_session.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout) as resp:
        if resp.status != 200:
            raise MediaNotFoundError(f"IDAGIO audio file not available: HTTP {resp.status}")
        cipher = (
            audio_cipher(header, app_var("idagio_decrypt_key"))
            if (header := resp.headers.get(ENCRYPTION_HEADER))
            else None
        )
        async for chunk in resp.content.iter_chunked(AUDIO_CHUNK_SIZE):
            # the counter of the cipher carries on from one chunk to the next
            yield cipher.decrypt(chunk) if cipher else chunk


def audio_cipher(header: str, secret: str) -> CtrMode:
    """
    Return the cipher that decrypts an encrypted IDAGIO audio file from its first byte.

    :param header: The encryption header of the file, its base key and counter start.
    :param secret: The decryption secret of the IDAGIO app.
    """
    base_key, _, counter_start = header.strip().partition(" ")
    if not secret:
        raise AudioError(DECRYPT_KEY_ERROR)
    if not base_key or not counter_start:
        raise AudioError("Unexpected IDAGIO encryption header")
    try:
        return AES.new(
            audio_key(base_key, secret),
            AES.MODE_CTR,
            initial_value=counter_start.encode(),
            nonce=b"",
        )
    except ValueError as err:
        raise AudioError(f"Unexpected IDAGIO encryption header: {err}") from err


def audio_key(base_key: str, secret: str) -> bytes:
    """
    Return the AES key of an encrypted IDAGIO audio file.

    :param base_key: The base key the file's encryption header gives.
    :param secret: The decryption secret of the IDAGIO app.
    """
    # the app shifts every character of its secret up by three
    extended = "".join(chr((ord(char) + 3) % 65536) for char in secret)
    return hashlib.sha256((base_key + extended).encode()).hexdigest()[:16].encode()
