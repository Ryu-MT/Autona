"""The desktop's telop window (src/AutonaTelopWindow.py): a second page beside
the main window.

What has to hold: it never leaves its page, opens no window and is granted
nothing; its requests carry no shell's secret; it keeps its place and size
when the operator closes it and when the app does; a load that failed for
good offers to load again. On a real QWebEngineView, as
tests/test_web_panel_host.py, whose local server serves it (and which has how
the shared view opens it).
"""
import ast
import json
import logging
from types import SimpleNamespace

import pytest
from qtpy.QtCore import (
    QByteArray, QCoreApplication, QEvent, QPoint, QSettings, Qt, QUrl)
from qtpy.QtGui import QGuiApplication
from qtpy.QtTest import QTest
from qtpy.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from qtpy.QtWebEngineWidgets import QWebEngineView
from qtpy.QtWidgets import QApplication, QMainWindow, QPushButton

from src import AutonaTelopWindow as WindowModule
from src import AutonaWebPageLifecycle as WPL
from src.AutonaWindowState import TELOP_GEOMETRY_KEY
from tests import test_web_panel_host as hosts
from tests.test_web_panel_host import (  # noqa: F401
    buildHost, panelServer, refusedPort)

PATH = "/web/telop?window=1&desktop=1&lng=ja"


@pytest.fixture
def telop(buildHost, tmp_path):  # noqa: F811
    """build(main=, settings=) -> the window; ``.settings`` an .ini file's."""
    rig = buildHost()   # the server, its port and the readiness
    built = []

    def build(main=None, settings=None):
        window = WindowModule.AutonaTelopWindow(
            QWebEngineView(), settings or build.settings, main)
        built.append(window)
        window.show()
        return window

    build.rig = rig
    build.settings = QSettings(str(tmp_path / "qt.ini"),
                               QSettings.Format.IniFormat)
    yield build
    for window in built:
        _close(window)


def _close(window):
    try:
        window.close()
        # WA_DeleteOnClose's: delivered on request at loop level 0.
        QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)
    except RuntimeError:
        pass    # already deleted


def _loaded(window):
    assert hosts._waitUntil(lambda: window._loaded), "the page did not load"
    return window.view.page()


HOME = QUrl("http://127.0.0.1:5107" + PATH)


@pytest.mark.parametrize("url, expected", [
    (HOME.toString(), True),
    (HOME.toString() + "#x", True),
    ("http://127.0.0.1:5107/web/telop?window=1", False),
    ("http://127.0.0.1:5107/web/telop", False),
    # The Designer, on any /web path.
    (HOME.toString() + "&view=designer", False),
    ("http://127.0.0.1:5107/web/app/telop?window=1&desktop=1&lng=ja", False),
    ("http://127.0.0.1:5107/web/board?window=1&desktop=1&lng=ja", False),
    ("http://127.0.0.1:5107/layout/telop/index.html", False),
    ("http://127.0.0.1:5108" + PATH, False),
    ("http://localhost:5107" + PATH, False),
    ("https://127.0.0.1:5107" + PATH, False),
    ("http://me@127.0.0.1:5107" + PATH, False),
    ("about:blank", False),
    ("file:///etc/hosts", False),
    ("", False),
])
def test_only_its_own_page_is_its_page(url, expected):
    assert WindowModule.IsTelopPage(QUrl(url), HOME) is expected


def test_a_server_on_the_default_port_is_its_page_too():
    # Chromium leaves the default port out of a URL.
    assert WindowModule.IsTelopPage(QUrl("http://127.0.0.1" + PATH),
                                    QUrl("http://127.0.0.1:80" + PATH))


def test_the_page_opens_without_the_shells_secret(telop):
    page = _loaded(telop())

    assert telop.rig.requests == [PATH]
    assert hosts._pageJs(
        page, "(fetch('/api/v1/telop'), 1)") == 1
    hosts._waitSeen("/api/v1/telop")
    assert [seen.shell for seen in hosts._records("/api/v1/telop")] == [None]


def test_the_page_never_leaves_nor_loses_what_is_typed(telop, caplog):
    window = telop()
    page = _loaded(window)
    document = hosts._pageJs(page, "window.__loadId")

    for url in ("/web/board?desktop=1", "/web/telop", "/layout/telop/index.html",
                "http://example.test/", PATH + "&view=designer"):
        with caplog.at_level(logging.WARNING, logger=WindowModule.__name__):
            caplog.clear()
            hosts._pageJs(page, f"void (location.href = {json.dumps(url)})")
            assert hosts._waitUntil(
                lambda: "refused to leave its page" in caplog.text), url
    # Nor does a frame of it go anywhere.
    hosts._pageJs(page, "(function(){var f=document.createElement('iframe');"
                        "f.src='/web/board';document.body.appendChild(f);})()")
    hosts._waitUntil(lambda: False, timeout=0.5)

    assert telop.rig.requests == [PATH]
    assert hosts._pageJs(page, "window.__loadId") == document
    # Qt reports each as a failed load: not taken for one.
    assert window.view.isVisible()
    assert not window._failure.isVisible()


def test_the_page_opens_no_window_even_in_a_click(telop, monkeypatch):
    # Neither one of its own nor one of the default browser's.
    from qtpy.QtGui import QDesktopServices

    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl",
                        lambda url: opened.append(url))
    window = telop()
    page = _loaded(window)
    before = len(QApplication.topLevelWidgets())
    hosts._pageJs(page, "window.__clicks = 0, window.addEventListener('click',"
                        " function () { window.__clicks += 1; window.__popup ="
                        " window.open('/web/telop?window=1', 'autona-telop',"
                        " 'popup'); }), 0")

    def clicked():
        QTest.mouseClick(window.view.focusProxy(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, QPoint(50, 50))
        return hosts._waitUntil(
            lambda: hosts._pageJs(page, "window.__clicks") > 0, timeout=0.5)
    assert hosts._waitUntil(clicked), "the page saw no click"
    assert hosts._waitUntil(lambda: hosts._pageJs(
        page, "!window.__popup || window.__popup.closed"))

    assert len(QApplication.topLevelWidgets()) == before
    assert telop.rig.requests == [PATH]
    assert opened == []


def test_every_permission_is_refused(telop):
    window = telop()
    page = _loaded(window)
    answers = []
    for kind in ("ClipboardReadWrite", "MediaAudioCapture", "Notifications"):
        page._DenyPermission(SimpleNamespace(
            permissionType=lambda kind=kind: SimpleNamespace(name=kind),
            deny=lambda kind=kind: answers.append(kind)))
    assert answers == ["ClipboardReadWrite", "MediaAudioCapture",
                       "Notifications"]

    # The engine's own request, in a click.
    assert hosts._clickRunning(
        window.view, "navigator.clipboard.readText()") == "NotAllowedError"
    W = QWebEngineSettings.WebAttribute
    for attribute in (W.JavascriptCanOpenWindows,
                      W.JavascriptCanAccessClipboard, W.JavascriptCanPaste):
        assert not page.settings().testAttribute(attribute)


def test_escape_does_not_close_it(telop):
    window = telop()
    _loaded(window)
    QTest.keyClick(window, Qt.Key.Key_Escape)
    QTest.keyClick(window.view.focusProxy(), Qt.Key.Key_Escape)
    hosts._waitUntil(lambda: False, timeout=0.2)
    assert window.isVisible()


# ── its place and size ───────────────────────────────────────────────────

def test_the_first_time_it_is_at_the_right_edge_of_the_main_windows_screen(
        telop):
    main = QMainWindow()
    try:
        window = telop(main)
        area = main.screen().availableGeometry()
        frame = window.frameGeometry()
        assert window.width() == min(460, area.width())
        assert window.minimumWidth() == 360
        assert area.contains(frame)
        assert area.right() - frame.right() <= WindowModule.SCREEN_MARGIN
        assert window.parent() is main
        assert window.windowTitle().endswith(" - Autona")
    finally:
        _close(main)


def _placed(window):
    window.resize(400, 500)
    window.move(70, 40)
    hosts._waitUntil(lambda: False, timeout=0.05)
    return window.geometry()


def test_its_place_is_kept_when_the_operator_closes_it(telop, monkeypatch):
    monkeypatch.setattr(WindowModule, "SAVE_DELAY_MS", 60_000)
    window = telop()
    geometry = _placed(window)
    assert not telop.settings.contains(TELOP_GEOMETRY_KEY)
    window.close()

    # As the next launch reads it.
    settings = QSettings(telop.settings.fileName(), QSettings.Format.IniFormat)
    assert settings.allKeys() == ["telopWindowGeometry"]
    assert telop(settings=settings).geometry() == geometry


def test_its_place_is_kept_without_a_close(telop, monkeypatch):
    # The app ended with no closeEvent: an update, a crash.
    monkeypatch.setattr(WindowModule, "SAVE_DELAY_MS", 20)
    window = telop()
    geometry = _placed(window)
    assert hosts._waitUntil(lambda: not window._saveTimer.isActive())
    assert telop().geometry() == geometry


@pytest.mark.parametrize("bad", ["x", 5, QByteArray(b"x")])
def test_a_place_that_cannot_be_read_is_the_first_times(telop, bad):
    telop.settings.setValue(TELOP_GEOMETRY_KEY, bad)
    assert telop().width() == min(
        460, QGuiApplication.primaryScreen().availableGeometry().width())


def test_its_place_is_kept_when_the_app_closes(telop, monkeypatch, tmp_path):
    """The Window's real closeEvent (read out of src/Autona.py, which cannot
    be imported: pitfalls #1), which ends in app.quit()."""
    from loguru import logger

    from src import AutonaWindowState
    from src.core import (
        ArchiveJobService, MatchLogService, PluginHooks, PluginJobs,
        PluginListing, PluginRunner, TelopComments)

    for module, name in (
            (PluginHooks, "PluginHooks"), (PluginListing, "PluginListing"),
            (ArchiveJobService, "ArchiveJobService"),
            (PluginJobs, "PluginJobs"), (PluginRunner, "PluginRunner"),
            (MatchLogService, "MatchLogService"),
            (TelopComments, "TelopComments")):
        monkeypatch.setattr(getattr(module, name), "instance", None)
    steps = []
    others = set(QApplication.allWindows())     # not this test's
    cls = ast.parse("class Window(QMainWindow):\n    pass\n").body[0]
    cls.body = [hosts._windowMethod("closeEvent")]
    namespace = {
        "__package__": "src", "QMainWindow": QMainWindow, "logger": logger,
        "window_state": AutonaWindowState, "os": __import__("os"),
        "AutonaResolve": lambda path: str(tmp_path / "none" / path),
        "TaskExecutor": SimpleNamespace(instance=None),
        "AutonaCrashLog": SimpleNamespace(
            arm_exit_watchdog=lambda *args: None), "crashlog": None,
        "QApplication": SimpleNamespace(
            allWindows=lambda: [window for window in QApplication.allWindows()
                                if window not in others],
            instance=lambda: SimpleNamespace(quit=lambda: steps.append(
                telop.settings.contains(TELOP_GEOMETRY_KEY))))}
    exec(compile(ast.fix_missing_locations(ast.Module(
        body=[cls], type_ignores=[])), "src/Autona.py", "exec"), namespace)
    main = namespace["Window"]()
    main.qtSettings = telop.settings
    main.webserver = None
    main._panelToRemember = "board"
    main._webPanelHost = SimpleNamespace(NavCollapsed=lambda: False)
    main.show()
    try:
        window = telop(main)
        geometry = _placed(window)

        main.close()

        # Saved, and the window closed, before the app is told to quit.
        assert steps == [True]
        assert not window.isVisible()
    finally:
        _close(main)
    settings = QSettings(telop.settings.fileName(), QSettings.Format.IniFormat)
    assert telop(settings=settings).geometry() == geometry


# ── a load that failed for good ──────────────────────────────────────────

def test_a_failed_load_offers_to_load_again(
        telop, monkeypatch, refusedPort):  # noqa: F811
    monkeypatch.setattr(WPL.LocalPageLoader, "LOAD_RETRY_MS", 20)
    telop.rig.usePort(refusedPort)
    window = telop()
    assert hosts._waitUntil(window._failure.isVisible)
    assert not window.view.isVisible()
    assert telop.rig.requests == []

    telop.rig.usePort(telop.rig.servingPort)
    button = window._failure.findChild(QPushButton, "telopRetry")
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)

    assert hosts._waitUntil(window.view.isVisible)
    assert not window._failure.isVisible()
    assert telop.rig.requests == [PATH]
    assert window.view.page().lifecycleState() == \
        QWebEnginePage.LifecycleState.Active


def test_a_renderer_that_ended_offers_to_load_again(telop):
    window = telop()
    _loaded(window)
    Status = QWebEnginePage.RenderProcessTerminationStatus

    window.view.renderProcessTerminated.emit(Status.NormalTerminationStatus, 0)
    assert not window._failure.isVisible()
    window.view.renderProcessTerminated.emit(Status.CrashedTerminationStatus, 1)
    assert window._failure.isVisible()
    assert not window.view.isVisible()

    QTest.mouseClick(window._failure.findChild(QPushButton, "telopRetry"),
                     Qt.MouseButton.LeftButton)
    assert hosts._waitUntil(window.view.isVisible)
    assert telop.rig.requests == [PATH, PATH]
