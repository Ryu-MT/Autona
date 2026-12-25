"""External Control API (`/api/v1/`).

A thin, structured HTTP namespace added to the existing Flask + SocketIO
server (ADR-001 D3). Every handler delegates to the operations the legacy
routes use, so state logic is never duplicated: ``AutonaWebOperations``,
the same in both shells (ADR-005 S3c; every operation since S3e-9 -- none
of the two shell operations, which only the desktop registers, is a v1
one). Existing routes (``/score``, ``/scoreboard<N>-...``) and Socket.IO
events are left untouched.

Spec (source of truth): ``docs/architecture/external-control-api.md``.

The routes are in ``src/ApiV1``, one module per subject. Importing this one
registers them all on the blueprint, ``api_v1``; a new module goes on the
list below.
"""

from .ApiV1 import (  # noqa: F401 -- each registers its routes
    Archive, Assets, Boards, Catalogs, Colors, Commentary, Guides, Layouts,
    Players, Result, Settings, State, Stream, Telop, Thumbnail, Top8,
    Tournament)
from .ApiV1.Base import api_v1

# No initialization step: WebServer.__init__ registers the blueprint and
# nothing else. The handlers call AutonaWebOperations, which the shell has
# filled in before the server starts (bootstrap_gui() / src/headless.py),
# and every heavy op releases its in-progress flag itself (_HeavyOpGuard).
# init_api_v1(actions) -- the desktop's actions object and the 409
# NOT_READY "API not initialized" it answered before it was bound -- went
# with that object in ADR-005 S3e-9: no route used it since S3e-7, and no
# request could reach the blueprint before it was bound.

__all__ = ["api_v1"]
