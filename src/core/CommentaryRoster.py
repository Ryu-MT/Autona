"""The operator's local caster profiles, independent of the on-air slots.

The roster is small. Read it under the same lock as edits so a save changes
only one entry, even with several panels open. Never replace an unreadable
file with a new roster. Nothing here is published to overlays.
"""
import json
import os
from pathlib import Path
import tempfile
import threading
import uuid

from . import CommentaryModel as comms
from .CommentaryService import FieldValue

PATH = Path("user_data/local_commentators.json")
_lock = threading.Lock()
_FIELDS = ("name", "team", "twitter", "role", "icon", "note")


def _Profile(data):
    """Check and normalise one full profile. A name is required."""
    if not isinstance(data, dict) or set(data).difference(_FIELDS, ("id",)):
        raise ValueError("invalid caster profile")
    profile = {}
    for field in _FIELDS:
        value = data.get(field, "")
        if (not isinstance(value, str) or len(value) > (4096 if field == "note" else 256)
                or "".join(value.splitlines()) != value or "\x00" in value
                or (field == "icon" and value and value not in comms.ICONS)):
            raise ValueError("invalid caster field")
        # JSON can carry unpaired surrogates that would prevent a UTF-8 save.
        value.encode("utf-8")
        profile[field] = FieldValue(field, value)
    if not profile["name"]:
        raise ValueError("missing caster name")
    return profile


def _Read():
    try:
        raw = PATH.read_text(encoding="utf-8")
        rows = json.loads(raw)
        if not isinstance(rows, list):
            raise ValueError
        entries = {}
        for row in rows:
            profile = _Profile(row)
            key = row.get("id")
            if not isinstance(key, str) or not key or key in entries:
                raise ValueError
            entries[key] = {"id": key, **profile}
        return entries
    except FileNotFoundError:
        return {}
    except ValueError:
        raise OSError("invalid commentary roster") from None


def _Write(entries):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=PATH.parent, prefix="local_commentators.",
        suffix=".tmp", delete=False)
    try:
        with temp:
            json.dump(list(entries.values()), temp, ensure_ascii=False, indent=2)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, PATH)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def List():
    with _lock:
        return list(_Read().values())


def Save(data):
    """A new id for a new caster. Editing never identifies people by name."""
    profile = _Profile(data)
    key = data.get("id")
    if "id" in data and (not isinstance(key, str) or not key):
        raise ValueError("invalid caster id")
    with _lock:
        entries = _Read()
        if key is None:
            key = uuid.uuid4().hex
        elif key not in entries:
            return None
        entries[key] = {"id": key, **profile}
        _Write(entries)
        return list(entries.values())


def Delete(key):
    with _lock:
        entries = _Read()
        if entries.pop(key, None) is None:
            return None
        _Write(entries)
        return list(entries.values())
