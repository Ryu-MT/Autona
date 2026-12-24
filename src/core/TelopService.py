"""The telop: the operator's saved texts, their look, and what is on air.

The texts and the look are this PC's (user_data/telops.json), read and
written whole under one lock, as the caster roster (CommentaryRoster): an
unreadable file is never replaced. The texts there are unpublished; only
the one shown goes to the state (``telop``, StateSchema.TELOP_ROOT), with
the look, and ``listRevision``, which moves after each change to the texts so
that every page showing them reads them again.

Nothing here takes a telop down when its seconds are over: whoever reads
the state counts from ``shownAt`` (OnAir). ``visible`` stays True until
Hide().

Locks: ``_lock`` is the file's, and the state is written with it released.
``_styleLock`` is UpdateStyle()'s alone, outside both: never taken with
StateManager.lock held.

Module functions, called on any thread; nothing at import.
"""
import copy
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import uuid

from loguru import logger

from . import StateSchema as schema
from .StateManager import StateManager

PATH = Path("user_data/telops.json")
MAX_ITEMS = 100
TEXT_MAX = 200
SECONDS_MAX = 600
_STYLE_CHOICES = {
    "position": ("bottom-left", "bottom-center", "bottom-right",
                 "top-left", "top-center", "top-right"),
    "size": ("small", "medium", "large"),
    "animation": ("slide", "fade", "none"),
}
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_lock = threading.Lock()
_styleLock = threading.Lock()


class TooManyItems(Exception):
    """MAX_ITEMS are saved already."""


def _Text(data, field):
    value = data.get(field, "")
    # Before the trim: a line break at the end is one too.
    if (not isinstance(value, str) or "\x00" in value
            or "".join(value.splitlines()) != value):
        raise ValueError("invalid telop text")
    value = value.strip()
    if len(value) > TEXT_MAX:
        raise ValueError("telop text is too long")
    # JSON can carry unpaired surrogates that would prevent a UTF-8 save.
    value.encode("utf-8")
    return value


def _Content(data):
    """Check and normalise what a telop says (an "id" is the caller's)."""
    if not isinstance(data, dict) or set(data).difference(
            ("id", "text", "subText", "seconds")):
        raise ValueError("invalid telop")
    seconds = data.get("seconds", 0)
    # type(): a bool is an int.
    if type(seconds) is not int or not 0 <= seconds <= SECONDS_MAX:
        raise ValueError("invalid telop seconds")
    content = {"text": _Text(data, "text"), "subText": _Text(data, "subText"),
               "seconds": seconds}
    if not content["text"]:
        raise ValueError("missing telop text")
    return content


def _Style(changes):
    """Check and normalise some of the look's fields."""
    if not isinstance(changes, dict):
        raise ValueError("invalid telop style")
    style = {}
    for key, value in changes.items():
        if key not in schema.TELOP_STYLE_DEFAULTS or not isinstance(value, str):
            raise ValueError("invalid telop style")
        if key in _STYLE_CHOICES:
            if value not in _STYLE_CHOICES[key]:
                raise ValueError("invalid telop style")
        elif _COLOR.fullmatch(value):
            value = value.lower()
        else:
            raise ValueError("invalid telop color")
        style[key] = value
    return style


def _Read():
    """(style, items by id in their order). Caller holds _lock."""
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or set(data).difference(
                ("style", "items")):
            raise ValueError
        style = {**schema.TELOP_STYLE_DEFAULTS, **_Style(data.get("style", {}))}
        rows = data.get("items", [])
        if not isinstance(rows, list):
            raise ValueError
        items = {}
        for row in rows:
            content = _Content(row)
            key = row.get("id")
            if not isinstance(key, str) or not key or key in items:
                raise ValueError
            items[key] = {"id": key, **content}
        return style, items
    except FileNotFoundError:
        return dict(schema.TELOP_STYLE_DEFAULTS), {}
    except ValueError:
        raise OSError("invalid telop file") from None


def _Write(style, items):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=PATH.parent, prefix="telops.",
        suffix=".tmp", delete=False)
    try:
        with temp:
            json.dump({"style": style, "items": list(items.values())}, temp,
                      ensure_ascii=False, indent=2)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, PATH)
    finally:
        Path(temp.name).unlink(missing_ok=True)


# ── the saved texts ──────────────────────────────────────────────────────
# None of these changes what is on air.

def _ListChanged():
    """Move ``listRevision``: after the file is written, so whoever sees the
    new one reads the new texts. Not with _lock held."""
    with StateManager.lock:
        StateManager.Set(f"{schema.TELOP_ROOT}.listRevision",
                         Current()["listRevision"] + 1)


def Load():
    """{"items": [...], "style": {...}} as saved."""
    with _lock:
        style, items = _Read()
    return {"items": list(items.values()), "style": style}


def Save(data):
    """Add a text (no "id"), or replace the one "id" names: every item, or
    None for an id that names none. TooManyItems past MAX_ITEMS."""
    content = _Content(data)
    key = data.get("id")
    if "id" in data and (not isinstance(key, str) or not key):
        raise ValueError("invalid telop id")
    with _lock:
        style, items = _Read()
        if key is None:
            if len(items) >= MAX_ITEMS:
                raise TooManyItems
            key = uuid.uuid4().hex
        elif key not in items:
            return None
        items[key] = {"id": key, **content}
        _Write(style, items)
    _ListChanged()
    return list(items.values())


def Delete(key):
    with _lock:
        style, items = _Read()
        if items.pop(key, None) is None:
            return None
        _Write(style, items)
    _ListChanged()
    return list(items.values())


def Reorder(order):
    """Put the items in `order`: every id, once each (ValueError if not)."""
    if (not isinstance(order, list)
            or not all(isinstance(key, str) for key in order)):
        raise ValueError("invalid telop order")
    with _lock:
        style, items = _Read()
        if sorted(order) != sorted(items):
            raise ValueError("invalid telop order")
        items = {key: items[key] for key in order}
        _Write(style, items)
    _ListChanged()
    return list(items.values())


def UpdateStyle(changes):
    """Save some of the look's fields and publish the look, a telop on air
    included. The whole look."""
    changes = _Style(changes)
    # Of two at once, the state ends with the look the file ends with.
    with _styleLock:
        with _lock:
            style, items = _Read()
            style = {**style, **changes}
            _Write(style, items)
        StateManager.SetIfChanged(f"{schema.TELOP_ROOT}.style", dict(style))
    return style


# ── on air ───────────────────────────────────────────────────────────────

def Now():
    """Epoch milliseconds, the unit of ``shownAt``."""
    return int(time.time() * 1000)


def Current():
    """The state's ``telop``, a copy."""
    current = schema.DefaultTelop()
    with StateManager.lock:
        published = StateManager.Get(schema.TELOP_ROOT, None)
        if isinstance(published, dict):
            current.update(copy.deepcopy(published))
    return current


def OnAir(current, now):
    """Whether `current` shows at `now`: shown, and its seconds not over."""
    return bool(current["visible"]) and (
        current["seconds"] == 0
        or now < current["shownAt"] + current["seconds"] * 1000)


def Show(data):
    """Put a telop on air: a saved one ({"id"}) or a typed one ({"text",
    "subText"?, "seconds"?}). The state's ``telop``, or None for an id that
    names none. Shown again, the same one gets a new ``shownAt``."""
    if isinstance(data, dict) and "id" in data:
        key = data["id"]
        if len(data) != 1 or not isinstance(key, str) or not key:
            raise ValueError("invalid telop id")
        with _lock:
            _style, items = _Read()
        if key not in items:
            return None
        content = items[key]
    else:
        content = {"id": "", **_Content(data)}
    with StateManager.lock:
        previous = Current()
        shownAt = Now()
        if shownAt == previous["shownAt"]:
            shownAt += 1
        StateManager.Set(schema.TELOP_ROOT, {
            **previous, **content, "visible": True, "shownAt": shownAt})
        return Current()


def Hide():
    """Take the telop off air; its text stays. The state's ``telop``."""
    with StateManager.lock:
        current = Current()
        if current["visible"]:
            StateManager.Set(schema.TELOP_ROOT, {
                **current, "visible": False, "shownAt": 0})
        return Current()


def Seed():
    """The launch's ``telop``: nothing on air (the previous session's does
    not come back), in the saved look.

    Called by both shells beside StateSchema.SeedPanelState(), inside its
    SaveBlock. Not in the schema: this module reads it. A file that cannot
    be read does not stop the launch: the default look.
    """
    try:
        style = Load()["style"]
    except OSError:
        logger.warning("The telop file could not be read: default look used.")
        style = None
    # From the clock, not 0: a page kept open over a restart must not find the
    # number it had before.
    StateManager.SetIfChanged(schema.TELOP_ROOT, {
        **schema.DefaultTelop(style), "listRevision": Now()})
