"""配信設定 (ADR-005 S4e): the stream, its channels, its org, and its thumbnail."""

from ..core import StreamService as streams
from .. import AutonaWebOperations as WebOps
from .Base import (
    ApiError, CONFLICT, INTERNAL, INVALID_ARGUMENT, NOT_FOUND, _json_body,
    api_handler, api_v1, current_revision, ok, write_op)
from .Images import _ORG_IMAGE_MAX_BODY, _org_image_bytes


@api_v1.route("/stream/channels")
@api_handler
def get_stream_channels():
    # The saved stream channels, each {"name", "url"} (settings.json's
    # stream_channels; ADR-005 S4e). Settings, not state: no revision.
    return ok(data={"channels": WebOps.get_stream_channels()})


@api_v1.route("/stream/thumbnail/options")
@api_handler
def get_stream_thumbnail_options():
    # The stream thumbnail generator's saved options (settings.json's
    # stream_thumbnail_options): {"source", "style", "overlayOrgIcon"}.
    return ok(data=WebOps.get_stream_thumbnail_options())


_STREAM_FIELDS = ("url", "title")


@api_v1.route("/stream", methods=["PUT"])
@write_op("stream.update", log_redact=("title",))
def stream_update():
    # {"url": str, "title": str}, either or both: the stream destination
    # and the broadcast title (state, stream.*). Whether a title being typed
    # beats an auto-generated one is the client's to decide (StreamService.
    # TypedTitleWins); what is sent is written.
    body = _json_body()
    unknown = sorted(k for k in body if k not in _STREAM_FIELDS)
    if unknown:
        raise ApiError(
            INVALID_ARGUMENT, f"unknown stream field: {', '.join(unknown)}",
            400)
    if not body:
        raise ApiError(INVALID_ARGUMENT, "url or title is required", 400)
    for key, value in body.items():
        if not isinstance(value, str):
            raise ApiError(INVALID_ARGUMENT, f"{key} must be a string", 400)
    WebOps.update_stream(body)
    return ok(revision=current_revision())


def _stream_channel_fields():
    # {"name": str, "url": str}, both non-empty (StreamService refuses an
    # empty one; refused here first, so the answer says which).
    body = _json_body()
    unknown = sorted(k for k in body if k not in ("name", "url"))
    if unknown:
        raise ApiError(
            INVALID_ARGUMENT, f"unknown channel field: {', '.join(unknown)}",
            400)
    fields = []
    for key in ("name", "url"):
        value = body.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ApiError(
                INVALID_ARGUMENT, f"{key} must be a non-empty string", 400)
        fields.append(value)
    return fields


@api_v1.route("/stream/channels", methods=["POST"])
@write_op("stream.channel.add")
def stream_channel_add():
    # Saved at the end; answered with its index and the whole list.
    # Settings, not state: no revision.
    name, url = _stream_channel_fields()
    index = WebOps.add_stream_channel(name, url)
    if index is None:
        raise ApiError(
            INVALID_ARGUMENT, "name and url must be non-empty strings", 400)
    return ok(data={"index": index,
                    "channels": WebOps.get_stream_channels()})


@api_v1.route("/stream/channels/<int:index>", methods=["PUT"])
@write_op("stream.channel.update")
def stream_channel_update(index):
    # A destination that was this channel's URL follows it (stream.url),
    # hence the revision.
    name, url = _stream_channel_fields()
    if not WebOps.update_stream_channel(index, name, url):
        raise ApiError(NOT_FOUND, f"no stream channel {index}", 404)
    return ok(data={"channels": WebOps.get_stream_channels()},
              revision=current_revision())


@api_v1.route("/stream/channels/<int:index>", methods=["DELETE"])
@write_op("stream.channel.delete")
def stream_channel_delete(index):
    # A destination that was its URL is cleared (stream.url).
    if not WebOps.delete_stream_channel(index):
        raise ApiError(NOT_FOUND, f"no stream channel {index}", 404)
    return ok(data={"channels": WebOps.get_stream_channels()},
              revision=current_revision())


@api_v1.route("/stream/org/<kind>", methods=["PUT"])
@write_op("stream.org.import", log_keys_only=True,
          max_body=_ORG_IMAGE_MAX_BODY)
def stream_org_import(kind):
    # The stream org's icon or thumbnail background: saved under layout/
    # and its version published (stream.orgIconVersion / orgThumbVersion),
    # which the page's preview follows.
    if kind not in streams.ORG_ASSETS:
        raise ApiError(
            INVALID_ARGUMENT,
            f"unknown org asset: {kind} (expected one of: "
            f"{', '.join(streams.ORG_ASSETS)})",
            400,
        )
    data = _org_image_bytes(_json_body())
    result = WebOps.import_stream_org_asset(kind, data)
    if result == streams.INVALID_IMAGE:
        raise ApiError(
            INVALID_ARGUMENT,
            "the image could not be read (a PNG, JPEG or BMP of up to "
            f"{streams.ORG_ASSET_MAX_PIXELS} pixels)",
            400,
        )
    if result == streams.SAVE_FAILED:
        raise ApiError(
            INTERNAL,
            "the image could not be saved (is another app holding the "
            "file?)",
            500,
        )
    return ok(revision=current_revision())


@api_v1.route("/stream/org", methods=["DELETE"])
@write_op("stream.org.reset")
def stream_org_reset():
    # Both org assets unregistered (files removed, versions 0). A thumbnail
    # background that was the org's falls back to the tournament banner:
    # the options as saved now come back.
    WebOps.reset_stream_org_assets()
    return ok(data={"thumbnailOptions":
                    WebOps.get_stream_thumbnail_options()},
              revision=current_revision())


@api_v1.route("/stream/thumbnail/options", methods=["PUT"])
@write_op("stream.thumbnail.options")
def stream_thumbnail_options_update():
    # Some of {"source": banner | org, "style": center | netflix,
    # "overlayOrgIcon": bool}; all of them as saved come back. Settings, not
    # state: no revision.
    body = _json_body()
    if not body:
        raise ApiError(
            INVALID_ARGUMENT, "at least one thumbnail option is required",
            400)
    options = WebOps.set_stream_thumbnail_options(body)
    if options is None:
        raise ApiError(
            INVALID_ARGUMENT,
            "the options are source ("
            f"{' | '.join(streams.THUMBNAIL_SOURCES)}), style ("
            f"{' | '.join(streams.THUMBNAIL_STYLES)}) and overlayOrgIcon "
            "(true / false)",
            400,
        )
    return ok(data=options)


@api_v1.route("/stream/thumbnail", methods=["POST"])
@write_op("stream.thumbnail")
def stream_thumbnail_generate():
    # A stream thumbnail with the saved options, made by a background job
    # (StreamService.GenerateThumbnail; ADR-005 S4e): stream.thumbnail says
    # "running" before this answers, and "done" (its path, out/stream/...)
    # or "error" once the job is over. One at a time: the in-progress flag
    # is core's, shared with every other way in.
    if WebOps.generate_stream_thumbnail() == streams.BUSY:
        raise ApiError(
            CONFLICT, "a stream thumbnail is being made already", 409)
    return ok(data={"accepted": True, "operation": "stream.thumbnail"},
              revision=current_revision(), status=202)
