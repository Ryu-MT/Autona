"""The overlays' designs: the list, the selection (the statistics overlays' too),
the files, and the layout kit (ADR-008)."""

from flask import jsonify, request
from loguru import logger

from ..core import LayoutCatalog
from ..core import LayoutKit
from ..Helpers.AutonaLocaleHelper import AutonaLocaleHelper
from .. import AutonaWebOperations as WebOps
from .Base import (
    ApiError, CONFLICT, INTERNAL, INVALID_ARGUMENT, NOT_FOUND, _json_body,
    _no_store_answers, api_handler, api_v1, ok, write_op)


@api_v1.route("/layouts")
@api_handler
def get_layouts():
    # The layout catalog the Board / Commentary / Top 8 pages and the Designer
    # list from (src/core/LayoutCatalog.py). Not state, so no revision and
    # no web-operation hop: the catalog is already the single reader.
    # ?kind= takes one kind, a comma-separated list, or a repeated parameter.
    kinds = [kind.strip() for raw in request.args.getlist("kind")
             for kind in raw.split(",") if kind.strip()]
    unknown = sorted(set(kinds) - set(LayoutCatalog.KINDS))
    if unknown:
        raise ApiError(
            INVALID_ARGUMENT,
            f"unknown kind: {', '.join(unknown)} "
            f"(expected one of: {', '.join(LayoutCatalog.KINDS)})",
            400,
        )
    # A template package's displayName in the program's language (its
    # displayNames carry both, ADR-007 T1); the other kinds' as they are.
    # Beside "data", "unlisted" (ADR-008 D3; added, so a client that reads
    # "data" reads the same): the folders the catalog did not list, of the
    # kinds asked for and of none known, each {folder, kind, reason, detail}.
    layouts, unlisted = LayoutCatalog.Scan(
        kinds, locale=AutonaLocaleHelper.programLocale)
    return jsonify({"ok": True, "data": layouts, "unlisted": unlisted})


def _selection_kind(kind):
    if kind not in LayoutCatalog.SELECTION_SETTINGS:
        raise ApiError(
            INVALID_ARGUMENT,
            f"no layout selection for kind: {kind} (expected one of: "
            f"{', '.join(LayoutCatalog.SELECTION_SETTINGS)})",
            400,
        )
    return kind


@api_v1.route("/layouts/selected/<kind>")
@api_handler
def get_selected_layout(kind):
    # The design a panel shows and hands to OBS (settings.json, the panel's
    # own key; ADR-005 S4b): the catalog entry, with the Qt panel's
    # fallbacks when the kept one is gone; 404 when the kind lists none.
    entry = WebOps.get_selected_layout(_selection_kind(kind))
    if entry is None:
        raise ApiError(NOT_FOUND, f"no {kind} layout is installed", 404)
    return ok(data=entry)


@api_v1.route("/layouts/selected/board/obs-path")
@api_handler
def get_board_files():
    # The local files the Board page tells OBS to read (ADR-005 S4s):
    # {"designId": <the selected design, null without one>, "design": <its file,
    # null without one>, "winnerPopup": <the popup's>}. Absolute paths, which
    # name the operator's account: apart from GET /layouts, and guarded like the
    # player DB. Not state: no revision.
    return ok(data=WebOps.get_board_files())


@api_v1.route("/layouts/selected/<kind>", methods=["PUT"])
@write_op("layout.select")
def select_layout(kind):
    # {"id": "<layout id>"}: one the catalog lists for the kind. Kept under
    # the panel's own settings.json key, as the panel keeps it. Settings,
    # not state: no revision.
    kind = _selection_kind(kind)
    layoutId = _json_body().get("id")
    if not isinstance(layoutId, str) or not layoutId:
        raise ApiError(INVALID_ARGUMENT, "id must be a layout id", 400)
    entry = WebOps.select_layout(kind, layoutId)
    if entry is None:
        raise ApiError(
            INVALID_ARGUMENT, f"unknown {kind} layout: {layoutId}", 400)
    return ok(data=entry)


@api_v1.route("/layouts/selected/board:reveal", methods=["POST"])
@write_op("layout.board.reveal")
def reveal_board_file():
    # {"target": "design" | "winnerPopup"}, and for "design" {"designId": the
    # design the client shows}: shows that file in this PC's file manager
    # (ADR-005 S4s). The path is the catalog's: a client names a target, never a
    # path. WebAccess.THIS_PC: a window is not to be opened on the streaming PC's
    # screen from another computer, token or not. 404 when the file is not there,
    # 409 when another design is selected by now: not the file the operator saw.
    body = _json_body()
    target = body.get("target")
    if not isinstance(target, str) or target not in LayoutCatalog.BOARD_FILES:
        raise ApiError(
            INVALID_ARGUMENT,
            f"target must be one of: {', '.join(LayoutCatalog.BOARD_FILES)}",
            400,
        )
    designId = None
    if target == LayoutCatalog.BOARD_FILE_DESIGN:
        designId = body.get("designId")
        if not isinstance(designId, str) or not designId:
            raise ApiError(INVALID_ARGUMENT,
                           "designId must name the design shown", 400)
    try:
        shown = WebOps.reveal_board_file(target, designId)
    except LayoutCatalog.SelectionChanged:
        raise ApiError(CONFLICT, "another design is selected by now", 409)
    if not shown:
        raise ApiError(NOT_FOUND, f"no {target} file to show", 404)
    return ok()


@api_v1.route("/stats/overlays")
@api_handler
def get_stats_overlays():
    # The statistics overlays the Stats Display Settings page offers, the
    # selected one and the Companion macro's request (ADR-005 S4l; core's
    # StatsOverlays). `refresh.url` is built here: only the server knows the
    # host (the LAN IP when LAN access is on). Settings, not state: no
    # revision.
    return ok(data=WebOps.get_stats_overlays())


@api_v1.route("/stats/overlays/selected", methods=["PUT"])
@write_op("stats.overlay.select")
def select_stats_overlay():
    # {"key": "<overlay key>"}: one GET /stats/overlays lists. Kept as the
    # Qt panel kept it (settings.json's stats_preview.selected_type).
    key = _json_body().get("key")
    item = WebOps.select_stats_overlay(key) if isinstance(key, str) else None
    if item is None:
        raise ApiError(INVALID_ARGUMENT, "key must be a listed overlay", 400)
    return ok(data=item)


# ── The layout kit (ADR-008 D2, D7 R3) ──
# The design lists' (BOARD / Commentary / Top 8, and the Thumbnail page's
# templates) "make a new design", "copy for an AI" and "open the folder":
# core's LayoutKit / LayoutCatalog. All
# WebAccess.SHELL: layout/ is served on the overlays' origin, so a layout's
# script must not make a design nor open a window on this PC (headless has
# no shared view: SHELL is 403 there). Every answer is no-store. Not in the
# API catalog. A refusal answers core's code as error.reason with the words
# of _KIT_REFUSALS; core's message (it may name a path) goes to the log.

_KIT_REFUSALS = {
    LayoutKit.BAD_KIND: (INVALID_ARGUMENT,
                         "kind must be one of: " + ", ".join(LayoutKit.KINDS),
                         400),
    LayoutKit.BAD_NAME: (
        INVALID_ARGUMENT,
        f"name must be 1 to {LayoutKit.NAME_MAX} of A-Z a-z 0-9 _ -, "
        "starting with a letter or a digit", 400),
    LayoutKit.BAD_DISPLAY_NAME: (
        INVALID_ARGUMENT,
        f"displayName must be at most {LayoutKit.DISPLAY_NAME_MAX} "
        "characters, no control characters", 400),
    LayoutKit.RESERVED: (CONFLICT, "that folder is the release's", 409),
    LayoutKit.EXISTS: (CONFLICT, "a design of that name exists", 409),
    LayoutKit.KIT_MISSING: (INTERNAL, "the layout kit is not whole", 500),
    LayoutKit.NOT_LISTED: (
        INTERNAL, "the design's folder was made but is not listed", 500),
    LayoutKit.WRITE_FAILED: (INTERNAL, "the design could not be made", 500),
}
_KIT_REFUSAL_OTHER = (INTERNAL, "the design could not be made", 500)


def _kit_refused(operation, error):
    logger.info(f"API v1: layout {operation} refused: {error.code}: "
                f"{error.message}")
    api, words, status = _KIT_REFUSALS.get(error.code, _KIT_REFUSAL_OTHER)
    return ApiError(api, words, status, reason=error.code)


@api_v1.route("/layouts:create", methods=["POST"])
@_no_store_answers
@write_op("layout.create")
def create_layout():
    # {"kind": "scoreboard" | "commentary" | "top8" | "thumbnail" | "result",
    # "name":
    # "<A-Z a-z 0-9 _ ->", "displayName"?: "<any text, 64 at most>"}: makes
    # layout/<prefix><name>/ from the kit (core's LayoutKit), shown as the
    # display name (the name without one) -> 201 its catalog entry (GET
    # /layouts' shape). Refused with error.reason: 400 bad_kind / bad_name /
    # bad_display_name, 409 reserved / exists, 500 kit_missing / write_failed
    # / not_listed (made, left in layout/). Settings and state untouched: no
    # revision.
    body = _json_body()
    try:
        entry = WebOps.create_layout(body.get("kind"), body.get("name"),
                                     body.get("displayName"))
    except LayoutKit.LayoutKitError as error:
        raise _kit_refused("create", error)
    return ok(data=entry, status=201)


@api_v1.route("/layouts/kit/<kind>/ai-prompt")
@_no_store_answers
@api_handler
def get_layout_ai_prompt(kind):
    # {"kind", "text"}: the kit's AI_PROMPT.md of the kind, what the list's
    # "copy for an AI" puts on the clipboard (text, never rendered).
    try:
        text = WebOps.get_layout_ai_prompt(kind)
    except LayoutKit.LayoutKitError as error:
        raise _kit_refused("ai-prompt", error)
    return ok(data={"kind": kind, "text": text})


@api_v1.route("/layouts:reveal", methods=["POST"])
@_no_store_answers
@write_op("layout.reveal")
def reveal_layout_folder():
    # {"id": "<a layout id GET /layouts lists>"}: opens its folder in this
    # PC's file manager. The path is the catalog's: a client names an id,
    # never a path. 404 when the catalog lists no such layout.
    layoutId = _json_body().get("id")
    if not isinstance(layoutId, str) or not layoutId:
        raise ApiError(INVALID_ARGUMENT, "id must be a layout id", 400)
    if not WebOps.reveal_layout_folder(layoutId):
        raise ApiError(NOT_FOUND, "no such layout's folder to show", 404)
    return ok()


@api_v1.route("/layouts/folder:reveal", methods=["POST"])
@_no_store_answers
@write_op("layout.folder.reveal")
def reveal_layouts_folder():
    # Opens the layout/ folder itself in this PC's file manager (Help &
    # Settings menu). Takes no body and no path: the folder is core's.
    # 404 when layout/ does not exist.
    if not WebOps.reveal_layouts_folder():
        raise ApiError(NOT_FOUND, "no layout folder to show", 404)
    return ok()
