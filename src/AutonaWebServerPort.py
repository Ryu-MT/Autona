"""Is another process on the web server's port? The desktop asks in a dialog
(check_webserver_port), the headless shell only logs it (log_webserver_port)."""

import os
import socket
import subprocess
import sys
import time

from loguru import logger
from qtpy.QtWidgets import QApplication, QMessageBox

# ── Port collision guard ─────────────────────────────────────────
# On Windows, two processes can bind the same TCP port simultaneously
# (no SO_EXCLUSIVEADDRUSE on Werkzeug's socket) and the OS then splits the
# incoming connections between them, so every other request reaches a
# process that is not serving the live state and the web UI appears blank.
# Self-collisions (a stale `python main.py` beside the exe) are prevented
# upstream now by the single-instance mutex in main.py (startup Step 1), so
# what is left to detect here is a *foreign* listener on our port. The check
# runs from Window._StartWebServer(), i.e. after the window is on screen
# (startup Step 4c) — not during startup as it originally did. The headless
# shell runs the same probe and only logs it (log_webserver_port).

def _port_is_free(port: int, host: str) -> bool:
    """True when we can bind `host:port` ourselves right now.

    This is the fast path of the guard below: one syscall pair instead of a
    ~100-300 ms synchronous `netstat` subprocess on every single launch.

    SO_REUSEADDR is deliberately NOT set — on Windows it lets a bind succeed
    while another process is already listening, i.e. it would report exactly
    the collision we are here to detect as "free".

    `host` must match the interface the server will actually listen on
    (0.0.0.0 vs 127.0.0.1), otherwise the probe tests a different binding.
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def _netstat_listeners(port: int) -> set:
    if sys.platform != 'win32':
        return set()
    own_pid = os.getpid()
    pids = set()
    try:
        out = subprocess.check_output(
            ['netstat', '-ano', '-p', 'TCP'],
            text=True, timeout=5,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except Exception as e:
        logger.warning(f"netstat failed during port-guard: {e}")
        return set()
    suffix = f':{port}'
    for line in out.splitlines():
        if 'LISTENING' not in line:
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        if not parts[1].endswith(suffix):
            continue
        try:
            pid = int(parts[-1])
        except ValueError:
            continue
        if pid != own_pid:
            pids.add(pid)
    return pids


def _process_name(pid: int) -> str:
    try:
        # Image Name is at a fixed column in non-localized default output,
        # so pick the token before the PID to stay locale-neutral.
        out = subprocess.check_output(
            ['tasklist', '/FO', 'CSV', '/NH'],
            timeout=5,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        for raw in out.splitlines():
            try:
                line = raw.decode('utf-8', errors='replace')
            except Exception:
                line = str(raw)
            fields = [f.strip().strip('"') for f in line.split(',')]
            if len(fields) >= 2:
                try:
                    if int(fields[1]) == pid:
                        return fields[0]
                except ValueError:
                    continue
    except Exception:
        pass
    return '(unknown)'


def check_webserver_port(port: int, parent=None, host: str = "127.0.0.1") -> bool:
    """Return True if the port is free (or was freed by killing stale procs).

    Shows a QMessageBox when another process is already listening so the user
    can choose to terminate it. Called on the GUI thread from the event loop
    (Window._StartWebServer), so the exec() below is an ordinary top-level
    modal and not a nested one (pitfalls #9).

    The common case (port free) costs a bind attempt; the netstat/tasklist
    subprocesses only run when something really holds the port. Since the
    single-instance guard removed self-collisions, that is now genuinely rare.

    NOTE: the return value is advisory — the only caller starts the server
    either way and surfaces a genuine bind failure through the server's
    start-failure callback. Answering "No" therefore does not stop the server: on Windows it
    can still bind the already-held port (Werkzeug sets SO_REUSEADDR), which
    is why the dialog asks the user to change the port and restart.
    """
    if _port_is_free(port, host):
        return True

    conflicts = _netstat_listeners(port)
    if not conflicts:
        # Bind failed but no other TCP listener owns the port (a socket in
        # TIME_WAIT, or a holder netstat can't attribute). There is nothing
        # to offer terminating — let the server start and report a real
        # bind error through its start-failure callback if it still can't
        # listen.
        logger.warning(
            f"Port {port} could not be bound but no listening process was found")
        return True

    details = ', '.join(f"{pid} ({_process_name(pid)})" for pid in sorted(conflicts))
    logger.warning(f"Port {port} already held by PIDs: {details}")

    text = (
        QApplication.translate(
            "portguard",
            "Port {port} is already in use by another process:\n\n{details}\n\n"
            "If this is a stale Autona instance, the Web UI will appear blank "
            "because Windows randomly routes connections to whichever process answers.\n\n"
            "Terminate the existing process(es) and continue?\n\n"
            "Alternatively, choose No, then change general.webserver_port "
            "in user_data/settings.json and restart Autona, or quit the "
            "application that is using the port.",
        )
        .replace("{port}", str(port))
        .replace("{details}", details)
    )
    title = QApplication.translate("portguard", "Port conflict")

    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(title)
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    # No is the default: killing the other process is destructive, and a
    # stray Enter here used to terminate a healthy instance holding live
    # tournament state.
    box.setDefaultButton(QMessageBox.StandardButton.No)
    if box.exec() != QMessageBox.StandardButton.Yes:
        return False

    for pid in conflicts:
        try:
            subprocess.run(
                ['taskkill', '/F', '/PID', str(pid)],
                timeout=5, check=False,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        except Exception as e:
            logger.error(f"taskkill {pid} failed: {e}")

    # Wait up to ~2s for the OS to release the port.
    for _ in range(10):
        time.sleep(0.2)
        if _port_is_free(port, host):
            return True

    QMessageBox.critical(
        parent,
        title,
        QApplication.translate(
            "portguard",
            "Failed to free port {port}. Please terminate the conflicting process manually.",
        ).replace("{port}", str(port)),
    )
    return False


def log_webserver_port(port: int, host: str = "127.0.0.1") -> bool:
    """The headless shell's port check (ADR-005 S3c): the probe
    check_webserver_port() runs, reported to the log instead of a dialog.

    Nothing is terminated -- there is nobody to ask -- and the server is
    started either way, as on the desktop (a real bind failure is reported
    through its start-failure callback). Returns True when the port is free
    or no other listener holds it.
    """
    if _port_is_free(port, host):
        return True

    conflicts = _netstat_listeners(port)
    if not conflicts:
        logger.warning(
            f"Port {port} could not be bound but no listening process was found")
        return True

    details = ', '.join(f"{pid} ({_process_name(pid)})" for pid in sorted(conflicts))
    logger.warning(
        f"Port {port} already held by PIDs: {details}. Windows may route "
        "connections to that process instead of this one; stop it, or change "
        "general.webserver_port in user_data/settings.json and restart.")
    return False
