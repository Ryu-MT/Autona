"""Draw result layouts whose manifest says fitHeight (the picture as tall as
its content) on the app's platform, and say what size each picture is.

Run by tests/test_render_platform.py in a process of its own (the tests'
process is on Qt's offscreen platform): python <this> <project root>, in a
working directory of the caller's (a tmp one), which becomes the app's
directory: what the preview listener serves and the catalog lists. Copied
there (no links: a cleanup that goes wrong would delete the project's): the
shipped vertical_list, autona.js, the logo, the fonts, the default banner and
the mock characters; beside them layout/fit_board/, a contract 1 page as tall
as its config says (config.tall px of green on white), at [720, 1350] with
fitHeight. The startup is the app's (draw_contracts.py's).

Drawn: fit_board at 819, 5075 and 12000 px (past FIT_HEIGHT_MAX), then
vertical_list with 8 and with 64 players. Prints one JSON line: {"errors",
"sizes", "bottoms", "colours", "limit"} -- each picture's error, its (width,
height), the colour of its middle pixel four rows above its bottom, how many
colours its bottom 300 px have (a 20 px grid), and the tallest a picture is on
this screen (the renderer's _fit_height_max).
"""
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
APP = Path.cwd().resolve()
sys.path.insert(0, str(ROOT))
os.environ["QT_API"] = "pyside6"

for relative in ("layout/result_vertical_list", "assets/font/LINESeedJP",
                 "assets/thumbnail_base", "assets/mock_data/mock_asset"):
    shutil.copytree(ROOT / relative, APP / relative)
(APP / "layout" / "include").mkdir()
shutil.copy(ROOT / "layout" / "include" / "autona.js",
            APP / "layout" / "include" / "autona.js")
# layout/logo.png is the user's own (gitignored, absent on CI): a tracked
# image stands in for it.
shutil.copy(ROOT / "assets" / "icons" / "icon.png",
            APP / "layout" / "logo.png")

FIT_PAGE = """<!doctype html><html><body style="margin: 0; background: #fff">
<script>
function initResult(payload) {
  document.body.innerHTML = "";
  const block = document.createElement("div");
  block.style.height = payload.config.tall + "px";
  block.style.background = "linear-gradient(#000, #00ff00 98%)";
  document.body.appendChild(block);
  document.title = "RENDER_READY";
}
</script></body></html>
"""
fit = APP / "layout" / "fit_board"
fit.mkdir()
(fit / "index.html").write_text(FIT_PAGE, encoding="utf-8")
(fit / "settings.json").write_text(json.dumps({"autona": {
    "kind": "result", "contract": 1, "size": [720, 1350], "rows": "players",
    "entry": "index.html", "fitHeight": True}}), encoding="utf-8")

from qtpy.QtCore import QEventLoop, QTimer, Qt  # noqa: E402
from qtpy.QtWidgets import QApplication  # noqa: E402

QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
app = QApplication(sys.argv[:1])

import qdarktheme  # noqa: E402

from src import ui_constants as UI  # noqa: E402

qdarktheme.setup_theme("dark", custom_colors=UI.DARK_CUSTOM_COLORS,
                       additional_qss=UI.global_qss())

from werkzeug.serving import make_server  # noqa: E402

from src.AutonaWebServer import PreviewGate, WebServer, _build_web_app  # noqa: E402
from src.core import LayoutCatalog  # noqa: E402

LayoutCatalog.SetAppDirectory(lambda: str(APP))
webApp, _socketio = _build_web_app()
server = WebServer._MakeListener(make_server, "127.0.0.1", 0,
                                 PreviewGate(webApp))
threading.Thread(target=server.serve_forever, daemon=True).start()
WebServer._preview_port = server.server_port

from src.result.ResultPageRenderer import ResultPageRenderer  # noqa: E402
from tests.fixtures import draw_limits  # noqa: E402


def wait(predicate, timeout=draw_limits.WAIT_SECS):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not predicate():
        loop = QEventLoop()
        QTimer.singleShot(20, loop.quit)
        loop.exec()
    return predicate()


def character(number):
    return {"name": f"Fighter {number}", "en_name": f"Fighter {number}",
            "codename": f"fighter_{number}", "assets": {"full": {
                "asset": f"assets/mock_data/mock_asset/"
                         f"full_character_{number % 4}.svg"}}}


def player(rank):
    return {"rank": rank, "name": f"Player {rank}", "sponsor": "",
            "twitter": "", "country": {}, "character": character(rank),
            "characters": [character(rank)]}


def players(count):
    return dict(tournamentName="Sample Tournament", eventName="Top",
                startAt="2026/12/18", numEntrants=128, location="Online",
                rows="players", players=[player(rank)
                                         for rank in range(1, count + 1)])


CONFIG = {"main_icon_path": "./layout/logo.png",
          "background_path": "./assets/thumbnail_base/default_banner.png",
          "theme_color": "#1a1a2e", "accent_color": "#e94560"}
DRAWS = [("fit_board", {}, dict(CONFIG, tall=tall))
         for tall in (819, 5075, 12000)] + [
    ("vertical_list", players(count), CONFIG) for count in (8, 64)]

draw_limits.allow(ResultPageRenderer)
renderer = ResultPageRenderer()
answer = {"errors": [], "sizes": [], "bottoms": [], "colours": [],
          "limit": renderer._fit_height_max()}
for layout, data, config in DRAWS:
    got = []
    renderer.renderAsync(data, config, layout,
                         lambda pixmap, error: got.append((pixmap, error)))
    if not wait(lambda: got):
        answer["errors"].append("no answer")
        answer["sizes"].append(None)
        answer["bottoms"].append(None)
        answer["colours"].append(0)
        continue
    pixmap, error = got[0]
    answer["errors"].append(str(error))
    if pixmap is None:
        answer["sizes"].append(None)
        answer["bottoms"].append(None)
        answer["colours"].append(0)
        continue
    image = pixmap.toImage()
    answer["sizes"].append([image.width(), image.height()])
    answer["bottoms"].append(
        image.pixelColor(image.width() // 2, image.height() - 4).name())
    answer["colours"].append(len({
        image.pixelColor(x, y).name()
        for y in range(max(0, image.height() - 300), image.height(), 20)
        for x in range(0, image.width(), 20)}))
server.shutdown()
print("DRAWN " + json.dumps(answer), flush=True)
