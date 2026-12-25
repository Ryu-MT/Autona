"""The archive clipper (ADR-006): the jobs, their review and export, the
templates, and the worker."""

import re

from flask import Response, request, send_file
from loguru import logger
from werkzeug.exceptions import RequestedRangeNotSatisfiable

from ..core import ArchiveJobService as archive
from ..core import WebAccess
from ..core import ArchiveWorkerInstaller as workerInstall
from ..core.ShellPicks import ShellPicks
from .. import AutonaWebOperations as WebOps
from .Base import (
    ApiError, CONFLICT, INTERNAL, INVALID_ARGUMENT, NOT_FOUND, NOT_READY,
    UNAVAILABLE, UNSUPPORTED_MEDIA_TYPE, _json_body, _no_store_answers,
    _truthy, api_handler, api_v1, ok, write_op)


# The page /web/app/archive: the worker's status and the work folder, the
# jobs (start, list, read, cancel, resume). Core's ArchiveJobService; not in
# the state (D6: the page polls GET /archive/jobs/<id>). The reads are
# WebAccess.THIS_PC and the writes WebAccess.SHELL (D7: they name this PC's
# paths and files, never for a LAN device, not with the token; a write
# can start a process or move the work folder, so a browser needs the
# desktop's explicit archive editor grant). Every answer is no-store. A
# refusal answers core's Japanese message as error.message (the page shows
# it as it is) and core's code as error.reason. Not in the API catalog (the
# page alone calls them).

# Core's refusal codes -> (code, status).
_ARCHIVE_REFUSALS = {
    archive.INVALID: (INVALID_ARGUMENT, 400),
    archive.NOT_FOUND: (NOT_FOUND, 404),
    archive.BUSY: (CONFLICT, 409),
    archive.NOT_RUNNING: (CONFLICT, 409),
    archive.ALREADY_DONE: (CONFLICT, 409),
    archive.SOURCE_UNUSABLE: (CONFLICT, 409),
    archive.WORK_DIR_UNUSABLE: (NOT_READY, 409),
    archive.UNREADABLE: (CONFLICT, 409),
    archive.NOT_PREVIEWABLE: (UNSUPPORTED_MEDIA_TYPE, 415),
    archive.NOT_DONE: (CONFLICT, 409),
    archive.UNAVAILABLE: (UNAVAILABLE, 503),
    archive.STOPPING: (UNAVAILABLE, 503),
    archive.FETCH_FAILED: (UNAVAILABLE, 503),
    archive.UNSUPPORTED: (CONFLICT, 409),
    archive.NO_SETS: (CONFLICT, 409),
    archive.SUPERSEDED: (CONFLICT, 409),
    archive.WORKER_FAILED: (UNAVAILABLE, 503),
    archive.SAVE_FAILED: (NOT_READY, 409),
}


def _archive_refused(error):
    code, status = _ARCHIVE_REFUSALS.get(error.code, (INTERNAL, 500))
    return ApiError(code, error.message, status, reason=error.code)


# A job's body: the source, the results (the sets of a tournament: a few
# hundred at most) and the event name.
ARCHIVE_JOB_MAX_BODY = 2 * 1024 * 1024


@api_v1.route("/archive/status")
@_no_store_answers
@api_handler
def get_archive_status():
    # {"available", "version", "format", "features" (what the worker does
    # beyond its format: ["titles"], ADR-006 A6), "reason" (why not,
    # Japanese), "work_dir", "thumbnail_background" ("frame" / "settings",
    # A6), "running_job" (its id or null), "running_kind" ("analysis" /
    # "export" / null, ADR-006 A4)}. The worker is probed on
    # this thread the first time (`<worker> version`, up to 8 s: below the
    # web client's 10 s) and with `?refresh=true`; an unavailable one is
    # probed again after 30 s.
    refresh = _truthy(request.args.get("refresh", ""))
    return ok(data=_archive_status(WebOps.get_archive_status(refresh=refresh)))


def _archive_status(status):
    if (request.headers.get("Sec-Fetch-Site") == "same-origin"
            and WebAccess.ArchiveEditorMatches(request.headers.get(WebAccess.ARCHIVE_HEADER))):
        return {**status, "browser_edit": True}
    return status


@api_v1.route("/archive/settings", methods=["PATCH"])
@_no_store_answers
@write_op("archive.settings", log_keys_only=True)
def archive_settings_update():
    # {"work_dir"?: an absolute path (made when it is not there; 400 when
    # it is empty, relative or cannot be made; 409 while a job runs),
    # "thumbnail_background"?: "frame" / "settings" (ADR-006 A6)}, one at
    # least and nothing else (400) -> the status. Logged by key: the path
    # names this PC's user.
    body = _json_body()
    try:
        data = WebOps.update_archive_settings(body)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data=_archive_status(data))


@api_v1.route("/archive/jobs")
@_no_store_answers
@api_handler
def get_archive_jobs():
    # {"jobs": [{"id", "created_at", "source", "state", "sets",
    # "needs_review"}]}, newest first.
    return ok(data={"jobs": WebOps.get_archive_jobs()})


@api_v1.route("/archive/jobs", methods=["POST"])
@_no_store_answers
@write_op("archive.jobs.create", log_keys_only=True,
          max_body=ARCHIVE_JOB_MAX_BODY)
def archive_job_create():
    # {"source": a http(s) URL, a full path or {"pick": a pickFile id},
    # "results": the sets ({"sets": [{"p1", "p2", "s1", "s2", "round"?}]}) or
    # null, "event": the name for the titles or null} -> 201 {"job"}. 400
    # (the request), 503 (no worker, or the app is closing), 409 (a job
    # runs). Logged by key: the body names a path or a URL.
    body = _json_body()
    try:
        source = body.get("source")
        if isinstance(source, dict) and source.keys() == {"pick"}:
            picks = ShellPicks.instance
            source = picks.Resolve("file", source["pick"]) \
                if picks is not None else None
            if source is None:
                raise archive.ArchiveError(
                    archive.INVALID, "元動画のファイルをもう一度選んでください。")
        job = WebOps.create_archive_job(
            source, body.get("results"), body.get("event"))
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"job": job}, status=201)


@api_v1.route("/archive/results:prepare", methods=["POST"])
@_no_store_answers
@write_op("archive.results.prepare", log_keys_only=True,
          max_body=ARCHIVE_JOB_MAX_BODY)
def archive_results_prepare():
    # A job's results with their characters (ADR-006 A5), before the job is
    # made (Create takes them as they are): {"kind": "startgg", "url": the
    # event's} / {"kind": "matchlog", "date": "YYYYMMDD", "tournament": a
    # name or null (every record of the day)} / {"kind": "json", "results":
    # the file's} -> {"results": vodsplit's results, "summary": {"sets",
    # "game", "records", "sources": {"scoreboard", "report", "mains",
    # "given", "none"}}}. 400 (the request), 404 (no such event, no set
    # reported, no record of that day / tournament), 503 (start.gg did not
    # answer, or not within the fetch's deadline). SHELL, as Create: it
    # asks start.gg for any event. A start.gg event waits for start.gg on
    # this thread. Logged by key: the body names players.
    body = _json_body()
    try:
        data = WebOps.prepare_archive_results(body)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data=data)


@api_v1.route("/archive/match-logs")
@_no_store_answers
@api_handler
def get_archive_match_logs():
    # The match log's days (ADR-006 A5: the page's choices for the results
    # "Autona's log"): {"days": [{"date": "YYYYMMDD", "records",
    # "tournaments": [{"name" ("" for none), "records"}]}]}, newest first,
    # the records a matchlog prepare uses. THIS_PC, as the archive's other
    # reads.
    return ok(data={"days": WebOps.get_archive_match_logs()})


@api_v1.route("/archive/characters")
@_no_store_answers
@api_handler
def get_archive_characters():
    # The colours a set's characters may be drawn in (ADR-006 A6: the
    # review's "skins"): {"characters": {codename: [{"skin": the number in
    # its files' names, "icon": that skin's icon in the game's folder
    # ("base_files/icon/<file>") or null}]}} of the scanned game `?game=`
    # (its codename: the set's game, not necessarily the loaded one), the
    # skins in ascending order. {} for a game not scanned; 400 without
    # one. THIS_PC, as the archive's other reads.
    game = request.args.get("game", "")
    if not game:
        raise ApiError(INVALID_ARGUMENT, "game is required", 400)
    return ok(data={"characters": WebOps.get_archive_characters(game)})


@api_v1.route("/archive/jobs/<job_id>")
@_no_store_answers
@api_handler
def get_archive_job(job_id):
    # {"job": the job (its progress while it runs), "sets": its
    # out/sets.json, or null while it runs (a resumed job's file is the
    # previous run's) or when there is none}. 404 for an unknown id.
    try:
        job, sets = WebOps.get_archive_job(job_id)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"job": job, "sets": sets})


def _archive_file(found, missing):
    # One of a job's files (ADR-006 A3, D7): core names it from the job
    # alone (the request never names a path). Ranges (206: the <video>
    # seeks) and HEAD; the type core's, not sniffed (nosniff), and no-store
    # (outside the route's decorator: a video kept out of the browser's
    # disk cache too). A range past the end answers werkzeug's 416 (with
    # its "Content-Range: bytes */<size>"), not api_handler's 500. The file
    # gone since core looked (deleted, moved) is a 404 with `missing`, core's
    # words; one that cannot be opened (held by another app, no permission)
    # a 409 -- as the other refusals, never the path.
    path, kind = found
    try:
        resp = send_file(path, mimetype=kind, conditional=True)
    except RequestedRangeNotSatisfiable as error:
        resp = error.get_response()
    except FileNotFoundError:
        raise _archive_refused(archive.ArchiveError(archive.NOT_FOUND,
                                                    missing)) from None
    except OSError as error:
        logger.warning(f"Archive: a preview file could not be opened "
                       f"({type(error).__name__}, errno {error.errno})")
        raise _archive_refused(archive.ArchiveError(
            archive.UNREADABLE, archive.FILE_UNREADABLE)) from None
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@api_v1.route("/archive/jobs/<job_id>/video")
@_no_store_answers
@api_handler
def get_archive_video(job_id):
    # The video the job was run on: the file of this PC its job.json names,
    # or (a URL) the one the worker downloaded into the work folder's
    # downloads/. 404 for an unknown or running job, a share's path, a file
    # outside the work folder, not a video (archive._VIDEO_SUFFIXES) or one
    # that is gone; 415 for a video there is that the preview cannot play
    # (.flv / .ts ...: only .mp4 / .m4v / .webm / .mkv / .mov are served);
    # 409 when it cannot be opened.
    try:
        return _archive_file(WebOps.get_archive_video(job_id),
                             archive.VIDEO_MISSING)
    except archive.ArchiveError as error:
        raise _archive_refused(error)


@api_v1.route("/archive/jobs/<job_id>/preview")
@_no_store_answers
@api_handler
def get_archive_preview(job_id):
    # Only the position and output kind are caller-controlled. The worker
    # gets the same local job file as /video and a fixed duration.
    start = request.args.get("start", "")
    kind = request.args.get("kind", "video")
    if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,3})?", start) or kind not in ("video", "audio"):
        raise ApiError(INVALID_ARGUMENT, "invalid preview position or kind", 400)
    audio = kind == "audio"
    try:
        data = WebOps.get_archive_preview(job_id, float(start), audio)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return Response(data, mimetype="application/octet-stream" if audio else "video/webm",
                    headers={"X-Content-Type-Options": "nosniff"})


@api_v1.route("/archive/jobs/<job_id>/frames/<no>")
@_no_store_answers
@api_handler
def get_archive_frame(job_id, no):
    # Set `no`'s background frame (a JPEG the worker wrote into the job's
    # out/, sets.json's "thumb"). 404 when there is none (the worker was not
    # run with --thumbs, the job runs, no such set); 409 when it cannot be
    # opened.
    try:
        return _archive_file(WebOps.get_archive_frame(job_id, no),
                             archive.FRAME_MISSING)
    except archive.ArchiveError as error:
        raise _archive_refused(error)


@api_v1.route("/archive/jobs/<job_id>:cancel", methods=["POST"])
@_no_store_answers
@write_op("archive.job.cancel")
def archive_job_cancel(job_id):
    # Asks the running job -- its analysis or its export (ADR-006 A4) --
    # to stop -> {"job"} (still running until the worker stops: the page
    # follows it). 409 when it is not running.
    try:
        job = WebOps.cancel_archive_job(job_id)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"job": job})


@api_v1.route("/archive/jobs/<job_id>:resume", methods=["POST"])
@_no_store_answers
@write_op("archive.job.resume")
def archive_job_resume(job_id):
    # Runs the job again with the same arguments (the worker resumes from
    # its caches) -> {"job"}. 409 while a job runs, when it is done, or when
    # its job.json's source would not pass a start's checks (reason
    # "source"); 503 as a start.
    try:
        job = WebOps.resume_archive_job(job_id)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"job": job})


@api_v1.route("/archive/jobs/<job_id>:reanalyze", methods=["POST"])
@_no_store_answers
@write_op("archive.job.reanalyze", log_keys_only=True,
          max_body=ARCHIVE_JOB_MAX_BODY)
def archive_job_reanalyze(job_id):
    # {"redetect": true} reads the video from scratch without replacing
    # results. Require the explicit flag on its own for this costly operation.
    # {"results": the tournament's sets, as results:prepare gives them} ->
    # {"job"} (its analysis running again: the page follows it). Any job
    # that is not running, done ones too: its results.json is replaced, what
    # the run makes again removed (the frames and title files of out/, the
    # thumbnails), and the worker runs as a resume does -- from its analysis
    # cache while the video is there (the job's "analysis_cached"). The
    # review keeps what still fits the new sets; the clips stay. 400 (the
    # results: none, or not a tournament's sets), 404, 409 while a job runs
    # or its thumbnails are drawn (reason "busy") or when its job.json's
    # source would not pass a start's checks (reason "source"); 503 as a
    # start. Logged by key: the results name players.
    body = _json_body()
    try:
        if "redetect" in body:
            if body["redetect"] is not True or len(body) != 1:
                raise archive.ArchiveError(archive.INVALID, (
                    "試合の再検出には redetect に true だけを指定してください。"))
            job = WebOps.redetect_archive_job(job_id)
        else:
            job = WebOps.reanalyze_archive_job(job_id, body.get("results"))
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"job": job})


@api_v1.route("/archive/jobs/<job_id>/review")
@_no_store_answers
@api_handler
def get_archive_review(job_id):
    # {"review": {"format": 1, "sets": {"<no>": {"confirmed"?, "start"?,
    # "end"?, "set"?, "skins"?} | {"removed": true}}}} (ADR-006 A4; skins,
    # the thumbnail's colours, A6): what the operator changed about the
    # job's sets -- what of its review.json still fits its out/sets.json.
    # Empty for a job whose analysis is not done or runs. 404 for an
    # unknown id.
    try:
        review = WebOps.get_archive_review(job_id)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"review": review})


@api_v1.route("/archive/jobs/<job_id>/chapters")
@_no_store_answers
@api_handler
def get_archive_chapters(job_id):
    # {"chapters": [{"at": s, "label"}], "text": the lines to paste into the
    # stream archive's description, "valid": whether YouTube takes them,
    # "problems": ["no_confirmed" | "too_few" | "merged" | "too_long"]}: the job's
    # confirmed sets (its review) as chapters of the whole video. `opening`
    # (optional) names the chapter at 0:00. 404 for an unknown id; 409 while
    # its analysis runs or when it is not done.
    try:
        chapters = WebOps.get_archive_chapters(
            job_id, request.args.get("opening"))
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data=chapters)


@api_v1.route("/archive/jobs/<job_id>/review", methods=["PUT"])
@_no_store_answers
@write_op("archive.job.review", log_keys_only=True,
          max_body=ARCHIVE_JOB_MAX_BODY)
def archive_review_update(job_id):
    # {"sets": {"<no>": {"confirmed": bool, "start": s, "end": s, "set": a
    # result of the job's (a set's own or one of its unused_sets) or null,
    # "removed": bool, "skins": {"c1" / "c2": {codename: skin number}} (the
    # thumbnail's colours, A6: a codename of the set's result, 0 the
    # default)}}} -- the whole review, each key optional (left out: the
    # worker's; a removed set keeps nothing else, holds no result and is
    # never exported) -> {"review"} as saved. 400 for what does not fit the
    # job's sets (a range under 1 s or outside the video, a result it does
    # not have, one result given twice, a colour for a character its result
    # does not name); 409 while its analysis runs or when it is not done.
    # Logged by key: the results name players.
    body = _json_body()
    try:
        review = WebOps.save_archive_review(job_id, body)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"review": review})


@api_v1.route("/archive/jobs/<job_id>:export", methods=["POST"])
@_no_store_answers
@write_op("archive.job.export")
def archive_job_export(job_id):
    # Cuts the job's confirmed sets (its review) with the worker's export
    # into <job>/clips/ -> {"job"} (its "export" running; the page follows
    # it and cancels it with :cancel). 400 when nothing is confirmed; 409
    # while a job or an export runs, when the job is not done (reason
    # "not_done") or its video is gone (reason "source"); 503 as a start.
    try:
        job = WebOps.export_archive_job(job_id)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"job": job})


@api_v1.route("/archive/templates")
@_no_store_answers
@api_handler
def get_archive_templates():
    # The title templates (ADR-006 A6), in the order the worker picks from:
    # {"templates": [{"id" ("default" or the server's), "stored" (false: the
    # standard one, no file yet), "role" ("match" / "default" / "unused"),
    # "template": {"name", "match", "title", "title_team", "description",
    # "chapter_format", "overflow", "round_map", "aliases", "order"}}]}.
    return ok(data={"templates": WebOps.get_archive_templates()})


@api_v1.route("/archive/templates/<template_id>")
@_no_store_answers
@api_handler
def get_archive_template(template_id):
    # {"template": one entry of the list}. 404 for an unknown id.
    try:
        entry = WebOps.get_archive_template(template_id)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"template": entry})


@api_v1.route("/archive/templates/<template_id>", methods=["PUT"])
@_no_store_answers
@write_op("archive.template.update", log_keys_only=True,
          max_body=ARCHIVE_JOB_MAX_BODY)
def archive_template_update(template_id):
    # {"template": the whole template (unknown keys dropped)} -> {"template":
    # its entry} as saved (the standard one's file written the first time).
    # 400 for what does not pass the checks (types, lengths, the chapter
    # format, a match on the standard one), 404 for an unknown id, 409 when
    # user_data/ cannot be written (reason "save_failed"). Logged by key:
    # the aliases name players.
    body = _json_body()
    try:
        entry = WebOps.save_archive_template(template_id,
                                             body.get("template"))
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"template": entry})


@api_v1.route("/archive/templates/<template_id>", methods=["DELETE"])
@_no_store_answers
@write_op("archive.template.delete")
def archive_template_delete(template_id):
    # Removes the template's file -> {"template": the standard one's entry
    # when it was "default" (back to the standard), else null}. 404 for an
    # unknown id.
    try:
        entry = WebOps.delete_archive_template(template_id)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"template": entry})


@api_v1.route("/archive/templates/<template_id>:duplicate", methods=["POST"])
@_no_store_answers
@write_op("archive.template.duplicate")
def archive_template_duplicate(template_id):
    # A new template with its content, named "<name> のコピー" -> 201
    # {"template": its entry}. 404 for an unknown id, 400 past 100 stored.
    try:
        entry = WebOps.duplicate_archive_template(template_id)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"template": entry}, status=201)


@api_v1.route("/archive/jobs/<job_id>/titles:preview", methods=["POST"])
@_no_store_answers
@write_op("archive.titles.preview", log_keys_only=True,
          max_body=ARCHIVE_JOB_MAX_BODY)
def archive_titles_preview(job_id):
    # {"template": a template as PUT takes it, saved or not} -> {"template":
    # its name, "sets": [{"no", "title", "description", "chapters"}]}: what
    # it makes for each of the job's sets as reviewed whose range is at
    # least 1 s (title / description null for a set with no result), by
    # the worker's `titles` on this thread (the probe and the run within
    # 12 s; one at a time: a newer request kills the older one's worker).
    # 400 (the template), 404, 409 while its analysis runs, when it is not
    # done, when no set is left (reason "no_sets"), when the worker is from
    # before `titles` (reason "unsupported") or for the request a newer one
    # replaced (reason "superseded"); 503 (no worker, no time left, it
    # failed: reason "worker_failed"). SHELL: it starts the worker. Logged
    # by key.
    body = _json_body()
    try:
        data = WebOps.preview_archive_titles(job_id, body.get("template"))
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data=data)


@api_v1.route("/archive/jobs/<job_id>/thumbs:generate", methods=["POST"])
@_no_store_answers
@write_op("archive.thumbs.generate")
def archive_thumbs_generate(job_id):
    # Draws the job's confirmed sets' thumbnails (those with a result) one at
    # a time into <job>/thumbs/<no>.png, with the match thumbnail's settings
    # and the background archive.thumbnail_background says (ADR-006 A6;
    # the thumbnails of the sets not drawn again and the copies beside the
    # clips are removed first) -> {"job"} (its "thumbs" running; the page
    # follows it, and shows the "files" still drawn as reviewed). 400 when no
    # confirmed set has a result; 409 while thumbnails are drawn, its
    # analysis runs or it is not done; 503 headless (no renderer) or while
    # the app closes.
    try:
        job = WebOps.generate_archive_thumbs(job_id)
    except archive.ArchiveError as error:
        raise _archive_refused(error)
    return ok(data={"job": job})


@api_v1.route("/archive/jobs/<job_id>/thumbs/<no>")
@_no_store_answers
@api_handler
def get_archive_thumb(job_id, no):
    # Set `no`'s thumbnail (a PNG in the job's thumbs/, ADR-006 A6). 404 when
    # there is none (not drawn, the job's analysis runs); 409 when it cannot
    # be opened.
    try:
        return _archive_file(WebOps.get_archive_thumb(job_id, no),
                             archive.THUMB_MISSING)
    except archive.ArchiveError as error:
        raise _archive_refused(error)


# ── The archive clipper's worker (ADR-006 A7) ──
# Its install and update from Autona-releases (core's
# ArchiveWorkerInstaller): the read is WebAccess.THIS_PC, the install and
# its cancel WebAccess.SHELL (they download and replace a program in
# Autona's folder: the shared view's alone), as the routes above. Headless
# the read answers (no shell operation) and the install and its cancel are
# 403 (SHELL: no shared view). A refusal answers core's Japanese message as
# error.message and its code as error.reason.

# Core's refusal codes -> (code, status).
_WORKER_REFUSALS = {
    workerInstall.INVALID: (INVALID_ARGUMENT, 400),
    workerInstall.BUSY: (CONFLICT, 409),
    workerInstall.NO_RELEASE: (NOT_READY, 409),
    workerInstall.CHANGED: (CONFLICT, 409),
    workerInstall.NOT_RUNNING: (CONFLICT, 409),
    workerInstall.INSTALLED: (CONFLICT, 409),
    workerInstall.STOPPING: (UNAVAILABLE, 503),
}


def _worker_refused(error):
    code, status = _WORKER_REFUSALS.get(error.code, (INTERNAL, 500))
    return ApiError(code, error.message, status, reason=error.code)


@api_v1.route("/archive/worker")
@_no_store_answers
@api_handler
def get_archive_worker():
    # {"installed": {"available", "version"} of the status's last probe
    # (null before one), "env_command": AUTONA_VODSPLIT_CMD is set (the
    # installed folder is not the one used), "latest": {"version", "size",
    # "published_at"} or null (none usable found / not checked yet),
    # "check": {"status": "idle" / "checking" / "done" / "error", "error",
    # "message", "checked_at"}, "update_available", "job": the install's
    # {"revision", "status": "idle" / "running" / "done" / "error" /
    # "cancelled", "stage": "download" / "verify" / "extract" / "probe" /
    # "swap" / null, "done", "total", "version", "error", "message"}}. The
    # releases are read in the background (at most every 10 minutes, a
    # failure again after 30 s; with `?refresh=true` -- the page's "check
    # again" -- at most every 3 s): the page polls while "check" is
    # "checking".
    refresh = _truthy(request.args.get("refresh", ""))
    return ok(data=WebOps.get_archive_worker(refresh=refresh))


@api_v1.route("/archive/worker:install", methods=["POST"])
@_no_store_answers
@write_op("archive.worker.install")
def archive_worker_install():
    # {"version": the latest's version the page shows} -> 202 {"job"}: the
    # download, its size and SHA-256, the unpacking, the new worker's
    # version and the swap run in the background (GET /archive/worker
    # follows them). 400 without a version; 409 busy (an install runs, a
    # job's analysis or export runs, or the worker is being replaced),
    # installed (that version is in the folder), no_release (none known:
    # the check has not found one) or changed (the latest is another
    # version now); 503 while Autona closes. A probe or a titles' preview
    # running when the download is done is waited for (up to 10 s); one
    # still running then, or a job started meanwhile, ends the install as
    # error "busy" (GET /archive/worker).
    body = _json_body()
    try:
        job = WebOps.install_archive_worker(body.get("version"))
    except workerInstall.InstallerError as error:
        raise _worker_refused(error)
    return ok(data={"job": job}, status=202)


@api_v1.route("/archive/worker:cancel", methods=["POST"])
@_no_store_answers
@write_op("archive.worker.cancel")
def archive_worker_cancel():
    # {"revision": the install's} -> {"job"} (still running until its next
    # step: GET /archive/worker tells when it has stopped; the swap itself
    # is not stopped). 400 without a revision; 409 when it is not running.
    body = _json_body()
    revision = body.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) \
            or revision < 1:
        raise ApiError(INVALID_ARGUMENT,
                       "revision must be the install's revision", 400)
    try:
        job = WebOps.cancel_archive_worker_install(revision)
    except workerInstall.InstallerError as error:
        raise _worker_refused(error)
    return ok(data={"job": job})
