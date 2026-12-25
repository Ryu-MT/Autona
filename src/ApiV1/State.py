"""The whole state, the server's health, and what the app is busy with."""

import os

from ..core.StateManager import StateManager
from ..core.Actions import AutonaActions
from ..core.StatusService import StatusService
from ..AutonaTournamentDataProvider import AutonaTournamentDataProvider
from .. import AutonaWebOperations as WebOps
from .Base import _app_version, api_handler, api_v1, ok


@api_v1.route("/state")
@api_handler
def state():
    full = WebOps.program_state()  # {'state','revision','delta_index'}
    return ok(data=full.get("state"), revision=full.get("revision"))


@api_v1.route("/health")
@api_handler
def health():
    from ..AutonaWebServer import WebServer
    provider = AutonaTournamentDataProvider.instance.GetProvider()
    game = StateManager.Get("game") or {}
    current_game = game.get("codename") if isinstance(game, dict) else None
    # Same resolver the hotkeys and the window use, rather than a third copy
    # of the format->board table: it also carries the legacy
    # `scoreboard.team_mode` fallback, so a settings file predating
    # `battle_format` no longer reports activeBoard 1 while the window shows
    # the team board (headless core Step 3).
    active_board = AutonaActions.instance.ActiveBoard()
    try:
        out_mtime = int(os.path.getmtime("./out/program_state.json"))
    except OSError:
        out_mtime = None
    data = {
        "status": "ok",
        "version": _app_version(),
        "revision": StateManager.revision,
        "currentGame": current_game,
        "activeBoard": active_board,
        "tournamentLoaded": provider is not None,
        "outLastWriteUnix": out_mtime,
        # The read-only listener the pages' layout previews load from
        # (ADR-005 S-final SF-8a); null when there is none -- the pages then
        # show no preview, never one on this origin.
        "previewPort": WebServer.PreviewPort(),
    }
    return ok(data=data, revision=StateManager.revision)


@api_v1.route("/status")
@api_handler
def get_status():
    # What the app is busy with (ADR-005 S-final SF-2; the desktop footer's
    # source): {"revision": n, "jobs": [{"id", "code", "args", "done",
    # "total"}, ...]}, the last job the one shown. Words are codes the
    # reader translates (core's StatusService.CODES). Its own revision, not
    # the state's: none on the envelope. Socket.IO's `status` carries the
    # same on every change.
    return ok(data=StatusService.Snapshot())
