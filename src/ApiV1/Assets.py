"""Game asset packs (ADR-005 S-final SF-3b / SF-4b-1 / SF-5a-2)."""

from urllib.parse import unquote

from flask import request
from loguru import logger

from ..core import AssetPackService as assets
from .. import AutonaWebOperations as WebOps
from .Base import (
    ApiError, BODY_NONE, CONFLICT, INTERNAL, INVALID_ARGUMENT, NOT_FOUND,
    NOT_READY, PAYLOAD_TOO_LARGE, UNAVAILABLE, _json_body, _no_store,
    _no_store_answers, _require_confirm, _truthy, api_handler, api_v1, ok,
    write_op)


# What the "Add game assets" window shows and does, for the page that
# replaces it (SF-4b): core's AssetPackService. The list is THIS_PC (it may
# fetch from GitHub). Everything else is WebAccess.SHELL (SF-4b-1): the last
# job's state (a job's messages may name this PC's paths), the ZIP upload,
# the jobs that write user_data/games (an install, the uploaded ZIP's
# import, the picked folder's import) and their cancel, and the games
# folder's reveal -- THIS_PC also lets the layout/ pages of this origin
# through, which must not replace installed games, download gigabytes or
# fill the disk. The secret is the shell's, handed only to the shared
# view's main frame: headless answers them all 403. A folder is imported by
# the id of the shell's pick only (SF-5a-2: the shared view's shell request
# pickFolder, the native dialog; core holds the path) -- never a path a
# request names. Every answer is no-store, and a refusal
# answers core's code (error.reason) with the words of _ASSET_REFUSALS --
# core's message, which may name a path or the archive's entries, goes to
# the log alone. Not listed in the API catalog (the shared view's page
# alone may call them).


@api_v1.route("/assets/packs")
@api_handler
def get_asset_packs():
    # {"source": {"page", "index"}, "index": {"status", "error",
    # "fetchedAt"}, "games": [{"code", "name", "available", "installed",
    # "packs": [{"name", "size", "version", "installedVersion",
    # "installed", "updateAvailable", "default"}]}]}
    # (AssetPackService.Packs). The index is fetched on this
    # thread when it is not cached or older than 10 minutes, or
    # `?refresh=true` (at most once every 5 seconds); a failed fetch is
    # still 200, index.status "error", with the installed games.
    refresh = _truthy(request.args.get("refresh", ""))
    return ok(data=WebOps.get_asset_packs(refresh=refresh))


@api_v1.route("/assets/job")
@api_handler
def get_assets_job():
    # The last asset job's state: {"revision", "status" (idle | running |
    # done | error | cancelled), "operation", "game", "stage" (download |
    # extract | copy | scan), "pack", "file", "done", "total" (bytes for a
    # download, entries / files for an import), "imported", "skipped",
    # "skippedEntries", "skippedEntriesMore", "failed": [{"name",
    # "message"}], "error" (core's reason), "message"}.
    # SHELL (SF-4b-1; THIS_PC until then): a message may name this PC's
    # paths, and the shared view's page is its one reader.
    return _no_store(ok(data=WebOps.get_assets_job()))


# Core's refusal codes (AssetPackService.AssetPackError.code, and BUSY) ->
# (code, fixed words, status). The answer's error.reason is core's code.
_ASSET_REFUSALS = {
    assets.UNKNOWN_GAME: (NOT_FOUND, "no such game in the asset index", 404),
    assets.UNKNOWN_PACK: (INVALID_ARGUMENT,
                          "not an offered pack of that game", 400),
    assets.NO_PACKS: (INVALID_ARGUMENT, "select at least one pack", 400),
    assets.INDEX_UNAVAILABLE: (
        NOT_READY, "the asset index is not loaded: list the packs first",
        409),
    assets.BAD_INDEX: (INTERNAL, "the asset index could not be used", 500),
    assets.NOT_A_ZIP: (INVALID_ARGUMENT, "not a readable ZIP", 400),
    assets.NOT_A_FOLDER: (INVALID_ARGUMENT, "not a folder", 400),
    assets.UNSAFE_ARCHIVE: (
        INVALID_ARGUMENT,
        "the ZIP has an entry that would be written outside its folder", 400),
    assets.TOO_LARGE: (PAYLOAD_TOO_LARGE, "the ZIP is too large", 413),
    assets.NO_GAME: (
        INVALID_ARGUMENT,
        "no game found: a game folder must contain base_files/config.json",
        400),
    assets.BAD_NAME: (INVALID_ARGUMENT,
                      "a game's folder name cannot be used", 400),
    assets.INCOMPLETE: (INVALID_ARGUMENT,
                        "the upload did not arrive whole", 400),
    assets.SUPERSEDED: (CONFLICT, "a newer upload replaced this one", 409),
    assets.DISK_FULL: (NOT_READY, "not enough free space on this PC", 409),
    assets.UNKNOWN_UPLOAD: (
        NOT_FOUND,
        "no such upload (imported, dropped, replaced or expired)", 404),
    assets.UNKNOWN_PICK: (
        NOT_FOUND, "no such folder pick (imported, replaced or expired)",
        404),
    assets.BUSY: (CONFLICT, "another asset job is running", 409),
    assets.STOPPED: (UNAVAILABLE, "the app is shutting down", 503),
    assets.FAILED: (INTERNAL, "the asset operation failed", 500),
}
_ASSET_REFUSAL_OTHER = (INTERNAL, "the asset operation failed", 500)


def _asset_refused(operation, code, message=None):
    """The ApiError for core's refusal ``code``: _ASSET_REFUSALS' words, the
    code as error.reason. Core's ``message`` is logged here, never answered
    (it may name a path or the archive's entries)."""
    if message is not None:
        logger.info(f"API v1: assets {operation} refused: {code}: {message}")
    api, words, status = _ASSET_REFUSALS.get(code, _ASSET_REFUSAL_OTHER)
    return ApiError(api, words, status, reason=code)


# The client's file name (X-Autona-File-Name, percent-encoded UTF-8: a
# header carries latin-1 alone): it names a game at the ZIP's top.
ASSET_FILE_NAME_HEADER = "X-Autona-File-Name"
_ASSET_FILE_NAME_MAX = 255


def _asset_file_name():
    raw = request.headers.get(ASSET_FILE_NAME_HEADER)
    if raw is None or raw == "":
        return None
    try:
        name = unquote(raw, errors="strict")
    except UnicodeDecodeError:
        name = None
    if (not name or len(name) > _ASSET_FILE_NAME_MAX
            or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise ApiError(
            INVALID_ARGUMENT, f"{ASSET_FILE_NAME_HEADER} must be the file's "
            "name, percent-encoded UTF-8", 400)
    return name


def _asset_job_started(operation, answer):
    # A job's start: (STARTED, revision) -> 202 with its revision in
    # data.job (GET /assets/job follows it), or BUSY -> 409 reason "busy".
    started, revision = answer
    if started == assets.BUSY:
        raise _asset_refused(operation, assets.BUSY)
    return ok(data={"accepted": True, "operation": operation,
                    "job": revision}, status=202)


@api_v1.route("/assets/uploads", methods=["POST"])
@_no_store_answers
@write_op("assets.upload", body=BODY_NONE)
def upload_assets_zip():
    # The ZIP's bytes as the body (not multipart), with a Content-Length
    # (400 without: chunked is refused) of at most MAX_UPLOAD_BYTES (413
    # over): both answered without this reading a byte (werkzeug then reads
    # the rest and drops it: write_op's docstring). X-Autona-File-Name: the
    # file's name, percent-encoded (it names a game at the ZIP's top; never
    # logged). Core reads it to a file outside the served folders, probes it
    # and holds it (one at a time, a new one replacing it; for
    # UPLOAD_EXPIRY_SECS) -> 201 {"upload": its id, "games": the games it
    # holds, "conflicts": the installed ones among them, "expiresInSec"}.
    # The path is never answered.
    request.max_content_length = assets.MAX_UPLOAD_BYTES
    length = request.content_length
    if length is None:
        raise ApiError(
            INVALID_ARGUMENT, "Content-Length is required: send the ZIP's "
            "bytes as the body, not chunked", 400)
    if length > assets.MAX_UPLOAD_BYTES:
        raise ApiError(
            PAYLOAD_TOO_LARGE,
            f"an upload is at most {assets.MAX_UPLOAD_BYTES} bytes", 413,
            reason=assets.TOO_LARGE)
    fileName = _asset_file_name()
    try:
        uploadId, games, conflicts = WebOps.upload_assets_zip(
            request.stream, length, fileName)
    except assets.AssetPackError as error:
        raise _asset_refused("upload", error.code, error.message)
    return ok(data={"upload": uploadId, "games": games,
                    "conflicts": conflicts,
                    "expiresInSec": assets.UPLOAD_EXPIRY_SECS}, status=201)


@api_v1.route("/assets/uploads/<upload_id>", methods=["DELETE"])
@_no_store_answers
@write_op("assets.upload.drop", body=BODY_NONE)
def drop_asset_upload(upload_id):
    # Remove the upload held by that id -> {"removed": whether one was}
    # (not a 404: imported, replaced or expired is gone all the same).
    return ok(data={"removed": bool(WebOps.drop_asset_upload(upload_id))})


@api_v1.route("/assets:importZip", methods=["POST"])
@_no_store_answers
@write_op("assets.importZip", log_keys_only=True)
def import_assets_zip():
    # {"upload": POST /assets/uploads's id, "overwrite": [the installed
    # games to replace -- each one of the upload's conflicts, else 400],
    # "confirm": true when overwrite names any}: imports the upload (core
    # takes it out: the job removes it however it ends) -> 202 {"accepted",
    # "operation": "importZip", "job": its revision}. 404 reason
    # unknown_upload; 409 reason busy while a job runs (the upload stays).
    # Logged by key: the body names the upload.
    body = _json_body()
    uploadId = body.get("upload")
    if not isinstance(uploadId, str) or not uploadId:
        raise ApiError(INVALID_ARGUMENT,
                       "upload must be POST /assets/uploads's data.upload",
                       400)
    overwrite = body.get("overwrite")
    if overwrite is None:
        overwrite = []
    if not isinstance(overwrite, list) or not all(
            isinstance(name, str) and name for name in overwrite):
        raise ApiError(INVALID_ARGUMENT,
                       "overwrite must be a list of game names", 400)
    try:
        _games, conflicts = WebOps.asset_upload_games(uploadId)
    except assets.AssetPackError as error:
        raise _asset_refused("importZip", error.code, error.message)
    if any(name not in conflicts for name in overwrite):
        raise ApiError(
            INVALID_ARGUMENT, "overwrite may name only the upload's "
            "conflicts (the installed games it would replace)", 400)
    if overwrite:
        _require_confirm(body)
    try:
        answer = WebOps.import_asset_upload(
            uploadId, list(dict.fromkeys(overwrite)))
    except assets.AssetPackError as error:
        raise _asset_refused("importZip", error.code, error.message)
    return _asset_job_started(assets.IMPORT_ZIP, answer)


@api_v1.route("/assets:importFolder", methods=["POST"])
@_no_store_answers
@write_op("assets.importFolder", log_keys_only=True)
def import_assets_folder():
    # {"pick": the shell request pickFolder's id (the folder the operator
    # picked in the desktop's dialog; core holds its path), "overwrite":
    # [the installed games to replace -- each one of the pick's conflicts,
    # else 400], "confirm": true when overwrite names any}: imports the
    # folder (core takes the pick out) -> 202 {"accepted", "operation":
    # "importFolder", "job": its revision}. 404 reason unknown_pick
    # (imported, replaced or expired); 409 reason busy while a job runs
    # (the pick stays). No path is taken or answered -- nor told by the
    # job's state (GET /assets/job): a game it could not copy says how many
    # files and the OS's reason, the rest goes to the debug log (core's
    # _JobText). Logged by key: the body names the pick. The folder of
    # Autona was refused when picked (no_game); user_data/games picked
    # imports its games as they are; a game holding user_data/games inside
    # is the job's failure for that game.
    body = _json_body()
    pick = body.get("pick")
    if not isinstance(pick, str) or not pick:
        raise ApiError(INVALID_ARGUMENT,
                       "pick must be the shell request pickFolder's pick",
                       400)
    overwrite = body.get("overwrite")
    if overwrite is None:
        overwrite = []
    if not isinstance(overwrite, list) or not all(
            isinstance(name, str) and name for name in overwrite):
        raise ApiError(INVALID_ARGUMENT,
                       "overwrite must be a list of game names", 400)
    try:
        _games, conflicts = WebOps.asset_folder_pick_games(pick)
    except assets.AssetPackError as error:
        raise _asset_refused("importFolder", error.code, error.message)
    if any(name not in conflicts for name in overwrite):
        raise ApiError(
            INVALID_ARGUMENT, "overwrite may name only the pick's conflicts "
            "(the installed games it would replace)", 400)
    if overwrite:
        _require_confirm(body)
    try:
        answer = WebOps.import_asset_folder_pick(
            pick, list(dict.fromkeys(overwrite)))
    except assets.AssetPackError as error:
        raise _asset_refused("importFolder", error.code, error.message)
    return _asset_job_started(assets.IMPORT_FOLDER, answer)


@api_v1.route("/assets/packs:install", methods=["POST"])
@_no_store_answers
@write_op("assets.packs.install")
def install_asset_packs():
    # {"game": an index game's code, "packs": [allowed pack names] (absent
    # or null: the default ones it has), "confirm": true (always: it
    # replaces the game's files and downloads up to gigabytes)} -> 202
    # {"accepted", "operation": "install", "job": its revision}. The cached
    # index (GET /assets/packs loads it): 409 NOT_READY reason
    # index_unavailable when there is none; this write never fetches.
    body = _json_body()
    game = body.get("game")
    if not isinstance(game, str) or not game:
        raise ApiError(INVALID_ARGUMENT, "game must be an index game's code",
                       400)
    packs = body.get("packs")
    if packs is not None and (not isinstance(packs, list) or not all(
            isinstance(name, str) for name in packs)):
        raise ApiError(INVALID_ARGUMENT, "packs must be a list of pack names",
                       400)
    _require_confirm(body)
    try:
        answer = WebOps.install_asset_packs(game, packs)
    except assets.AssetPackError as error:
        raise _asset_refused("install", error.code, error.message)
    return _asset_job_started(assets.INSTALL, answer)


@api_v1.route("/assets/job:cancel", methods=["POST"])
@_no_store_answers
@write_op("assets.job.cancel")
def cancel_assets_job():
    # {"revision": the job's (GET /assets/job / the start's data.job)}: asks
    # that job to stop -> {"cancelled": false when it is not running (done,
    # or another job runs)}. Seen at the job's next step: GET /assets/job
    # tells when it has stopped.
    body = _json_body()
    revision = body.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or \
            revision < 1:
        raise ApiError(INVALID_ARGUMENT,
                       "revision must be the job's revision", 400)
    return ok(data={"cancelled": bool(WebOps.cancel_assets_job(revision))})


@api_v1.route("/assets/games-folder:reveal", methods=["POST"])
@_no_store_answers
@write_op("assets.gamesFolder.reveal")
def reveal_games_folder():
    # Opens user_data/games in this PC's file manager (made first). Takes
    # no path: the folder is core's.
    if not WebOps.reveal_games_folder():
        raise ApiError(INTERNAL, "the games folder could not be shown", 500)
    return ok()
