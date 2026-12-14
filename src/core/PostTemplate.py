"""X match posts. Templates are plain text, never format strings or HTML."""
import re
from urllib.parse import urlsplit

from .SettingsManager import SettingsManager

_HEADER = "{{tournament.name}}\n{{round}}\n\n"
_STREAM = "\n\n🔴STREAM: {{channel.url}}"
_TEAMS = _HEADER + "{{team1.details}}\nvs\n{{team2.details}}"
DEFAULTS = {
    "1": _HEADER + "{{p1.details}}\nvs\n{{p2.details}}" + _STREAM,
    "2": _TEAMS + _STREAM,
    "3": _TEAMS,
}
_METADATA = ("tournament.name", "event.name", "channel.url")
_COMMON = (*_METADATA, "round", "phase", "match", "pool")
# The editor uses these same field lists. Numbered slots remain valid when
# a roster shrinks, but have no value until that slot is filled again.
GROUPS = {
    "single": ("details", "playerName", "team", "displayName", "character",
               "twitterID", "seed", "score"),
    "team": ("details", "name", "names", "score"),
    "player": ("details", "name", "sponsor", "displayName", "character",
               "twitterID", "seed"),
    "crew": ("details", "name", "names", "stocks", "activeName", "activeStock"),
    "member": ("name", "stock"),
}
_SLOT = re.compile(r"team[12]\.(player[1-9][0-9]?|member[1-9])\.([a-zA-Z]+)")
_FIELD = re.compile(r"\{\{([a-zA-Z0-9_.]+)\}\}")
MAX_LENGTH = 8000


def _allowed(board, key):
    if key in _COMMON:
        return True
    prefix, _, field = key.partition(".")
    if board == "1":
        return prefix in ("p1", "p2") and field in GROUPS["single"]
    if prefix not in ("team1", "team2"):
        return False
    if field in GROUPS["team" if board == "2" else "crew"]:
        return True
    slot = _SLOT.fullmatch(key)
    kind = "player" if board == "2" else "member"
    return bool(slot and slot[1].startswith(kind) and slot[2] in GROUPS[kind])


def _valid(board, template):
    if not isinstance(template, str) or len(template) > MAX_LENGTH:
        return False
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f]|\{\{\{|\}\}\}", template):
        return False
    literal = _FIELD.sub("", template)
    return ("{{" not in literal and "}}" not in literal
            and all(_allowed(board, name) for name in _FIELD.findall(template)))


def _validOverride(key, value):
    if not isinstance(value, str) or re.search(r"[\x00-\x1f\x7f]", value):
        return False
    if key == "channel.url":
        if not value:
            return True
        try:
            url = urlsplit(value)
            return (len(value) <= 2048 and url.scheme in ("http", "https")
                    and bool(url.hostname) and url.username is None)
        except ValueError:
            return False
    return key in _METADATA and len(value) <= 500


def Save(templates, overrides):
    if (not isinstance(templates, dict) or set(templates) != set(DEFAULTS)
            or not all(_valid(key, value) for key, value in templates.items())
            or not isinstance(overrides, dict)
            or not all(_validOverride(k, v) for k, v in overrides.items())):
        return False
    # Unset formats follow future changes to the stock text.
    custom = {k: v for k, v in templates.items() if v.strip() and v != DEFAULTS[k]}
    SettingsManager.SetMany([("post_templates", {"templates": custom, "overrides": overrides})])
    return True


def _saved(key):
    value = SettingsManager.Get("post_templates." + key)
    return value if isinstance(value, dict) else {}


def Board(board, fields, editor=None, slots=1):
    target = str(board)
    with SettingsManager.lock:
        saved = _saved("templates")
        overrides = {k: v for k, v in _saved("overrides").items() if _validOverride(k, v)}
    templates = {key: saved[key] if _valid(key, saved.get(key)) and saved[key].strip()
                 else default for key, default in DEFAULTS.items()}
    template = templates[target]
    values = {key: str(value) for key, value in fields.items()}
    if editor is not None:
        editor.update(templates=templates, defaults=DEFAULTS, overrides=overrides,
                      fields=values, maxLength=MAX_LENGTH, groups=GROUPS, slots=slots)
    values = {**values, **overrides}

    # Keep blank lines. Drop labels such as STREAM when the whole line's
    # data is missing. Never expand braces in a substituted name again.
    lines = []
    for line in template.split("\n"):
        names = _FIELD.findall(line)
        if names and not any(values.get(name) for name in names):
            continue
        lines.append(_FIELD.sub(lambda m: values.get(m[1], ""), line))
    return "\n".join(lines)


def Common(tournament, event, phase, match, pool, stream):
    label = f"[{phase}]" if phase else ""
    return {
        "tournament.name": tournament, "event.name": event, "channel.url": stream,
        "phase": phase, "match": match, "pool": pool,
        "round": " - ".join(part for part in (label, match) if part),
    }
