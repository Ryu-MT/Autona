"""大会情報 (ADR-005 S4g): the tournament, its media, its sets, the Hivee key and
the analysis."""

import traceback

from flask import request
from loguru import logger

from ..core import AnalysisService as analysis
from ..core import StateSchema as schema
from ..core import ImageImport
from ..core import SetSelectionService as selection
from ..core import Top8Service
from ..core import TournamentMediaService as tournamentMedia
from ..core import TournamentService as tournaments
from ..core.TournamentInfoService import TournamentInfoService
from ..AutonaTournamentDataProvider import AutonaTournamentDataProvider
from ..Helpers import AutonaQtHelper
from .. import AutonaWebOperations as WebOps
from .Base import (
    ApiError, CONFLICT, INTERNAL, INVALID_ARGUMENT, NOT_FOUND, NOT_READY,
    UPSTREAM_TIMEOUT, _heavy, _is_follow_value, _json_body, api_handler,
    api_v1, current_revision, ok, write_op)
from .Images import _ORG_IMAGE_MAX_BODY, _org_image_bytes


@api_v1.route("/sets")
@api_handler
def get_sets():
    # `get_sets` issues a synchronous start.gg call (GetMatches) that can hang
    # or raise (pitfalls #11); provider-null is already guarded to [].
    want_finished = request.args.get("finished") or request.args.get("getFinished")
    args = {}
    if want_finished is not None and str(want_finished).lower() not in ("0", "false", "no"):
        args = {"getFinished": True}
    try:
        return ok(data=WebOps.get_sets(args))
    except ApiError:
        raise
    except Exception:
        logger.error(traceback.format_exc())
        raise ApiError(UPSTREAM_TIMEOUT, "start.gg request failed", 504)


@api_v1.route("/sets/<setId>")
@api_handler
def get_match(setId):
    # A start.gg set id (a number) or a Hivee match id (a uuid).
    try:
        sid = WebOps.SetId(setId)
    except ValueError:
        raise ApiError(
            INVALID_ARGUMENT,
            "setId must be an integer or a Hivee match id", 400) from None
    provider = AutonaTournamentDataProvider.instance.GetProvider()
    if provider is None:
        raise ApiError(NOT_READY, "no tournament loaded", 409)
    try:
        return ok(data=WebOps.get_match(sid))
    except ApiError:
        raise
    except Exception:
        logger.error(traceback.format_exc())
        raise ApiError(UPSTREAM_TIMEOUT, "start.gg request failed", 504)


@api_v1.route("/tournament")
@api_handler
def get_tournament():
    # The tournament URL last set (settings.json's TOURNAMENT_URL), whether
    # a provider is there (`loaded`: also after a load that failed), and
    # how the newest set / clear is going -- status
    # idle | resolving | loading | loaded | error, its error (unresolved |
    # key_rejected | load_failed) and the revision every set / clear
    # advances: the state's tournamentInfo.url / load (ADR-005 S4g), which
    # the Setup page renders without asking here -- and `hiveeKey`, whether
    # a community API key is saved for the URL's Hivee site ({"origin",
    # "configured"}, null for a URL that is no Hivee one; never the key).
    return ok(data=WebOps.get_tournament(), revision=current_revision())


@api_v1.route("/analysis")
@api_handler
def get_analysis():
    # The tournament's match list (ADR-005 S4k; core's AnalysisService):
    # `status` is the state's analysis.status, `rows` the newest fetch's that
    # made them, with the `url` of their tournament -- none ("" and []) unless
    # that is the tournament loaded now. Each row is a structure (round and
    # its sort key, both sides' seed and name, score, upset, losersRun,
    # seedOver); the wording is the reader's. The rows are not in the state
    # (hundreds to over a thousand), so the Statistics page reads them here
    # whenever analysis.revision / status changes.
    return ok(data=WebOps.get_analysis(), revision=current_revision())


# The set selection's lists (ADR-005 S4v; core's SetSelectionService): what the
# Qt set and station windows show. Reading never fetches, as opening a window
# never does: `status` is the state's set_selection.{phases,sets,stations}.status
# and `rows` the newest fetch's that made them, with the `url` of their
# tournament and `fetchedAt` (unix seconds) -- none ("", null, []) unless that is
# the tournament loaded now. An idle list is one to ask for (the POSTs below).
# Tags and entrant names only, no real name, so READ like GET /sets; the wording
# of a row -- " (A, B)" for doubles, the search, the order -- is the reader's.
@api_v1.route("/tournament/phases")
@api_handler
def get_tournament_phases():
    # rows: {id, name, groups: [{id, name, bracketType}]}.
    return ok(data=WebOps.get_tournament_phases(),
              revision=current_revision())


@api_v1.route("/tournament/sets")
@api_handler
def get_tournament_sets():
    # rows: {id, stream, station, phase, pool, round, p1, p2: {name, members}}.
    # `query`: the {phase, finished} they were asked for, in one form: the
    # phase row's id, or "all".
    return ok(data=WebOps.get_tournament_sets(), revision=current_revision())


@api_v1.route("/tournament/stations")
@api_handler
def get_tournament_stations():
    # rows: {type: "station" | "stream", id, identifier, stream}: what
    # POST /scoreboards/{n}:follow takes.
    return ok(data=WebOps.get_tournament_stations(),
              revision=current_revision())


# ── The Setup page's cards ──
# The five fields and the tournament's icon / banner. The set / clear is with
# the heavy operations below; the colours are Colors.py's
# (/colors/tournament).
# The entrant count's maximum: room for any count start.gg reports, which
# the payload writes as it is (S4g review L7; the Qt tab's spin box stopped
# at 9999). The Setup page's field takes the same (ENTRANTS_MAX in
# web/src/EventPage/Cards.tsx, pinned equal).
TOURNAMENT_ENTRANTS_MAX = 999999


@api_v1.route("/tournament/info", methods=["PATCH"])
@write_op("tournament.info")
def tournament_info_update():
    # Some of {"tournamentName", "eventName", "address", "location": str,
    # "numEntrants": 0..999999, "startAtDate": "YYYY-MM-DD" (2000-01-01 to
    # 2999-12-31, ASCII digits), "displayTournamentName": str}:
    # tournamentInfo.* through TournamentInfoService, in one save cycle. The
    # date is published as tournamentInfo.startAt (the PC's short date, as
    # before) and startAtDate; it cannot be emptied (the Qt tab's date edit
    # could not either). A day this PC cannot make a time of is refused too,
    # with nothing written (S4g review L4). A payload loaded later replaces
    # them, as it did. displayTournamentName is the 表示大会名 of the SCORE
    # panel (ADR-005 S4u; not an EVENT field, so not in TOURNAMENT_INPUT_KEYS).
    # An edit of the tournament name carries into it only while it is empty or
    # still the previous tournament name (FollowDisplayName); selecting a
    # tournament again overwrites it whatever it is.
    body = _json_body()
    fields = schema.TOURNAMENT_INPUT_KEYS + (schema.TOURNAMENT_DISPLAY_NAME_KEY,)
    unknown = sorted(k for k in body if k not in fields)
    if unknown:
        raise ApiError(
            INVALID_ARGUMENT,
            f"unknown tournament field: {', '.join(unknown)}", 400)
    if not body:
        raise ApiError(
            INVALID_ARGUMENT, f"one of {', '.join(fields)} is required", 400)
    for key, value in body.items():
        if (key in schema.TOURNAMENT_TEXT_FIELDS
                or key == schema.TOURNAMENT_DISPLAY_NAME_KEY):
            if not isinstance(value, str):
                raise ApiError(
                    INVALID_ARGUMENT, f"{key} must be a string", 400)
        elif key in schema.TOURNAMENT_NUMBER_FIELDS:
            if (isinstance(value, bool) or not isinstance(value, int)
                    or not 0 <= value <= TOURNAMENT_ENTRANTS_MAX):
                raise ApiError(
                    INVALID_ARGUMENT,
                    f"{key} must be an integer from 0 to "
                    f"{TOURNAMENT_ENTRANTS_MAX}", 400)
        elif TournamentInfoService.ParseDate(value) is None:
            raise ApiError(
                INVALID_ARGUMENT,
                f"{key} must be a day, YYYY-MM-DD, from 2000-01-01 to "
                "2999-12-31", 400)
    if not WebOps.update_tournament_info(body):
        raise ApiError(
            INVALID_ARGUMENT,
            "startAtDate cannot be converted to a time on this PC", 400)
    return ok(revision=current_revision())


@api_v1.route("/tournament/media/<kind>", methods=["PUT"])
@write_op("tournament.media.import", log_keys_only=True,
          max_body=_ORG_IMAGE_MAX_BODY)
def tournament_media_import(kind):
    # The tournament's icon (layout/logo.png, scaled to 512) or banner
    # (user_data/tournament_banner.png, 1920), as PNG: its version published
    # (tournamentInfo.logoVersion / bannerVersion), which the previews and
    # the overlays follow. The upload as the stream org's (Stream.py).
    if kind not in tournamentMedia.MEDIA:
        raise ApiError(
            INVALID_ARGUMENT,
            f"unknown tournament media: {kind} (expected one of: "
            f"{', '.join(tournamentMedia.MEDIA)})",
            400,
        )
    data = _org_image_bytes(_json_body())
    result = WebOps.import_tournament_media(kind, data)
    if result == tournamentMedia.INVALID_IMAGE:
        # WEBP too (ImageImport.MEDIA_FORMATS): what Hivee serves.
        raise ApiError(
            INVALID_ARGUMENT,
            "the image could not be read (a PNG, JPEG, BMP or WEBP of up to "
            f"{ImageImport.MAX_PIXELS} pixels)",
            400,
        )
    if result == tournamentMedia.SAVE_FAILED:
        raise ApiError(
            INTERNAL,
            "the image could not be saved (is another app holding the "
            "file?)",
            500,
        )
    return ok(revision=current_revision())


@api_v1.route("/tournament/media", methods=["DELETE"])
@write_op("tournament.media.reset")
def tournament_media_reset():
    # Both back to Autona's own: the icon is Autona's icon again, the banner
    # is removed (its readers fall back to the bundled default banner).
    # Both versions published in one save cycle.
    if not WebOps.reset_tournament_media():
        raise ApiError(
            INTERNAL,
            "the tournament media could not be reset (is another app "
            "holding the file?)",
            500,
        )
    return ok(revision=current_revision())


@api_v1.route("/tournament/media/fetch", methods=["POST"])
@write_op("tournament.media.fetch")
def tournament_media_fetch():
    # The loaded tournament's icon and banner from start.gg, by a background
    # job (TournamentMediaService.FetchMedia): tournamentInfo.media says
    # "running" before this answers, and "done" or "error" (with why) once
    # it is over. One at a time: a fetch for this tournament running already
    # is 409; while another tournament's runs, this one is queued behind it
    # (202, "queued": true) and runs when that one ends.
    started = WebOps.fetch_tournament_media()
    if started == tournamentMedia.BUSY:
        raise ApiError(
            CONFLICT, "the tournament media are being fetched already", 409)
    if started == tournamentMedia.NO_TOURNAMENT:
        raise ApiError(NOT_READY, "no tournament loaded", 409)
    return ok(data={"accepted": True, "operation": "tournament.media.fetch",
                    "queued": started == tournamentMedia.QUEUED},
              revision=current_revision(), status=202)


# ── Heavy operations (202 + in-progress flag, spec §2.8 / §7.3) ──
@api_v1.route("/tournament", methods=["POST"])
@write_op("tournament.load")
def tournament_load():
    # {"url": str | null, "force": bool, "fetchMedia": bool}. A start.gg
    # event URL or, since ADR-005 S4g, an admin/brackets one (resolved to
    # its event by a background job), or a Hivee event's URL (an old overlay
    # URL too: its token is masked in the op log, _safe_params, and dropped
    # by the normalisation); empty (or null, or none) clears the
    # tournament; anything else is refused (S4g review L3: any false value
    # used to clear). The loaded URL again is not re-fetched unless
    # "force"; "fetchMedia" fetches the tournament's icon and banner once
    # it is loaded. Both default to false: what this route always did.
    #
    # How it goes is the state's tournamentInfo.load, published before this
    # answers (on this thread, S4g review M1): the 202's "loadRevision" is
    # the request's revision there (or a later request's, see
    # WebOps.set_tournament).
    body = _json_body()
    url = body.get("url")
    if url is None:
        url = ""
    if not isinstance(url, str) or (url and tournaments.UrlKind(url) is None):
        raise ApiError(
            INVALID_ARGUMENT,
            "url must be a start.gg tournament event URL, an admin "
            "brackets URL or a Hivee event URL", 400
        )
    flags = {}
    for name in ("force", "fetchMedia"):
        value = body.get(name, False)
        if not isinstance(value, bool):
            raise ApiError(
                INVALID_ARGUMENT, f"{name} must be true or false", 400)
        flags[name] = value
    if not _heavy.try_begin("tournament"):
        raise ApiError(CONFLICT, "tournament load already in progress", 409)

    try:
        # Handed to core's TournamentService (ADR-005 S4f), which publishes
        # the request's status here and normalizes, saves and loads the URL
        # on the GUI thread (the GUI executor; in place when this runs
        # there). An empty url clears the tournament (and forgets the
        # selected game, as it always did here).
        loadRevision = WebOps.set_tournament(url, **flags)
        # The flag is released by the GUI thread, after the apply queued
        # just ahead of it (the GUI executor runs what one thread hands it
        # in order): by then the provider switch is done (the start.gg
        # fetches it starts are async and reported over WS) -- or nothing
        # happened because that URL is already the loaded one. It used to
        # wait for tournament_changed, which that early return never emits,
        # so re-sending the loaded URL held the flag for the guard's full
        # TTL and every retry got 409.
        AutonaQtHelper.gui_executor(lambda: _heavy.end("tournament"))
    except Exception:
        _heavy.end("tournament")
        raise
    return ok(data={"accepted": True, "operation": "tournament.load",
                    "loadRevision": loadRevision},
              revision=current_revision(), status=202)


@api_v1.route("/tournament", methods=["DELETE"])
@write_op("tournament.clear")
def tournament_clear():
    # The tournament unloaded: its URL forgotten, the tournament info
    # emptied, and the selected game forgotten too (TournamentService.
    # ClearTournament, like every clear; ADR-005 S4g). Its idle status is
    # published here, before this answers (its revision: "loadRevision",
    # as POST's), and the clear runs on the GUI thread after whatever set
    # came before it. No in-progress flag: a clear is quick, and a later
    # one wins anyway.
    loadRevision = WebOps.clear_tournament()
    return ok(data={"accepted": True, "operation": "tournament.clear",
                    "loadRevision": loadRevision},
              revision=current_revision(), status=202)


def _hivee_key_write(operation, write):
    """A Hivee API key's save / removal (`write()`: TournamentService's
    answer), which loads the tournament again: under POST /tournament's
    in-progress flag (409 while a load is being handed over), released as
    that route releases it."""
    if not _heavy.try_begin("tournament"):
        raise ApiError(CONFLICT, "tournament load already in progress", 409)
    try:
        answer = write()
        if answer == tournaments.STARTED:
            # After the forced reload queued ahead of it (tournament_load).
            AutonaQtHelper.gui_executor(lambda: _heavy.end("tournament"))
        else:
            _heavy.end("tournament")
    except Exception:
        _heavy.end("tournament")
        raise
    return _hivee_key_answer(operation, answer)


def _hivee_key_answer(operation, answer):
    """The answer of a Hivee API key's save / removal: the tournament
    loaded again with it (202, its load's revision as POST /tournament's),
    or refused."""
    if answer == tournaments.NOT_HIVEE:
        raise ApiError(NOT_READY, "the tournament URL is not a Hivee event's",
                       409)
    if answer == tournaments.INVALID_KEY:
        raise ApiError(INVALID_ARGUMENT,
                       "key must be a Hivee community API key (hv_...)", 400)
    return ok(data={"accepted": True, "operation": operation,
                    "loadRevision": tournaments.TournamentService.Load()[
                        "revision"],
                    "hiveeKey": tournaments.TournamentService
                    .HiveeKeyStatus()},
              revision=current_revision(), status=202)


@api_v1.route("/tournament/hivee-key", methods=["PUT"])
@write_op("tournament.hivee_key.set", log_keys_only=True)
def tournament_hivee_key_set():
    # {"key": "hv_..."}: the community API key of the tournament URL's Hivee
    # site, saved for that origin only (sent to no other host; encrypted
    # for this Windows user, TournamentService) and never shown back -- the
    # op log has the body's keys only, whatever its shape (a bare string
    # too), GET /tournament says whether one is saved. The tournament is
    # loaded again with it (202 + loadRevision): its status says whether
    # Hivee took it (tournamentInfo.load: error key_rejected for a 401).
    # 409 NOT_READY when the tournament URL is no Hivee one, or
    # settings.json cannot be read; 409 CONFLICT while a load is being
    # handed over (POST /tournament's flag).
    key = _json_body().get("key")
    return _hivee_key_write("tournament.hivee_key.set",
                            lambda: WebOps.set_hivee_key(key))


@api_v1.route("/tournament/hivee-key", methods=["DELETE"])
@write_op("tournament.hivee_key.clear")
def tournament_hivee_key_clear():
    # The key of the tournament URL's Hivee site forgotten, and the
    # tournament loaded again without it (202 + loadRevision; 409s as PUT).
    return _hivee_key_write("tournament.hivee_key.clear",
                            WebOps.clear_hivee_key)


@api_v1.route("/bracket:refresh", methods=["POST"])
@write_op("bracket.refresh")
def bracket_refresh():
    # The Top 8 import is core's (Top8Service, ADR-005 S3e-8), so this works
    # in either shell. Its in-progress flag is the import's own, held until
    # the import is over (fetches, build and write, on the provider's
    # worker) and shared with every other way in -- the panel, the hotkey,
    # the legacy route. It used to be this route's, released as soon as the
    # panel had been asked to fetch.
    if AutonaTournamentDataProvider.instance.GetProvider() is None:
        raise ApiError(NOT_READY, "no tournament loaded", 409)
    started = WebOps.update_bracket()
    if started == Top8Service.BUSY:
        raise ApiError(CONFLICT, "bracket refresh already in progress", 409)
    if started == Top8Service.NO_TOURNAMENT:
        # Cleared between the check above and the start.
        raise ApiError(NOT_READY, "no tournament loaded", 409)
    return ok(data={"accepted": True, "operation": "bracket.refresh"}, status=202)


@api_v1.route("/analysis:refresh", methods=["POST"])
@write_op("analysis.refresh")
def analysis_refresh():
    # Fetch the loaded tournament's match list from start.gg (ADR-005 S4k;
    # core's AnalysisService, in either shell), by jobs in the background:
    # analysis says "running" at the next revision before this answers, and
    # "done" or "error" once it is over; the rows are GET /analysis's. One
    # at a time: while one runs, this is 409 and dropped (not queued).
    started = WebOps.refresh_analysis()
    if started == analysis.BUSY:
        raise ApiError(
            CONFLICT, "the match list is being fetched already", 409)
    if started == analysis.NO_TOURNAMENT:
        raise ApiError(NOT_READY, "no tournament loaded", 409)
    return ok(data={"accepted": True, "operation": "analysis.refresh"},
              revision=current_revision(), status=202)


def _selection_answer(started, operation):
    # What a set selection fetch answered (ADR-005 S4v), by jobs in the
    # background: the list says "running" at the next revision before this
    # answers, and "done" or "error" once it is over.
    if started == selection.BUSY:
        raise ApiError(CONFLICT, "this list is being fetched already", 409)
    if started == selection.NO_TOURNAMENT:
        raise ApiError(NOT_READY, "no tournament loaded", 409)
    return ok(data={"accepted": True, "operation": operation},
              revision=current_revision(), status=202)


@api_v1.route("/tournament/phases:refresh", methods=["POST"])
@write_op("tournament.phases.refresh")
def tournament_phases_refresh():
    return _selection_answer(WebOps.refresh_tournament_phases(),
                             "tournament.phases.refresh")


@api_v1.route("/tournament/stations:refresh", methods=["POST"])
@write_op("tournament.stations.refresh")
def tournament_stations_refresh():
    return _selection_answer(WebOps.refresh_tournament_stations(),
                             "tournament.stations.refresh")


@api_v1.route("/tournament/sets:refresh", methods=["POST"])
@write_op("tournament.sets.refresh")
def tournament_sets_refresh():
    # {"phase": a phase's id | "all" | null (default), "finished": bool
    # (default false)}. While the tournament's phases are known, null is 400
    # (a phase must be chosen; "all" is there for every phase) and an id they
    # do not have 404; with none known the whole event is fetched. The same
    # query while it runs is 409; another one replaces it, as the set window's
    # do (409 too while a stopped one's request is still out).
    body = _json_body()
    phase = body.get("phase")
    if phase is not None and not _is_follow_value(phase):
        raise ApiError(INVALID_ARGUMENT,
                       'phase must be a phase\'s id, "all" or null', 400)
    finished = body.get("finished", False)
    if not isinstance(finished, bool):
        raise ApiError(INVALID_ARGUMENT, "finished must be true or false", 400)
    if AutonaTournamentDataProvider.instance.GetProvider() is None:
        raise ApiError(NOT_READY, "no tournament loaded", 409)
    started = WebOps.refresh_tournament_sets(phase, finished)
    if started == selection.PHASE_REQUIRED:
        raise ApiError(
            INVALID_ARGUMENT, 'choose a phase, or "all" for every one', 400)
    if started == selection.UNKNOWN_PHASE:
        raise ApiError(NOT_FOUND, "the tournament has no such phase", 404)
    return _selection_answer(started, "tournament.sets.refresh")


@api_v1.route("/tournament/sets:cancel", methods=["POST"])
@write_op("tournament.sets.cancel")
def tournament_sets_cancel():
    # Stop the set list's fetch, as choosing a set in the window does: what it
    # still answers is dropped, the rows stay. {"cancelled": whether one ran}.
    return ok(data={"cancelled": WebOps.cancel_tournament_sets()},
              revision=current_revision())
