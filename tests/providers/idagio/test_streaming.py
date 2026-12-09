"""Tests for how the IDAGIO provider decrypts its audio files in memory."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any, Self

import pytest
from Crypto.Cipher import AES
from music_assistant_models.errors import AudioError, MediaNotFoundError

from music_assistant.providers.idagio.streaming import audio_cipher, audio_key, stream_audio

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

APP_VAR = "music_assistant.providers.idagio.streaming.app_var"
FAKE_SECRET = "not-the-real-secret"
BASE_KEY = "0123456789abcdef0123456789abcdef"
COUNTER_START = "fedcba9876543210"
AUDIO = bytes(range(256)) * 41 + b"fLaC"


def test_key_is_derived_from_base_key_and_shifted_secret() -> None:
    """The key is the start of the SHA-256 of the base key and the secret shifted up by three."""
    shifted = "".join(chr(ord(x) + 3) for x in FAKE_SECRET)
    expected = hashlib.sha256((BASE_KEY + shifted).encode()).hexdigest()[:16].encode()

    assert audio_key(BASE_KEY, FAKE_SECRET) == expected
    assert audio_key(BASE_KEY, FAKE_SECRET) == b"691119e15fcd1199"


def test_chunks_of_any_size_decrypt_to_the_audio() -> None:
    """Decrypting chunk by chunk with one cipher gives the audio, whatever the chunk sizes."""
    encrypted = _encrypt(AUDIO)
    cipher = audio_cipher(f"{BASE_KEY} {COUNTER_START}", FAKE_SECRET)

    sizes = (7, 100, 1, 4096)
    chunks, position = [], 0
    for size in (*sizes, len(encrypted)):
        chunks.append(cipher.decrypt(encrypted[position : position + size]))
        position += size

    assert b"".join(chunks) == AUDIO


@pytest.mark.parametrize(
    ("header", "secret", "message"),
    [
        (f"{BASE_KEY} {COUNTER_START}", "", "decryption key is missing"),
        (BASE_KEY, FAKE_SECRET, "Unexpected IDAGIO encryption header"),
        (f"{BASE_KEY} short", FAKE_SECRET, "Unexpected IDAGIO encryption header"),
    ],
)
def test_missing_secret_or_odd_header_is_an_audio_error(
    header: str, secret: str, message: str
) -> None:
    """A missing secret or a header without a usable counter start fails as an audio error."""
    with pytest.raises(AudioError, match=message):
        audio_cipher(header, secret)


async def test_encrypted_file_is_streamed_decrypted(monkeypatch: pytest.MonkeyPatch) -> None:
    """A file with the encryption header is yielded decrypted, chunk by chunk."""
    monkeypatch.setattr(APP_VAR, lambda _name: FAKE_SECRET)
    session = _FakeSession(
        200, {"X-X": f"{BASE_KEY} {COUNTER_START}"}, _chunks(_encrypt(AUDIO), 1000)
    )

    audio = b"".join([x async for x in stream_audio(session, "https://audio.example/1")])  # type: ignore[arg-type]

    assert audio == AUDIO


async def test_plain_file_is_streamed_as_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    """A file without the encryption header is passed on unchanged."""
    monkeypatch.setattr(APP_VAR, lambda _name: "")
    session = _FakeSession(200, {}, _chunks(AUDIO, 1000))

    audio = b"".join([x async for x in stream_audio(session, "https://audio.example/1")])  # type: ignore[arg-type]

    assert audio == AUDIO


async def test_unavailable_file_is_not_found() -> None:
    """A file IDAGIO does not serve is reported as not found."""
    session = _FakeSession(403, {}, [])

    with pytest.raises(MediaNotFoundError):
        await anext(stream_audio(session, "https://audio.example/1"))  # type: ignore[arg-type]


def _encrypt(audio: bytes) -> bytes:
    """Return audio encrypted the way IDAGIO encrypts its files, with the fake secret."""
    cipher = AES.new(
        audio_key(BASE_KEY, FAKE_SECRET),
        AES.MODE_CTR,
        initial_value=COUNTER_START.encode(),
        nonce=b"",
    )
    return bytes(cipher.encrypt(audio))


def _chunks(data: bytes, size: int) -> list[bytes]:
    """Return data cut in chunks of a size."""
    return [data[x : x + size] for x in range(0, len(data), size)]


class _FakeContent:
    """The body of a fake HTTP response."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    async def iter_chunked(self, _size: int) -> AsyncGenerator[bytes]:
        for chunk in self._chunks:
            yield chunk


class _FakeResponse:
    """A fake HTTP response, used as an async context manager."""

    def __init__(self, status: int, headers: dict[str, str], chunks: list[bytes]) -> None:
        self.status = status
        self.headers = headers
        self.content = _FakeContent(chunks)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None


class _FakeSession:
    """A fake HTTP session that answers every request with one response."""

    def __init__(self, status: int, headers: dict[str, str], chunks: list[bytes]) -> None:
        self._response = _FakeResponse(status, headers, chunks)

    def get(self, _url: str, **_kwargs: Any) -> _FakeResponse:
        return self._response
