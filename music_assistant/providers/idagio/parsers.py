"""Parse IDAGIO albums, tracks and artists to Music Assistant items."""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any

from music_assistant_models.enums import ContentType, ExternalID, ImageType
from music_assistant_models.media_items import (
    Album,
    Artist,
    AudioFormat,
    MediaItemImage,
    ProviderMapping,
    Track,
    UniqueList,
)

from music_assistant.constants import CLASSICAL_GENRE_NAME
from music_assistant.helpers.datetime import release_year
from music_assistant.helpers.util import infer_album_type, parse_title_and_version
from music_assistant.helpers.work_titles import set_track_work

from .classical import (
    clean_text,
    ensemble_roles,
    performers,
    person_name,
    track_credits,
    track_work,
)
from .constants import CONF_QUALITY, QUALITY_HIGH, QUALITY_NORMAL, WEB_URL

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .provider import IdagioProvider


def parse_artist(provider: IdagioProvider, artist_obj: Mapping[str, Any]) -> Artist:
    """
    Parse an IDAGIO person or ensemble to an Artist.

    :param provider: The IDAGIO provider instance.
    :param artist_obj: The person or ensemble, as albums, recordings and searches name it.
    """
    artist_id = str(artist_obj["id"])
    artist = Artist(
        item_id=artist_id,
        provider=provider.instance_id,
        name=person_name(artist_obj),
        provider_mappings={
            ProviderMapping(
                item_id=artist_id,
                provider_domain=provider.domain,
                provider_instance=provider.instance_id,
                url=f"{WEB_URL}/profiles/{artist_id}",
            )
        },
    )
    if image_url := artist_obj.get("imageUrl"):
        artist.metadata.images = UniqueList([_image(provider, image_url)])
    return artist


def parse_album(provider: IdagioProvider, album_obj: Mapping[str, Any]) -> Album:
    """
    Parse an IDAGIO album to an Album.

    :param provider: The IDAGIO provider instance.
    :param album_obj: The album, in full or as a search or listing names it.
    """
    album_id = str(album_obj["id"])
    name, version = parse_title_and_version(clean_text(album_obj.get("title") or ""))
    album = Album(
        item_id=album_id,
        provider=provider.instance_id,
        name=name,
        version=version,
        album_type=infer_album_type(name, version),
        provider_mappings={
            ProviderMapping(
                item_id=album_id,
                provider_domain=provider.domain,
                provider_instance=provider.instance_id,
                audio_format=_audio_format(provider),
                url=f"{WEB_URL}/albums/{album_id}",
            )
        },
    )
    album.artists = UniqueList(
        parse_artist(provider, x) for x in _album_artist_objs(album_obj.get("participants") or [])
    )
    if upc := album_obj.get("upc"):
        album.external_ids.add((ExternalID.BARCODE, str(upc)))
    album.year = release_year(album_obj.get("publishDate")) or album_obj.get("copyrightYear")
    # IDAGIO only has classical music
    album.metadata.genres = {CLASSICAL_GENRE_NAME}
    if image_url := album_obj.get("imageUrl"):
        album.metadata.images = UniqueList([_image(provider, image_url)])
    if copyright_text := album_obj.get("copyright"):
        album.metadata.copyright = copyright_text
    if description := album_obj.get("longDescription") or album_obj.get("description"):
        album.metadata.description = description
    return album


def parse_album_tracks(provider: IdagioProvider, album_obj: Mapping[str, Any]) -> list[Track]:
    """
    Parse the tracks of a full IDAGIO album, in the album's order.

    :param provider: The IDAGIO provider instance.
    :param album_obj: The full album with its tracks.
    """
    album = parse_album(provider, album_obj)
    roles = ensemble_roles(album_obj.get("participants") or [])
    return [
        parse_track(provider, track_obj, album, track_number, roles)
        for track_number, track_obj in enumerate(album_obj.get("tracks") or [], 1)
    ]


def parse_track(
    provider: IdagioProvider,
    track_obj: Mapping[str, Any],
    album: Album | None = None,
    track_number: int = 0,
    roles_of_ensembles: Mapping[str, str] | None = None,
) -> Track:
    """
    Parse an IDAGIO track to a Track with its work, movement and credits.

    :param provider: The IDAGIO provider instance.
    :param track_obj: The track with its piece and recording.
    :param album: The album the track is on, when known.
    :param track_number: The position of the track on its album.
    :param roles_of_ensembles: The credit role of each ensemble of the album, see ensemble_roles.
    """
    track_id = str(track_obj["id"])
    piece = track_obj.get("piece") or {}
    work = ((piece.get("workpart") or {}).get("work")) or {}
    # a track lists its recording in full, or only by id
    recording = rec if isinstance(rec := track_obj.get("recording"), dict) else {}
    title, version = parse_title_and_version(clean_text(piece.get("title") or ""))
    classical_work = track_work(piece, title)
    if classical_work and classical_work.movement_name:
        name = f"{classical_work.name}: {classical_work.movement_name}"
    else:
        name = classical_work.name if classical_work else title
    track = Track(
        item_id=track_id,
        provider=provider.instance_id,
        name=name,
        version=version,
        duration=track_obj.get("duration") or 0,
        album=album,
        disc_number=1 if album else 0,
        track_number=track_number,
        provider_mappings={
            ProviderMapping(
                item_id=track_id,
                provider_domain=provider.domain,
                provider_instance=provider.instance_id,
                audio_format=_audio_format(provider),
            )
        },
    )
    artist = partial(parse_artist, provider)
    track.artists = UniqueList(artist(x) for x in performers(recording))
    track.credits = track_credits(recording, work, roles_of_ensembles or {}, track.artists, artist)
    if not track.artists:
        track.artists = UniqueList(track.composers)
    for isrc in track_obj.get("isrcs") or []:
        track.external_ids.add((ExternalID.ISRC, isrc))
    track.metadata.genres = {CLASSICAL_GENRE_NAME}
    if classical_work:
        set_track_work(track, classical_work)
    return track


def _album_artist_objs(participants: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Return the album artists among an album's participants."""
    # the conductors and ensembles, the soloists when it has neither, and the composers when
    # nobody performs, of each preferring those on most of the album's tracks
    named = [x for x in participants if x.get("id") and x.get("name")]
    for types in (("conductor", "ensemble"), ("soloist",), ("composer",)):
        group = sorted(
            (x for x in named if x.get("type") in types), key=lambda x: types.index(x["type"])
        )
        if group:
            return [x for x in group if (x.get("participation") or 0) >= 0.5] or group
    return []


def _audio_format(provider: IdagioProvider) -> AudioFormat:
    """Return the audio format of the stream quality the user chose."""
    quality = str(provider.config.get_value(CONF_QUALITY))
    if bit_rate := {QUALITY_HIGH: 320, QUALITY_NORMAL: 160}.get(quality):
        return AudioFormat(content_type=ContentType.AAC, bit_rate=bit_rate)
    return AudioFormat(content_type=ContentType.FLAC)


def _image(provider: IdagioProvider, url: str) -> MediaItemImage:
    """Return the image IDAGIO gives at a web address."""
    return MediaItemImage(
        type=ImageType.THUMB,
        path=url,
        provider=provider.instance_id,
        remotely_accessible=True,
    )
