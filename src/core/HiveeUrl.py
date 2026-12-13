"""The URL of a Hivee event, as the tournament URL field takes it (the Hivee
provider, src/TournamentDataProvider/HiveeDataProvider.py, reads the event
through Hivee's public API v1 at its origin).

What is taken is the event's page, ``{origin}/events/{eventId}`` -- what the
browser shows on Hivee -- or its admin page (``{origin}/admin/events/
{eventId}/...``: the organizer's console, its program page included), with
anything after the event id (a tab's path, a query) ignored but Hivee's own
program selector ``?p={programId}``: the
program the Top 8 and the standings are read from, when the event has more
than one. The URLs Autona took before the public API -- the OBS browser
source URL of Hivee's stream page (``{origin}/overlay/{eventId}/scoreboard``
or ``/top8``, with ``&program=``) and the overlay JSON's
(``{origin}/api/events/{eventId}/overlay``) -- are still taken for the event
and the origin they name (their program as the ``p`` above); their token is
dropped, never kept. ``Canonical`` turns every form into the event page's
(``{origin}/events/{eventId}``, ``?p=`` when a program was named): the form
saved in settings.json, published in the state and shown. A URL saved in an
older form is moved to it when it is read back (TournamentService.Restore,
StateSchema.SeedPanelState).

Plain http is taken for this PC only (localhost, 127.0.0.1, ::1,
``*.localhost``: a Hivee run locally); anywhere else the URL must be https
(a community's API key, when one is saved for the origin, is sent with every
request: TournamentService.HiveeKey).

The URL carries no secret any more. ``Mask`` blanks a ``token=`` in any
text that may carry a URL as it was typed (an old overlay URL pasted again:
its token still opens the overlay on Hivee), for the log lines that show
what was asked for.

Pure functions; import side effects: none (pitfalls #1).
"""
import re
from collections import namedtuple
from urllib.parse import parse_qs, urlsplit

# What a Hivee URL names: the site's origin ("https://host[:port]"), the
# event and the program ("" when none was named).
HiveeTarget = namedtuple("HiveeTarget", "origin eventId program")

_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_UUID_ONLY = re.compile(rf"^{_UUID}$")
# The event page and its admin page (anything after the event id ignored),
# and the two forms taken before the public API: the OBS page and the
# overlay JSON.
_PATHS = (
    re.compile(rf"^/events/(?P<event>{_UUID})(?:/.*)?$"),
    re.compile(rf"^/admin/events/(?P<event>{_UUID})(?:/.*)?$"),
    re.compile(rf"^/overlay/(?P<event>{_UUID})/(?:scoreboard|top8)/?$"),
    re.compile(rf"^/api/events/(?P<event>{_UUID})/overlay/?$"),
)
# The hosts plain http is taken for: this PC.
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
# Each scheme's default port, which an origin does not name.
_DEFAULT_PORTS = {"http": 80, "https": 443}

# `token=<value>` in any text: a URL, a query, the repr of a request body,
# percent-encoded or not. The value runs to the next separator.
_TOKEN_IN_TEXT = re.compile(
    r"(token(?:=|%3[dD]))(?:(?!%26)[^&#\s'\"<>])+", re.IGNORECASE)
MASK = "***"


def Parse(url):
    """The HiveeTarget a Hivee URL names, or None when `url` is not one
    (another site's URL, not an event's)."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    try:
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if not host or (parts.scheme == "http" and not _IsLocal(host)):
        return None
    event = None
    for pattern in _PATHS:
        match = pattern.match(parts.path)
        if match:
            event = match.group("event").lower()
            break
    if event is None:
        return None
    query = parse_qs(parts.query)
    program = ((query.get("p") or query.get("program") or [""])[0]).strip()
    if not _UUID_ONLY.match(program):
        program = ""
    # The origin from the host and port alone (lower case; no user info:
    # the key is sent there, and nothing typed before an "@" is kept). The
    # scheme's default port is dropped: https://host:443 is https://host
    # (one origin, one saved key).
    hostPart = f"[{host}]" if ":" in host else host
    if port == _DEFAULT_PORTS[parts.scheme]:
        port = None
    origin = f"{parts.scheme}://{hostPart}" + (f":{port}" if port else "")
    return HiveeTarget(origin, event, program.lower())


def _IsLocal(host) -> bool:
    """Whether `host` (urlsplit's hostname: lower case, no brackets) is
    this PC's."""
    if not host:
        return False
    return host in _LOCAL_HOSTS or host.endswith(".localhost")


def IsHiveeUrl(url) -> bool:
    return Parse(url) is not None


def IsMatchId(text) -> bool:
    """Whether `text` is a Hivee match id (a uuid): the set id a Hivee
    tournament's sets go by, where start.gg's are numbers."""
    return isinstance(text, str) and bool(_UUID_ONLY.match(text.strip()))


def EventUrl(target) -> str:
    """The event page's URL for `target`: the canonical form."""
    url = f"{target.origin}/events/{target.eventId}"
    return f"{url}?p={target.program}" if target.program else url


def Normalize(url):
    """A Hivee URL as its event page's URL (EventUrl), or None when `url`
    is not one."""
    target = Parse(url)
    return None if target is None else EventUrl(target)


def Canonical(url):
    """`url` as it is saved and shown: a Hivee URL in its event page's form
    (an older form's token dropped), anything else as it is."""
    normalized = Normalize(url)
    return url if normalized is None else normalized


def ApiBase(target) -> str:
    """Where the public API v1 of `target`'s Hivee is."""
    return f"{target.origin}/api/v1"


def Mask(text) -> str:
    """`text` with every token value replaced by ``***`` -- what a log line
    may show of a URL as it was typed (an old overlay URL's token). Anything
    that is not a string is shown as its str()."""
    if not isinstance(text, str):
        text = str(text)
    return _TOKEN_IN_TEXT.sub(lambda m: m.group(1) + MASK, text)
