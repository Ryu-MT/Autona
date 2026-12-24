"""The telop's window of the desktop: the Telop page alone, to keep beside
the main window (the scoreboard's page stays in view).

A native window because the shared view shows one page at a time; the page in
it is the Web UI's own, /web/telop?window=1 (web/src/TelopPage). Opened by
the page's button through the shared view (AutonaWebPanelHost._OpenTelop),
one at most, on the main window: in front of it and closed with it.

It is not the shared view: no shell's secret (WebAccess.SHELL_HEADER) goes
with its requests, no permission is granted, it opens no window and never
leaves its page (_TelopPage). It writes as any page on this PC does.

Importing it creates nothing.
"""

import logging
from urllib.parse import urlencode

from qtpy.QtCore import QByteArray, QCoreApplication, Qt, QTimer, QUrl
from qtpy.QtGui import QColor
from qtpy.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from qtpy.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from . import ui_constants as UI
from .AutonaWebPageLifecycle import LocalPageLoader, LocalUrl
from .AutonaWindowState import TELOP_GEOMETRY_KEY
from .Helpers.AutonaLocaleHelper import AutonaLocaleHelper

logger = logging.getLogger(__name__)

MINIMUM_SIZE = (360, 400)
# The first time: this size, at the right edge of the main window's screen.
# Within the margin, for the frame, whose size is not known before the show.
DEFAULT_SIZE = (460, 900)
SCREEN_MARGIN = 16
FRAME_HEIGHT = 48
# The place is saved this long after the last move or resize.
SAVE_DELAY_MS = 500


def TelopPath():
    """The path + query of the page the window shows."""
    return "/web/telop?" + urlencode({
        "window": "1", "desktop": "1",
        "lng": AutonaLocaleHelper.programLocale})


def IsTelopPage(url, home):
    """Whether ``url`` is the page at ``home`` (QUrls): scheme, host, port,
    path and query alike, no userinfo. The query too: on any /web path,
    view=designer shows the Designer instead."""
    encoded = QUrl.ComponentFormattingOption.FullyEncoded
    return (url.isValid() and not url.userInfo()
            and url.scheme() == home.scheme() and url.host() == home.host()
            # Chromium leaves http's default port out.
            and url.port(80) == home.port(80)
            and url.path(encoded) == home.path(encoded)
            and url.query(encoded) == home.query(encoded))


class _TelopPage(QWebEnginePage):
    """The window's page: IsTelopPage and nothing else. Every other
    navigation (a link dropped on the view; a frame's: the page has none) is
    refused, and so is every permission. A new window is never made: nothing
    takes newWindowRequested.

    ``refusedLast``: Qt reports a refused navigation as a failed load
    although the document stays (as AutonaWebPanelHost._PanelPage)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.refusedLast = False
        self.permissionRequested.connect(self._DenyPermission)
        self.setBackgroundColor(QColor(UI.palette()["canvas"]))
        W = QWebEngineSettings.WebAttribute
        for attribute in (W.JavascriptCanOpenWindows,
                          W.JavascriptCanAccessClipboard, W.JavascriptCanPaste):
            self.settings().setAttribute(attribute, False)
        # Qt would hand a link of an unknown scheme to the operating system.
        self.settings().setUnknownUrlSchemePolicy(
            QWebEngineSettings.UnknownUrlSchemePolicy.DisallowUnknownUrlSchemes)

    def _DenyPermission(self, permission):
        logger.warning("The telop window refused %s",
                       permission.permissionType().name)
        permission.deny()

    def acceptNavigationRequest(self, url, navigationType, isMainFrame):
        accepted = isMainFrame and IsTelopPage(url, QUrl(LocalUrl(TelopPath())))
        if isMainFrame:
            self.refusedLast = not accepted
        if not accepted:
            logger.warning("The telop window refused to leave its page for "
                           "%s://%s", url.scheme(), url.host())
        return accepted


class AutonaTelopWindow(QWidget):
    """The window. A QWidget, not a QDialog: Esc in a field must not close
    it.

    ``view`` is the QWebEngineView to fill it with (the shared view's class,
    for its editing menu; handed in, as that module imports this one);
    ``settings`` the main window's QSettings, where its place and size are
    kept (None: not kept); ``parent`` the main window."""

    def __init__(self, view, settings=None, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(
            f"{QCoreApplication.translate('webpanel', 'Telop')} - Autona")
        self.setMinimumSize(*MINIMUM_SIZE)
        self._settings = settings
        # Not only on close: an update ends the app without closing its
        # windows (AutonaUpdater), as a crash does.
        self._saveTimer = QTimer(self)
        self._saveTimer.setSingleShot(True)
        self._saveTimer.setInterval(SAVE_DELAY_MS)
        self._saveTimer.timeout.connect(self._SaveGeometry)
        self._RestoreGeometry()

        self._loaded = False
        self._failure = self._BuildFailure()
        self._failure.hide()
        self.view = view
        view.setPage(_TelopPage(view))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(view)
        layout.addWidget(self._failure)
        self._loader = LocalPageLoader(view, self)
        self._loader.finished.connect(self._OnLoadFinished)
        view.renderProcessTerminated.connect(self._OnRendererGone)
        self._loader.load(TelopPath())

    def _RestoreGeometry(self):
        saved = (None if self._settings is None
                 else self._settings.value(TELOP_GEOMETRY_KEY))
        # Qt brings one saved on a screen gone since back onto a screen.
        if isinstance(saved, QByteArray) and self.restoreGeometry(saved):
            return
        screen = (self.parentWidget() or self).screen()
        area = screen.availableGeometry()
        width = min(DEFAULT_SIZE[0], area.width())
        self.resize(width, min(DEFAULT_SIZE[1], area.height() - FRAME_HEIGHT))
        self.move(max(area.x(),
                      area.x() + area.width() - width - SCREEN_MARGIN),
                  area.y())

    def _SaveGeometry(self):
        if self._settings is not None:
            self._settings.setValue(TELOP_GEOMETRY_KEY, self.saveGeometry())
            self._settings.sync()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._saveTimer.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._saveTimer.start()

    def closeEvent(self, event):
        # The operator's close and the app's alike: Window.closeEvent closes
        # every other window, which comes here.
        self._saveTimer.stop()
        self._SaveGeometry()
        super().closeEvent(event)

    # ── a load that failed for good ──────────────────────────────────────

    def _BuildFailure(self):
        # The shared view's words (AutonaWebPanelHost.ShowLoadFailure).
        failure = QWidget(self)
        failure.setObjectName("telopLoadFailure")
        layout = QVBoxLayout(failure)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.addStretch(1)
        label = QLabel(
            "%s\n\n%s" % (
                QCoreApplication.translate(
                    "webpanel", "The page could not be loaded"),
                QCoreApplication.translate(
                    "webpanel",
                    "Autona's web server did not answer. Try again, or "
                    "restart Autona if this keeps happening.")),
            failure)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)
        button = QPushButton(
            QCoreApplication.translate("webpanel", "Retry"), failure)
        button.setObjectName("telopRetry")
        button.clicked.connect(self._Retry)
        layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        return failure

    def _Retry(self):
        if not self._loader.IsLoading():
            self._loader.load(TelopPath())

    def _OnLoadFinished(self, ok):
        if not ok and self._loaded and self.view.page().refusedLast:
            # A navigation refused: the page is still there, with what is
            # typed in it.
            return
        if not ok:
            logger.warning("The telop window's page failed to load")
        self._ShowPage(ok)

    def _OnRendererGone(self, status, code):
        # Chromium's process of the page ended by itself: nothing is drawn
        # any more, and Retry loads the page in a new one.
        if status != QWebEnginePage.RenderProcessTerminationStatus.NormalTerminationStatus:
            logger.warning("The telop window's renderer ended (%s, %s)",
                           status.name, code)
            self._ShowPage(False)

    def _ShowPage(self, ok):
        self._loaded = ok
        self.view.setVisible(ok)
        self._failure.setVisible(not ok)
