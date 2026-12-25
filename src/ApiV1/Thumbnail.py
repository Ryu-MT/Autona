"""サムネイル (ADR-005 S4o): the match thumbnail."""

from flask import Response, request
from loguru import logger

from ..core import ImageImport
from ..core import ThumbnailService as thumbnails
from .. import AutonaWebOperations as WebOps
from .Base import (
    ApiError, CONFLICT, INTERNAL, INVALID_ARGUMENT, NOT_FOUND, _is_index,
    _json_body, _require_confirm, api_handler, api_v1, current_revision,
    ok, write_op)
from .Images import _ORG_IMAGE_MAX_BODY, _org_image_bytes


@api_v1.route("/thumbnail")
@api_handler
def get_thumbnail():
    # The match thumbnail's page (ADR-005 S4o): {"settings", "game": {codename,
    # name} | null, "templates": [{id, name}], "videoTitle", "canRender"}.
    # thumbnail_config with its defaults filled in; nothing is written.
    # Settings, not state: no revision.
    return ok(data=WebOps.describe_thumbnail())


@api_v1.route("/thumbnail/preview")
@api_handler
def get_thumbnail_preview():
    # The newest render as a PNG (POST /thumbnail:preview | :generate). A file
    # of ./tmp, which the web server's static directories do not include. A
    # client asks ?v=<thumbnail.render.revision>, which is not looked at: it
    # only makes the URL new. Bytes, not an envelope; 404 NOT_FOUND until the
    # first render.
    image = WebOps.get_thumbnail_preview()
    if image is None:
        raise ApiError(NOT_FOUND, "no thumbnail preview has been drawn", 404)
    return Response(image, mimetype="image/png",
                    headers={"Cache-Control": "no-store"})


@api_v1.route("/thumbnail/payload")
@api_handler
def get_thumbnail_payload():
    # What the page's live preview of a contract 2 template draws (ADR-008 D7
    # R2): {"templateId", "folder", "entry", "contract", "size": [w, h],
    # "payload": {data, config, template}, "omitted": [config keys]}. The
    # preview image's payload, with the state's unpublished edits: guarded
    # like the pending board (PLAYERDB). An image the preview listener does
    # not serve is "" and its key in "omitted". Drawn by the browser: no
    # renderer needed. Nothing is written.
    try:
        payload = WebOps.get_thumbnail_payload()
    except (OSError, ValueError):
        logger.warning("v1 /thumbnail/payload: the template cannot be read")
        raise ApiError(NOT_FOUND, "the thumbnail template cannot be read",
                       404)
    return ok(data=payload, revision=current_revision())


# core/ThumbnailService. thumbnail_config is settings, not state: no revision
# on what only changes those.
# Some switches and numbers per game: far more than any page sends. A longer
# body is refused unparsed.
_THUMBNAIL_SETTINGS_MAX_BODY = 64 * 1024


@api_v1.route("/thumbnail", methods=["PATCH"])
@write_op("thumbnail.update", max_body=_THUMBNAIL_SETTINGS_MAX_BODY)
def thumbnail_update():
    # Some of template_id, background_source, display_phase, use_team_names,
    # use_sponsors and game: {<codename>: {flip_p1, flip_p2, smooth_scale,
    # zoom, align: {horizontal, vertical}}}; all of them as saved come back.
    # A codename is one of the game list's or the state's game. Not a path: a
    # background comes in through POST /thumbnail/background.
    body = _json_body()
    if not body:
        raise ApiError(
            INVALID_ARGUMENT, "at least one thumbnail setting is required",
            400)
    settings = WebOps.update_thumbnail_settings(body)
    if settings is None:
        raise ApiError(
            INVALID_ARGUMENT,
            "the settings are template_id ("
            f"{' | '.join(thumbnails.TemplateEntries())}), background_source ("
            f"{' | '.join(thumbnails.BACKGROUND_SOURCES)}), display_phase, "
            "use_team_names and use_sponsors (true / false) and game: "
            "{<codename, of a game in the list>: {flip_p1, flip_p2, "
            "smooth_scale (true / false), "
            f"zoom ({thumbnails.ZOOM_RANGE[0]}-{thumbnails.ZOOM_RANGE[1]}), "
            "align: {horizontal, vertical} "
            f"({thumbnails.ALIGN_RANGE[0]}-{thumbnails.ALIGN_RANGE[1]})}}}}",
            400,
        )
    return ok(data=settings)


@api_v1.route("/thumbnail:reset", methods=["POST"])
@write_op("thumbnail.reset")
def thumbnail_reset():
    # Back to the defaults, for every game, the uploaded background included:
    # the settings now come back. Destructive, so {"confirm": true}.
    _require_confirm(_json_body())
    WebOps.reset_thumbnail_settings()
    return ok(data=WebOps.get_thumbnail_settings())


@api_v1.route("/thumbnail/background", methods=["POST"])
@write_op("thumbnail.background", log_keys_only=True,
          max_body=_ORG_IMAGE_MAX_BODY)
def thumbnail_background():
    # {"image": <a data URL>}: saved under user_data/ and selected as the
    # background (background_source "custom"); the settings now come back.
    result = WebOps.import_thumbnail_background(
        _org_image_bytes(_json_body()))
    if result == thumbnails.INVALID_IMAGE:
        raise ApiError(
            INVALID_ARGUMENT,
            "the image could not be read (a PNG, JPEG or BMP of up to "
            f"{ImageImport.MAX_PIXELS} pixels)",
            400,
        )
    if result == thumbnails.SAVE_FAILED:
        raise ApiError(
            INTERNAL,
            "the image could not be saved (is another app holding the "
            "file?)",
            500,
        )
    return ok(data=WebOps.get_thumbnail_settings())


@api_v1.route("/thumbnail:preview", methods=["POST"])
@write_op("thumbnail.preview")
def thumbnail_preview():
    # Draw the preview image, with the saved settings, in the background
    # (ThumbnailService.Preview; ADR-005 S4o). thumbnail.render says "running"
    # and then "done" (GET /thumbnail/preview has it) or "error", with
    # `renderRevision`, the revision of the run that does this: requests
    # during a run are drawn together by the next one. The desktop's: 503
    # UNAVAILABLE headless.
    return ok(data={"accepted": True, "operation": "thumbnail.preview",
                    "renderRevision": WebOps.preview_thumbnail()},
              revision=current_revision(), status=202)


@api_v1.route("/thumbnail:generate", methods=["POST"])
@write_op("thumbnail.generate")
def thumbnail_generate():
    # Draw and save a thumbnail (out/thumbnails, a PNG and a JPG) in the
    # background: as above, and thumbnail.render's path is the PNG once it is
    # "done". 409 CONFLICT while one is on its way. {"board": 1 or 2} draws
    # that board's match (ADR-005 S4z; 1 without it, as before). The rest of
    # the body is not read, as it never was. A generate updates the preview
    # image too -- of its board, which is what a kept preview it stands in
    # for shows (ThumbnailService.Generate). Read leniently: a body that is
    # no JSON object was ignored before, and still is (_json_body would
    # refuse it).
    data = request.get_json(force=True, silent=True)
    board = data.get("board", 1) if isinstance(data, dict) else 1
    if not _is_index(board) or board not in (1, 2):
        raise ApiError(INVALID_ARGUMENT, "board must be 1 or 2", 400)
    revision = WebOps.generate_thumbnail(board)
    if revision == thumbnails.BUSY:
        raise ApiError(CONFLICT, "a thumbnail is being made already", 409)
    return ok(data={"accepted": True, "operation": "thumbnail.generate",
                    "renderRevision": revision},
              revision=current_revision(), status=202)
