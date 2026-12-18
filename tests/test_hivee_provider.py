"""The Hivee tournament provider (src/TournamentDataProvider/HiveeDataProvider
.py) and its URL (src/core/HiveeUrl.py): a Hivee event read through Hivee's
public API v1, read only.

Pinned here, with Hivee's HTTP stood in for (no request leaves the test; the
event, its players, X handles, avatars and ids are made up):

- the URL forms taken (the event page's, its admin pages', and the overlay
  URLs Autona took before -- their token dropped), plain http for this PC only, the canonical
  form (``{origin}/events/{id}``, ``?p=`` for a program), and
  TournamentService taking them;
- a community API key: sent as a Bearer header to the origin it was saved
  for only, never logged, never after a redirect (none followed); a 401 to
  a request that sent it warned about once, the load's key_rejected and
  the key not sent again (a 401 without one an ordinary failure); the
  stream names used with it;
- the request budget: a resource read once per its cache time however many
  boards ask, reads under way shared, the ETag sent and a 304's body kept,
  a 429's Retry-After honoured, the hard cap, the budget and a 429's wait
  kept across a forced reload (and apart with a key and without), the
  follow's 5-second tick of three boards -- in step or not -- under 60
  requests a minute; a transient failure asked again once and answering
  the last payload, a failure kept a while, nothing asked once the app is
  stopping;
- the character table: Hivee's SSBU codes onto the asset config's keys,
  read for an SSBU program's matches only;
- the match as a set in StartGGDataProvider.GetMatch's shape, what an
  update writes (the characters that changed, the fields filled in) --
  remembered across a forced reload --, on the board through core's set
  apply;
- the stations and the stream queue: the stream follow's lookups;
- the programs as phases and their pools as groups, their sets, the match
  list in start.gg's phase group shape wired by Hivee's winner_to /
  loser_to, a player's last sets, the entrants into the player DB (never
  their participant id), the Top 8 from the double elimination program,
  the standings for the result.
"""
import copy
import re
import threading
from pathlib import Path
from types import SimpleNamespace

import orjson
import pytest
from loguru import logger

from src.core import HiveeUrl
from src.core import TournamentService as tournament
from src.core.SettingsManager import SettingsManager
from src.TournamentDataProvider import HiveeDataProvider as hivee
from src.TournamentDataProvider.HiveeDataProvider import HiveeDataProvider
from tests.test_web_operations import server  # noqa: F401

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HIVEE_CHARACTERS = (PROJECT_ROOT.parent / "Hivee" / "src" / "lib" / "ssbu"
                    / "characters.ts")
SSBU_CONFIG = (PROJECT_ROOT / "user_data" / "games" / "ssbu" / "base_files"
               / "config.json")

EVENT = "0f8e2a4c-1b3d-4e5f-8a9b-0c1d2e3f4a5b"
P_POOL = "11111111-2222-4333-8444-000000000001"
P_MAIN = "11111111-2222-4333-8444-000000000002"
P_SUB = "11111111-2222-4333-8444-000000000003"
TOKEN = "0123456789abcdef" * 4
ORIGIN = "https://hivee.example.com"
PAGE = f"{ORIGIN}/events/{EVENT}"
API = f"{ORIGIN}/api/v1"
OBS_URL = f"{ORIGIN}/overlay/{EVENT}/scoreboard?token={TOKEN}"
OVERLAY_URL = f"{ORIGIN}/api/events/{EVENT}/overlay?token={TOKEN}"
KEY = "hv_" + "0123456789" * 4

# Hivee's SSBU codes as Hivee's characters.ts lists them (frozen: the table
# must cover exactly these).
HIVEE_CODES = [
    "mario", "donkey_kong", "link", "samus", "dark_samus", "yoshi", "kirby",
    "fox", "pikachu", "luigi", "ness", "captain_falcon", "jigglypuff",
    "peach", "daisy", "bowser", "ice_climbers", "sheik", "zelda", "dr_mario",
    "pichu", "falco", "marth", "lucina", "young_link", "ganondorf", "mewtwo",
    "roy", "chrom", "mr_game_and_watch", "meta_knight", "pit", "dark_pit",
    "zero_suit_samus", "wario", "snake", "ike", "pokemon_trainer",
    "diddy_kong", "lucas", "sonic", "king_dedede", "olimar", "lucario",
    "rob", "toon_link", "wolf", "villager", "mega_man", "wii_fit_trainer",
    "rosalina_and_luma", "little_mac", "greninja", "mii_brawler",
    "mii_swordfighter", "mii_gunner", "palutena", "pac_man", "robin",
    "shulk", "bowser_jr", "duck_hunt", "ryu", "ken", "cloud", "corrin",
    "bayonetta", "inkling", "ridley", "simon", "richter", "king_k_rool",
    "isabelle", "incineroar", "piranha_plant", "joker", "hero",
    "banjo_and_kazooie", "terry", "byleth", "min_min", "steve", "sephiroth",
    "pyra_mythra", "kazuya", "sora",
]


# ── the event (made up, in the public API's shape) ──────────────────────

def _program(pid, title, fmt, *, feeder=None, pools=None, started=None):
    return {"id": pid, "title": title, "content": "smash_sp", "format": fmt,
            "entry_mode": "single", "feeder": feeder,
            "startgg_event_slug": None, "pool_count": pools,
            "state": "running", "starts_at": None, "ends_at": None,
            "started_at": started, "ended_at": None}


def _event():
    return {
        "id": EVENT, "url": PAGE, "title": "Autona Cup", "status": "open",
        "progress": "running", "starts_at": "2026-12-01T01:00:00.000Z",
        "ends_at": "2026-12-01T10:00:00.000Z", "venue_type": "offline",
        "venue": "Autona Hall", "venue_address": "1-2-3 Example, Tokyo",
        "country": "JP", "prefecture": "13", "prefecture_name": "東京都",
        "cover_image_url": "https://img.example.com/cover.png",
        "eligibility": None,
        "community": {"id": "c-1", "handle": "autona",
                      "name": "Autona Community",
                      "icon_url": "https://img.example.com/icon.png"},
        "programs": [
            _program(P_POOL, "予選", "round_robin", pools=2,
                     started="2026-12-01T01:00:00.000Z"),
            _program(P_MAIN, "決勝トーナメント", "double_elim",
                     feeder={"program_id": P_POOL, "rank_from": 1,
                             "rank_to": 8},
                     started="2026-12-01T03:00:00.000Z"),
            _program(P_SUB, "Bトーナメント", "single_elim",
                     feeder={"program_id": P_POOL, "rank_from": 9,
                             "rank_to": None},
                     started="2026-12-01T03:30:00.000Z"),
        ],
    }


NAMES = {"p-a": "Alpha", "p-b": "Bravo", "p-c": "Charlie", "p-d": "Delta",
         "p-e": "Echo", "p-f": "Foxtrot", "p-g": "Golf", "p-h": "Hotel",
         "p-i": "India", "p-j": "Juliet"}


def _entrant(pid, seeds, characters=(), x=None, avatar=None, stream=None):
    return {
        "id": pid, "display_name": NAMES[pid], "stream_name": stream,
        "is_team": False,
        "player": {"user_id": f"u-{pid}", "handle": pid,
                   "avatar_url": avatar},
        "startgg_user_id": None, "x_handle": x, "discord_id": None,
        "programs": [{"program_id": program, "seed": seed,
                      "disqualified": False}
                     for program, seed in seeds.items()],
        "member_ids": [], "characters": list(characters), "answers": [],
    }


def _entrants():
    rows = [
        _entrant("p-a", {P_POOL: None, P_MAIN: 1},
                 characters=[{"content": "smash_sp", "code": "mario",
                              "name": "マリオ", "name_en": "Mario"}],
                 x="alpha_x", avatar="https://img.example.com/a.png"),
        _entrant("p-b", {P_POOL: None, P_MAIN: 2}),
        _entrant("p-c", {P_POOL: None, P_MAIN: 3},
                 characters=[{"content": "other_title", "code": "x",
                              "name": "X", "name_en": "X"}]),
        _entrant("p-d", {P_POOL: None, P_MAIN: 4}),
        _entrant("p-e", {P_POOL: None, P_MAIN: 5}),
        _entrant("p-f", {P_POOL: None, P_MAIN: 6}),
        _entrant("p-g", {P_POOL: None, P_MAIN: 7}),
        _entrant("p-h", {P_POOL: None, P_MAIN: 8}),
        _entrant("p-i", {P_POOL: None, P_SUB: 1}),
        _entrant("p-j", {P_POOL: None, P_SUB: 2}),
    ]
    rows.append({"id": "t-1", "display_name": "Team Zulu",
                 "stream_name": None, "is_team": True, "player": None,
                 "startgg_user_id": None, "x_handle": None,
                 "programs": [], "member_ids": ["p-a", "p-b"],
                 "characters": [], "answers": []})
    return rows


def _seat(pid=None, score=None, characters=(), avatar=None):
    return {"participant_id": pid,
            "display_name": NAMES.get(pid) if pid else None,
            "avatar_url": avatar, "score": score,
            "characters": [{"member_id": None, "code": code,
                            "name": code, "name_en": code.title(),
                            "color": color}
                           for code, color in characters]}


def _link(match, seat):
    return {"match_id": match, "seat": seat}


def _match(mid, a, b, *, program=P_MAIN, bracket="winners", round=1,
           label="", number=1, code=None, pool=None, state="completed",
           winner=None, winner_to=None, loser_to=None, station=None,
           dq=None):
    return {"id": mid, "event_id": EVENT, "program_id": program,
            "bracket": bracket, "round": round, "round_label": label,
            "match_number": number, "code": code, "pool": pool,
            "state": state, "slots": [a, b], "winner_id": winner,
            "is_draw": False, "dq": dq, "winner_to": winner_to,
            "loser_to": loser_to, "station_id": station, "stream_url": None,
            "called_at": None, "started_at": None, "ended_at": None}


def _matches():
    """The pools (two), the double elimination Top 8 (eleven matches, as
    Hivee's: winners semis to the reset) and the B bracket's final."""
    w = "winners"
    lo = "losers"
    return [
        _match("m-p1", _seat("p-a", 2), _seat("p-b", 0), program=P_POOL,
               bracket="main", label="Round 1", pool=1, winner="p-a"),
        _match("m-p2", _seat("p-c", 2), _seat("p-d", 1), program=P_POOL,
               bracket="main", label="Round 1", pool=2, winner="p-c"),
        _match("m-w21", _seat("p-a", 2, [("mario", 2)]), _seat("p-d", 1),
               bracket=w, round=2, number=1, code="W2-1",
               label="Winners Semi Final", winner="p-a",
               winner_to=_link("m-w31", "a"), loser_to=_link("m-l22", "a")),
        _match("m-w22", _seat("p-b", 2), _seat("p-c", 0), bracket=w,
               round=2, number=2, code="W2-2", label="Winners Semi Final",
               winner="p-b", winner_to=_link("m-w31", "b"),
               loser_to=_link("m-l21", "a")),
        _match("m-w31", _seat("p-a", 2), _seat("p-b", 1), bracket=w,
               round=3, number=1, code="W3-1", label="Winners Final",
               winner="p-a", winner_to=_link("m-gf", "a"),
               loser_to=_link("m-l41", "a")),
        _match("m-l11", _seat("p-e", 2), _seat("p-h", 0), bracket=lo,
               round=1, number=1, code="L1-1", label="Losers Round 1",
               winner="p-e", winner_to=_link("m-l21", "b")),
        _match("m-l12", _seat("p-f", 1), _seat("p-g", 2), bracket=lo,
               round=1, number=2, code="L1-2", label="Losers Round 1",
               winner="p-g", winner_to=_link("m-l22", "b")),
        _match("m-l21", _seat("p-c", 2), _seat("p-e", 0), bracket=lo,
               round=2, number=1, code="L2-1", label="Losers Quarter Final",
               winner="p-c", winner_to=_link("m-l31", "a")),
        _match("m-l22", _seat("p-d", 2), _seat("p-g", 1), bracket=lo,
               round=2, number=2, code="L2-2", label="Losers Quarter Final",
               winner="p-d", winner_to=_link("m-l31", "b")),
        _match("m-l31", _seat("p-c", 2), _seat("p-d", 0), bracket=lo,
               round=3, number=1, code="L3-1", label="Losers Semi Final",
               winner="p-c", winner_to=_link("m-l41", "b")),
        _match("m-l41", _seat("p-b", 2), _seat("p-c", 1), bracket=lo,
               round=4, number=1, code="L4-1", label="Losers Final",
               winner="p-b", winner_to=_link("m-gf", "b")),
        _match("m-gf", _seat("p-a", 1, [("mario", 2), ("fox", None)],
                             avatar="https://img.example.com/a-slot.png"),
               _seat("p-b", 0, [("luigi", 5)]), bracket="grand_final",
               round=1, number=1, code="GF", label="Grand Final",
               state="in_progress", station="st-stream"),
        _match("m-gf2", _seat(), _seat(), bracket="grand_final", round=2,
               number=1, code="GF2", label="Grand Final Reset",
               state="pending"),
        _match("m-b1", _seat("p-i"), _seat("p-j"), program=P_SUB,
               bracket="main", label="決勝", state="called",
               station="st-1"),
    ]


def _byId(mid):
    return next(m for m in _matches() if m["id"] == mid)


def _stations():
    return [
        {"id": "st-stream", "name": "配信台", "type": "stream",
         "available": False, "description": None,
         "current_match": _byId("m-gf")},
        {"id": "st-1", "name": "台 1", "type": "match", "available": False,
         "description": None, "current_match": _byId("m-b1")},
        {"id": "st-2", "name": "台 2", "type": "free", "available": True,
         "description": None, "current_match": None},
    ]


def _streamQueue(current="m-gf", queue=("m-b1",)):
    return {"stream_url": "https://stream.example.com/autona",
            "current_match": _byId(current) if current else None,
            "queue": [{"position": i + 1, "match": _byId(mid)}
                      for i, mid in enumerate(queue)]}


def _standings():
    rows = [(1, "p-a"), (2, "p-b"), (3, "p-c"), (4, "p-d"), (5, "p-e"),
            (5, "p-g"), (7, "p-f"), (7, "p-h")]
    return {"program_id": P_MAIN, "format": "double_elim", "complete": False,
            "provisional": True, "combined": True,
            "phases": [{"program_id": P_MAIN, "title": "決勝トーナメント"}],
            "rows": [{"placement": place, "participant_id": pid,
                      "display_name": NAMES[pid], "wins": 0, "draws": 0,
                      "losses": 0, "disqualified": False,
                      "withdrawn": False, "pool": None,
                      "source_program_id": P_MAIN}
                     for place, pid in rows]}


def _answers():
    return {
        f"/events/{EVENT}": _event(),
        f"/events/{EVENT}/entrants": _entrants(),
        f"/events/{EVENT}/matches": _matches(),
        f"/events/{EVENT}/stations": _stations(),
        f"/events/{EVENT}/stream-queue": _streamQueue(),
        f"/programs/{P_MAIN}/standings": _standings(),
    }


# ── the stand-in for Hivee ───────────────────────────────────────────────

class _Response:
    def __init__(self, status, payload=None, content=None, headers=None):
        self.status_code = status
        self.headers = dict(headers or {})
        self.content = content if content is not None else (
            orjson.dumps({"data": payload}) if payload is not None else b"")


class _Seq(list):
    """Answers of a path one per call, the last one from then on."""


class _Hivee:
    """requests.get as Hivee's public API answers it: `answers[path]` (a
    payload, a status, an exception to raise, or a _Response; a _Seq of
    them answers one per call, the last one from then on). Each payload
    goes with a weak ETag of its own, and a request sending it back gets a
    304. Records each call."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def paths(self):
        return [call["path"] for call in self.calls]

    def get(self, url, headers=None, timeout=None, **kwargs):
        assert url.startswith(API), url
        path = url[len(API):]
        self.calls.append({"url": url, "path": path,
                           "headers": dict(headers or {}),
                           "timeout": timeout, "kwargs": kwargs})
        answer = self.answers.get(path, 404)
        if isinstance(answer, _Seq):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, _Response):
            return answer
        if isinstance(answer, int):
            return _Response(answer)
        etag = 'W/"%x"' % (hash(orjson.dumps(answer)) & 0xFFFFFFFF)
        if (headers or {}).get("If-None-Match") == etag:
            return _Response(304, headers={"ETag": etag})
        return _Response(200, answer, headers={"ETag": etag})


@pytest.fixture(autouse=True)
def _noRoundNames(monkeypatch):
    """No round / phase names loaded, whichever test ran before: the labels
    as Hivee gives them (a test that translates sets its own)."""
    from src.Helpers.AutonaLocaleHelper import AutonaLocaleHelper
    monkeypatch.setattr(AutonaLocaleHelper, "matchNames", {})
    monkeypatch.setattr(AutonaLocaleHelper, "phaseNames", {})


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    """No match remembered from another test, no payload, budget or
    429 wait left by one (the memory and the reads outside the provider
    instances outlive them), no character code warned about yet,
    and no API key saved (a copy of the settings)."""
    HiveeDataProvider.ForgetMemories()
    HiveeDataProvider.ForgetReads()
    monkeypatch.setattr(hivee, "_unknownCodes", set())
    monkeypatch.setattr(SettingsManager, "settings",
                        copy.deepcopy(SettingsManager.settings))
    SettingsManager.settings.pop(tournament.HIVEE_KEYS_SETTING, None)
    yield
    HiveeDataProvider.ForgetMemories()
    HiveeDataProvider.ForgetReads()


@pytest.fixture
def http(monkeypatch):
    fake = _Hivee(_answers())
    monkeypatch.setattr(hivee.requests, "get", fake.get)
    # A transient failure's retry does not wait in the tests.
    monkeypatch.setattr(HiveeDataProvider, "RETRY_WAIT_SECS", 0)
    return fake


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(hivee, "time", SimpleNamespace(
        monotonic=lambda: now[0]))
    return now


@pytest.fixture
def provider(http):
    return HiveeDataProvider(PAGE, None)


@pytest.fixture
def fresh(http, monkeypatch):
    """A provider whose every read asks Hivee (no cache between the reads
    of a test)."""
    for name in ("LIVE_SECS", "SLOW_SECS", "STANDINGS_SECS",
                 "FAILURE_SECS"):
        monkeypatch.setattr(HiveeDataProvider, name, 0)
    return HiveeDataProvider(PAGE, None)


@pytest.fixture
def logs():
    messages = []
    sink = logger.add(messages.append, format="{message}\n{exception}",
                      level="DEBUG")
    try:
        yield messages
    finally:
        logger.remove(sink)


def _saveKey(origin=ORIGIN, key=KEY):
    SettingsManager.settings[tournament.HIVEE_KEYS_SETTING] = [
        {"origin": origin, "key": key}]


# ── the URL ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("url, program", [
    (PAGE, ""),
    (f"{PAGE}/", ""),
    (f"{PAGE}/matches?tab=bracket", ""),
    (f"  {ORIGIN}/events/{EVENT.upper()}  ", ""),
    (f"{PAGE}?p={P_MAIN}", P_MAIN),
    (f"{PAGE}?p=not-a-uuid", ""),
    (f"{PAGE}?token={TOKEN}", ""),
    # The organizer's admin pages: the program page's ?p= is the program.
    (f"{ORIGIN}/admin/events/{EVENT}", ""),
    (f"{ORIGIN}/admin/events/{EVENT}/stations", ""),
    (f"{ORIGIN}/admin/events/{EVENT}/program?p={P_MAIN}", P_MAIN),
    # The forms taken before the public API: the token dropped.
    (OBS_URL, ""),
    (f"{ORIGIN}/overlay/{EVENT}/top8?token={TOKEN}&program={P_MAIN}",
     P_MAIN),
    (f"{ORIGIN}/overlay/{EVENT}/scoreboard/?token={TOKEN}", ""),
    (OVERLAY_URL, ""),
    (f"{OVERLAY_URL}&view=top8", ""),
    (f"{ORIGIN}/overlay/{EVENT}/scoreboard", ""),
])
def test_the_event_page_and_the_old_forms_are_taken(url, program):
    target = HiveeUrl.Parse(url)
    assert target == HiveeUrl.HiveeTarget(ORIGIN, EVENT, program)
    assert tournament.UrlKind(url) == tournament.HIVEE
    expected = PAGE + (f"?p={program}" if program else "")
    assert HiveeUrl.Normalize(url) == expected
    assert HiveeUrl.Canonical(url) == expected
    assert tournament.NormalizeEventUrl(url) == expected
    assert TOKEN not in expected


def test_the_origin_is_the_host_and_port_alone():
    url = f"https://user:secret@HIVEE.Example.com:8443/events/{EVENT}"
    assert HiveeUrl.Parse(url).origin == "https://hivee.example.com:8443"
    assert HiveeUrl.Normalize(f"http://localhost:3000/events/{EVENT}") == (
        f"http://localhost:3000/events/{EVENT}")
    assert HiveeUrl.Parse(f"http://[::1]:3000/events/{EVENT}").origin == \
        "http://[::1]:3000"


@pytest.mark.parametrize("url, origin", [
    (f"https://hivee.example.com:443/events/{EVENT}", ORIGIN),
    (f"http://localhost:80/events/{EVENT}", "http://localhost"),
    (f"http://[::1]:80/events/{EVENT}", "http://[::1]"),
    # Another scheme's default is no default here.
    (f"https://hivee.example.com:80/events/{EVENT}",
     "https://hivee.example.com:80"),
    (f"http://localhost:443/events/{EVENT}", "http://localhost:443"),
])
def test_the_scheme_s_default_port_is_dropped(url, origin):
    """One origin, one saved key: https://host:443 is https://host."""
    assert HiveeUrl.Parse(url).origin == origin
    assert HiveeUrl.Canonical(url) == f"{origin}/events/{EVENT}"


@pytest.mark.parametrize("host, taken", [
    ("localhost:3000", True),
    ("127.0.0.1:3000", True),
    ("[::1]:3000", True),
    ("hivee.localhost", True),
    ("LOCALHOST", True),
    ("hivee.example.com", False),
    ("192.168.1.20:3000", False),
    ("localhost.example.com", False),
])
def test_plain_http_is_taken_for_this_pc_only(host, taken):
    """Over plain http an API key would cross the network in the clear:
    only a Hivee on this PC is read that way."""
    url = f"http://{host}/events/{EVENT}"
    assert HiveeUrl.IsHiveeUrl(url) is taken
    assert (tournament.UrlKind(url) == tournament.HIVEE) is taken
    assert HiveeUrl.IsHiveeUrl(f"https://{host}/events/{EVENT}")


@pytest.mark.parametrize("url", [
    f"{ORIGIN}/events/autona-cup",                 # a slug: not taken
    f"{ORIGIN}/events/",
    f"{ORIGIN}/overlay/sample/scoreboard?token={TOKEN}",
    f"{ORIGIN}/overlay/{EVENT}/other?token={TOKEN}",
    f"{ORIGIN}/communities/autona",
    f"{ORIGIN}/admin/events/new",
    f"{ORIGIN}/admin/communities/autona/events",
    f"ftp://hivee.example.com/events/{EVENT}",
    f"https://:443/events/{EVENT}",
    f"https://hivee.example.com:99999/events/{EVENT}",
    "https://www.start.gg/tournament/autona-cup/event/singles",
    "", None, 42,
])
def test_anything_else_is_not_a_hivee_url(url):
    assert HiveeUrl.Parse(url) is None
    assert HiveeUrl.Normalize(url) is None
    assert HiveeUrl.Canonical(url) == url


def test_the_start_gg_forms_are_still_the_start_gg_ones():
    assert tournament.UrlKind(
        "https://www.start.gg/tournament/a/event/b") == tournament.EVENT
    assert tournament.UrlKind(
        "https://www.start.gg/admin/tournament/a/brackets/1") == \
        tournament.ADMIN


@pytest.mark.parametrize("text", [
    OBS_URL,
    repr({"url": OVERLAY_URL, "force": True}),
    f"url={ORIGIN}%2Foverlay%3Ftoken%3D{TOKEN}%26view%3Dtop8",
])
def test_an_old_url_s_token_is_masked_in_a_log_line(text):
    masked = HiveeUrl.Mask(text)
    assert TOKEN not in masked
    assert HiveeUrl.MASK in masked
    assert HiveeUrl.Mask(PAGE) == PAGE


def test_a_refused_url_is_logged_without_its_token(logs):
    service = tournament.TournamentService(provider=None, onMain=None)
    refused = f"{ORIGIN}/overlay/not-an-event/scoreboard?token={TOKEN}"
    assert service.SetTournament(refused) == tournament.INVALID_URL
    assert [m for m in logs if "refusing" in m]
    assert not [m for m in logs if TOKEN in m]


def test_the_web_operations_log_the_url_without_its_token(logs,
                                                          monkeypatch):
    from src import AutonaWebOperations as WebOps
    from src.core.TournamentService import TournamentService

    asked = []
    monkeypatch.setattr(TournamentService, "instance", SimpleNamespace(
        SetTournament=lambda url, **kw: asked.append(url)))
    monkeypatch.setattr(TournamentService, "Load",
                        staticmethod(lambda: {"revision": 3}))
    WebOps.load_tournament(OBS_URL)
    WebOps.set_tournament(OBS_URL)
    assert asked == [OBS_URL, OBS_URL]
    assert len([m for m in logs if "Tournament URL requested" in m]) == 2
    assert not [m for m in logs if TOKEN in m]


def test_the_op_log_masks_an_old_url_s_token_before_the_cut():
    from flask import Flask

    from src import AutonaApiV1 as v1

    app = Flask(__name__)
    body = {"url": OVERLAY_URL, "force": False, "fetchMedia": True}
    with app.test_request_context("/api/v1/tournament", method="POST",
                                  json=body):
        params = v1._safe_params()
    assert TOKEN not in params
    assert "token=***" in params
    long = {"pad": "x" * 280, "url": OVERLAY_URL}
    with app.test_request_context("/api/v1/tournament", method="POST",
                                  json=long):
        params = v1._safe_params()
    assert TOKEN[:8] not in params


# ── the API key ──────────────────────────────────────────────────────────

def test_no_key_no_authorization_header(provider, http):
    provider.GetTournamentData()
    assert http.calls
    for call in http.calls:
        assert "Authorization" not in call["headers"]
        assert call["url"].startswith(f"{ORIGIN}/api/v1/")
        assert call["timeout"]
        # A redirect is not followed (the key would go with it).
        assert call["kwargs"] == {"allow_redirects": False}


def test_the_key_goes_to_its_own_origin_only(http, logs):
    """A key saved for one origin is sent to it as a Bearer header -- not to
    another Hivee's origin, which is asked without one."""
    _saveKey()
    HiveeDataProvider(PAGE, None).GetTournamentData()
    assert http.calls
    assert {call["headers"].get("Authorization") for call in http.calls} == {
        f"Bearer {KEY}"}

    http.calls.clear()
    _saveKey(origin="https://other.example.com")
    HiveeDataProvider(PAGE, None).GetTournamentData()
    assert http.calls
    assert not [c for c in http.calls if "Authorization" in c["headers"]]
    # A local Hivee on another port is another origin too.
    _saveKey(origin="http://localhost:3000")
    assert tournament.TournamentService.HiveeKey(ORIGIN) is None
    assert not [m for m in logs if KEY in m]


def test_a_refused_key_is_warned_about_once_and_is_the_load_s_error(
        fresh, http, logs):
    _saveKey()
    for path in list(http.answers):
        http.answers[path] = 401
    assert fresh.GetTournamentData() == {
        tournament.LOAD_ERROR_KEY: tournament.KEY_REJECTED}
    assert fresh.keyRejected is True
    assert fresh.GetMatch("m-gf") == {}
    fresh.GetTournamentData()
    warned = [m for m in logs if "refused the API key" in m]
    assert len(warned) == 1
    assert not [m for m in logs if KEY in m]
    # Not asked again without the key: a 401 is the key's answer.
    assert all(c["headers"].get("Authorization") == f"Bearer {KEY}"
               for c in http.calls)


def test_a_401_without_a_key_is_an_ordinary_failure(fresh, http, logs):
    """Only a request that sent the key can have it refused."""
    for path in list(http.answers):
        http.answers[path] = 401
    assert fresh.GetTournamentData() == {}
    assert fresh.keyRejected is False
    assert not [m for m in logs if "refused the API key" in m]


def test_a_refused_key_is_not_sent_again_by_the_provider(fresh, http):
    _saveKey()
    for path in list(http.answers):
        http.answers[path] = 401
    fresh.GetTournamentData()
    asked = len(http.calls)
    assert asked == 1
    fresh.GetTournamentData()
    fresh.GetStreamMatchId("x")
    fresh.GetStationMatchsId("st-1")
    assert len(http.calls) == asked
    # Another key saved meanwhile is tried (a key saved reloads anyway).
    _saveKey(key="hv_" + "f" * 40)
    fresh.GetTournamentData()
    assert len(http.calls) == asked + 1


def test_a_redirect_is_not_followed_and_names_the_host(fresh, http, logs):
    _saveKey()
    http.answers[f"/events/{EVENT}"] = _Response(
        301, headers={"Location": "https://elsewhere.example.com/x"})
    assert fresh.GetTournamentData() == {}
    assert http.calls[0]["kwargs"] == {"allow_redirects": False}
    assert len(http.calls) == 1
    assert [m for m in logs if "redirect (301)" in m and "host" in m]
    assert fresh.keyRejected is False


def test_the_stream_names_are_the_names_with_a_key(provider, http):
    """With a key Hivee gives each entrant's stream name: it is the name on
    the board, in the queue and in the player DB."""
    rows = _entrants()
    rows[0]["stream_name"] = "Alpha Stream"
    http.answers[f"/events/{EVENT}/entrants"] = rows
    data = provider.GetMatch("m-gf")
    assert data["p1_name"] == "Alpha Stream"
    assert data["entrants"][0][0]["gamerTag"] == "Alpha Stream"
    assert data["p2_name"] == "Bravo"
    queue = provider.GetStreamQueue()["hivee"]
    assert queue["1"]["team"]["1"]["player"]["1"]["name"] == "Alpha Stream"
    players, _ = hivee.EntrantPlayers(
        _event(), hivee.EntrantIndex(rows), [], "ssbu")
    assert "Alpha Stream" in {p["gamerTag"] for p in players}


# ── the request budget ───────────────────────────────────────────────────

def test_reads_close_together_ask_each_resource_once(provider, http, clock):
    provider.GetMatch("m-gf")
    provider.GetStreamQueue()
    provider.GetStreamMatchId("whatever")
    provider.GetMatch("m-gf")
    asked = http.paths()
    assert len(asked) == len(set(asked))
    assert asked.count(f"/events/{EVENT}/stream-queue") == 1


def test_get_match_asks_nothing_of_its_own(provider, http, clock):
    """The match on stream or queued is answered from the stream queue;
    one on a station from the stations read within LIVE_SECS; another one
    from the matches -- never a request for the match itself. (A grand
    final reads the matches for who came from the losers side.)"""
    provider.GetMatch("m-b1")
    assert f"/events/{EVENT}/matches" not in http.paths()
    provider.GetMatch("m-w21")
    provider.GetMatch("m-gf")
    assert http.paths().count(f"/events/{EVENT}/matches") == 1
    assert not [p for p in http.paths() if p.startswith("/matches/")]


def test_the_etag_is_sent_and_a_304_keeps_the_body(provider, http, clock):
    assert provider.GetStreamMatchId("x") == {"id": "m-gf"}
    clock[0] += provider.LIVE_SECS + 0.1
    assert provider.GetStreamMatchId("x") == {"id": "m-gf"}
    sq = [c for c in http.calls if c["path"].endswith("/stream-queue")]
    assert len(sq) == 2
    assert "If-None-Match" not in sq[0]["headers"]
    assert sq[1]["headers"]["If-None-Match"].startswith('W/"')
    # The 304 counts as a read: kept LIVE_SECS like any answer.
    provider.GetStreamQueue()
    assert len([c for c in http.calls
                if c["path"].endswith("/stream-queue")]) == 2


def test_a_429_is_not_asked_again_during_its_retry_after(provider, http,
                                                         clock, logs):
    path = f"/events/{EVENT}/stream-queue"
    assert provider.GetStreamMatchId("x") == {"id": "m-gf"}
    clock[0] += provider.LIVE_SECS + 0.1
    http.answers[path] = _Seq([_Response(429, headers={"Retry-After": "30"}),
                          _streamQueue(current=None)])
    # The last payload answers meanwhile.
    assert provider.GetStreamMatchId("x") == {"id": "m-gf"}
    asked = len(http.calls)
    clock[0] += 29
    assert provider.GetStreamMatchId("x") == {"id": "m-gf"}
    provider.GetTournamentData()
    assert len(http.calls) == asked
    clock[0] += 1.5
    assert provider.GetStreamMatchId("x") == {"id": "m-b1"}
    assert [m for m in logs if "429" in m]


def test_the_hard_cap_answers_the_last_read_without_asking(
        fresh, http, clock, monkeypatch):
    monkeypatch.setattr(HiveeDataProvider, "BUDGET", 3)
    for _ in range(3):
        assert fresh.GetStreamMatchId("x") == {"id": "m-gf"}
    http.answers[f"/events/{EVENT}/stream-queue"] = _streamQueue(
        current=None)
    assert fresh.GetStreamMatchId("x") == {"id": "m-gf"}
    assert len(http.calls) == 3
    clock[0] += HiveeDataProvider.BUDGET_WINDOW_SECS
    assert fresh.GetStreamMatchId("x") == {"id": "m-b1"}
    assert len(http.calls) == 4


def test_the_key_s_budget_is_the_keyed_one(fresh, http, clock, monkeypatch):
    monkeypatch.setattr(HiveeDataProvider, "BUDGET", 1)
    monkeypatch.setattr(HiveeDataProvider, "KEYED_BUDGET", 3)
    _saveKey()
    for _ in range(4):
        fresh.GetStreamMatchId("x")
    assert len(http.calls) == 3


def test_the_follow_tick_of_three_boards_stays_under_the_limit(
        http, clock):
    """Three boards following for a minute -- every 5 s each asks its set,
    the stream queue and the set on its station or stream, as
    SetFollowService's tick does -- ask Hivee fewer than 60 times (the
    module docstring's estimate: 47 at most)."""
    provider = HiveeDataProvider(PAGE, None)
    boards = [("stream", None), ("station", "st-1"), ("station", "st-2")]
    for tick in range(12):
        for kind, station in boards:
            if kind == "stream":
                found = provider.GetStreamMatchId("any")
            else:
                found = (provider.GetStationMatchsId(station) or [None])[0]
            provider.GetStreamQueue()
            if found:
                provider.GetMatch(found["id"])
            # One board elsewhere follows a match off stream.
            provider.GetMatch("m-w21")
        clock[0] += 5
    assert len(http.calls) <= 47
    assert len(http.calls) < hivee.HiveeDataProvider.BUDGET


def test_a_forced_reload_does_not_give_the_budget_back(
        fresh, http, clock, monkeypatch):
    """The budget is the origin's, not a provider's: 再取得 and a key saved
    or removed (a new provider each) start with what was spent."""
    monkeypatch.setattr(HiveeDataProvider, "BUDGET", 3)
    for _ in range(3):
        assert fresh.GetStreamMatchId("x") == {"id": "m-gf"}
    reloaded = HiveeDataProvider(PAGE, None)
    assert reloaded.GetStreamMatchId("x") == {"id": "m-gf"}
    assert reloaded.GetTournamentData() == {}
    assert len(http.calls) == 3
    clock[0] += HiveeDataProvider.BUDGET_WINDOW_SECS
    reloaded.GetStreamMatchId("x")
    assert len(http.calls) == 4


def test_a_reload_during_a_429_s_wait_asks_nothing(provider, http, clock):
    path = f"/events/{EVENT}/stream-queue"
    assert provider.GetStreamMatchId("x") == {"id": "m-gf"}
    clock[0] += provider.LIVE_SECS + 0.1
    http.answers[path] = _Seq([_Response(429, headers={"Retry-After": "30"}),
                               _streamQueue(current=None)])
    provider.GetStreamMatchId("x")
    asked = len(http.calls)
    clock[0] += 10
    reloaded = HiveeDataProvider(PAGE, None)
    assert reloaded.GetStreamMatchId("x") == {"id": "m-gf"}
    assert reloaded.GetTournamentData() == {}
    assert len(http.calls) == asked
    clock[0] += 21
    assert reloaded.GetStreamMatchId("x") == {"id": "m-b1"}


def test_the_budgets_with_and_without_a_key_are_apart(
        fresh, http, clock, monkeypatch):
    monkeypatch.setattr(HiveeDataProvider, "BUDGET", 1)
    monkeypatch.setattr(HiveeDataProvider, "KEYED_BUDGET", 1)
    fresh.GetStreamMatchId("x")
    _saveKey()
    keyed = HiveeDataProvider(PAGE, None)
    keyed.GetStreamMatchId("x")
    assert len(http.calls) == 2
    keyed.GetStreamMatchId("x")
    assert len(http.calls) == 2


def test_a_reload_asks_again_with_the_etag_kept(provider, http, clock):
    """A new provider's first read asks Hivee (a reload shows what Hivee has
    now), sending the ETag the reads before it kept: a 304 when nothing
    changed."""
    provider.GetStreamMatchId("x")
    reloaded = HiveeDataProvider(PAGE, None)
    assert reloaded.GetStreamMatchId("x") == {"id": "m-gf"}
    sq = [c for c in http.calls if c["path"].endswith("/stream-queue")]
    assert len(sq) == 2
    assert sq[1]["headers"]["If-None-Match"].startswith('W/"')
    # Its own reads after that are its cache's.
    reloaded.GetStreamMatchId("x")
    assert len([c for c in http.calls
                if c["path"].endswith("/stream-queue")]) == 2


def test_a_key_saved_does_not_take_a_payload_read_without_it(
        provider, http, clock):
    """What was read without the key is no fresh answer with it, and its
    ETag is not sent with it."""
    provider.GetStreamMatchId("x")
    _saveKey()
    keyed = HiveeDataProvider(PAGE, None)
    keyed.GetStreamMatchId("x")
    sq = [c for c in http.calls if c["path"].endswith("/stream-queue")]
    assert len(sq) == 2
    assert "If-None-Match" not in sq[1]["headers"]


@pytest.mark.parametrize("phases", [
    (0, 1.7, 3.4), (0, 2.0, 4.0), (0, 0, 0), (0, 4.1, 4.2),
])
def test_boards_ticking_out_of_step_stay_under_the_limit(
        http, clock, phases):
    """Three boards whose 5-second ticks are out of step (each started at
    its own moment) ask each live resource at most once per LIVE_SECS
    whatever the phases: within the module docstring's 47 a minute."""
    provider = HiveeDataProvider(PAGE, None)
    boards = [("stream", None), ("station", "st-1"), ("station", "st-2")]
    start = clock[0]
    ticks = sorted((phase + 5 * n, index)
                   for index, phase in enumerate(phases)
                   for n in range(12) if phase + 5 * n < 60)
    for at, index in ticks:
        clock[0] = start + at
        kind, station = boards[index]
        if kind == "stream":
            found = provider.GetStreamMatchId("any")
        else:
            found = (provider.GetStationMatchsId(station) or [None])[0]
        provider.GetStreamQueue()
        if found:
            provider.GetMatch(found["id"])
        provider.GetMatch("m-w21")
    assert len(http.calls) <= 47
    live = [c["path"].rsplit("/", 1)[-1] for c in http.calls]
    for resource in ("stream-queue", "stations", "matches"):
        assert live.count(resource) <= 60 / HiveeDataProvider.LIVE_SECS


def test_a_waiting_read_outlasts_the_read_it_waits_for():
    """A read under way can take two attempts (each a connect and a read of
    up to the whole timeout) and the retry wait: the reads waiting for it
    wait longer."""
    provider = HiveeDataProvider(PAGE, None)
    worst = 2 * 2 * provider._request_timeout_secs + \
        provider.RETRY_WAIT_SECS
    assert provider._FlightWaitSecs() > worst


def test_reads_of_a_resource_under_way_wait_for_its_answer(monkeypatch):
    """One request per resource at a time, with no lock held while it
    waits for Hivee: a read of the same resource that comes meanwhile takes
    its answer, and a read of another resource goes ahead."""
    release = threading.Event()
    asking = threading.Event()
    waiting = threading.Event()
    fake = _Hivee(_answers())
    paths = []

    def get(url, headers=None, timeout=None, **kwargs):
        paths.append(url[len(API):])
        if url.endswith("/stream-queue"):
            asking.set()
            assert release.wait(5)
        return fake.get(url, headers=headers, timeout=timeout, **kwargs)

    class _Watched(hivee._Flight):
        def __init__(self, *args):
            super().__init__(*args)
            done = self.done
            self.done = SimpleNamespace(
                wait=lambda timeout=None: waiting.set() or done.wait(timeout),
                set=done.set)

    monkeypatch.setattr(hivee.requests, "get", get)
    monkeypatch.setattr(hivee, "_Flight", _Watched)
    monkeypatch.setattr(HiveeDataProvider, "LIVE_SECS", 0)
    provider = HiveeDataProvider(PAGE, None)
    answers = []

    def read():
        answers.append(provider.GetStreamMatchId("x"))

    first = threading.Thread(target=read)
    first.start()
    assert asking.wait(5)
    second = threading.Thread(target=read)
    second.start()
    assert waiting.wait(5)
    # The stations are not held up by the stream queue's request.
    assert provider.GetStationMatchsId("st-1") == [{"id": "m-b1"}]
    release.set()
    first.join(5)
    second.join(5)
    assert answers == [{"id": "m-gf"}] * 2
    assert paths.count(f"/events/{EVENT}/stream-queue") == 1
    assert provider._store.flights == {}


def test_a_reload_does_not_take_an_older_provider_s_read_under_way(
        monkeypatch):
    """A key saved while the provider without it is still asking: the
    provider made for the key does not wait for that read (its 404 would
    be the new load's failure), it asks with the key itself; and the older
    read's answer, coming last, is not recorded as the event's."""
    release = threading.Event()
    asking = threading.Event()
    fake = _Hivee(_answers())
    fake.answers[f"/events/{EVENT}"] = 404
    keyed = _event()

    def get(url, headers=None, timeout=None, **kwargs):
        if url.endswith(f"/events/{EVENT}"):
            if "Authorization" in (headers or {}):
                fake.calls.append({"path": url[len(API):],
                                   "headers": dict(headers)})
                return _Response(200, keyed)
            asking.set()
            assert release.wait(5)
        return fake.get(url, headers=headers, timeout=timeout, **kwargs)

    monkeypatch.setattr(hivee.requests, "get", get)
    older = HiveeDataProvider(PAGE, None)
    answers = []
    first = threading.Thread(
        target=lambda: answers.append(older.GetTournamentData()))
    first.start()
    assert asking.wait(5)
    _saveKey()
    newer = HiveeDataProvider(PAGE, None)
    assert newer.GetTournamentData()["tournamentName"] == "Autona Cup"
    release.set()
    first.join(5)
    assert answers == [{}]
    # The older read's 404 did not replace what the newer one read.
    assert newer._Event()["title"] == "Autona Cup"
    assert newer.GetTournamentData()["tournamentName"] == "Autona Cup"


def test_a_read_under_way_with_another_key_is_not_taken(monkeypatch):
    """Within one generation too: a read asking without the key is not
    waited for by one that has it."""
    release = threading.Event()
    asking = threading.Event()
    fake = _Hivee(_answers())

    def get(url, headers=None, timeout=None, **kwargs):
        if url.endswith("/stream-queue") and \
                "Authorization" not in (headers or {}):
            asking.set()
            assert release.wait(5)
        return fake.get(url, headers=headers, timeout=timeout, **kwargs)

    monkeypatch.setattr(hivee.requests, "get", get)
    provider = HiveeDataProvider(PAGE, None)
    first = threading.Thread(target=lambda: provider.GetStreamMatchId("x"))
    first.start()
    assert asking.wait(5)
    _saveKey()
    assert provider.GetStreamMatchId("x") == {"id": "m-gf"}
    keyedCalls = [c for c in fake.calls
                  if c["headers"].get("Authorization") == f"Bearer {KEY}"]
    assert keyedCalls
    release.set()
    first.join(5)
    assert provider._store.flights == {}


def test_what_was_read_with_a_key_is_not_answered_once_it_is_removed(
        provider, http, clock, monkeypatch):
    """A key removed takes its payloads along: not the last payload of a
    transient failure, nor one past the budget, nor the station names or
    a grand final's matches read with it."""
    _saveKey()
    keyed = HiveeDataProvider(PAGE, None)
    assert keyed.GetStreamMatchId("x") == {"id": "m-gf"}
    assert keyed.GetTournamentData()["tournamentName"] == "Autona Cup"
    keyed.GetStations()
    keyed._Matches()
    SettingsManager.settings.pop(tournament.HIVEE_KEYS_SETTING, None)
    keyless = HiveeDataProvider(PAGE, None)
    for path in list(http.answers):
        http.answers[path] = 503
    assert keyless.GetStreamMatchId("x") is None
    assert keyless.GetTournamentData() == {}
    assert keyless._Cached(hivee.STATIONS, None) is None
    assert keyless._Cached(hivee.MATCHES, None) is None
    assert keyless._Event(maxAge=None) is None
    # Past the budget: nothing of the key's either.
    monkeypatch.setattr(HiveeDataProvider, "BUDGET", 0)
    clock[0] += 60
    assert keyless.GetStreamMatchId("x") is None


def test_a_failed_read_is_kept_a_while(http, clock):
    path = f"/events/{EVENT}/stream-queue"
    http.answers[path] = 500
    provider = HiveeDataProvider(PAGE, None)
    # One read: the 500 and its one retry.
    assert provider.GetStreamMatchId("x") is None
    assert len(http.calls) == 2
    clock[0] += provider.FAILURE_SECS - 0.1
    assert provider.GetStreamQueue() == {}
    assert len(http.calls) == 2
    http.answers[path] = _streamQueue()
    clock[0] += 0.2
    assert provider.GetStreamMatchId("x") == {"id": "m-gf"}
    assert len(http.calls) == 3


@pytest.mark.parametrize("first", [
    hivee.requests.ConnectionError("reset by peer"), 503,
])
def test_a_transient_failure_is_asked_again_once(fresh, http, first):
    http.answers[f"/events/{EVENT}"] = _Seq([first, _event()])
    assert fresh._Event() is not None
    assert len(http.calls) == 2


@pytest.mark.parametrize("answer", [
    404, 401,
    hivee.requests.Timeout("read timed out"),
    hivee.requests.ConnectTimeout("connect timed out"),
])
def test_a_lasting_failure_or_a_timeout_is_not_asked_again(fresh, http,
                                                           answer):
    http.answers[f"/events/{EVENT}"] = _Seq([answer, _event()])
    assert fresh._Event() is None
    assert len(http.calls) == 1


def test_an_answer_that_is_not_the_envelope_is_a_failure(fresh,
                                                         monkeypatch, logs):
    answers = iter([_Response(200, content=b"<html>"),
                    _Response(200, content=b'{"title": "x"}')])
    calls = []
    monkeypatch.setattr(hivee.requests, "get",
                        lambda *a, **kw: calls.append(1) or next(answers))
    assert fresh._Event() is None
    assert fresh._Event() is None
    assert len(calls) == 2
    assert [m for m in logs if "did not answer JSON" in m]
    assert [m for m in logs if "envelope" in m]


def test_no_retry_once_the_app_is_stopping(fresh, http, monkeypatch):
    from src.core.TaskExecutor import TaskExecutor
    stopping = threading.Event()
    monkeypatch.setattr(TaskExecutor, "instance",
                        SimpleNamespace(stopping=stopping))
    real = http.get

    def get(url, headers=None, timeout=None, **kwargs):
        stopping.set()
        return real(url, headers=headers, timeout=timeout, **kwargs)

    http.answers[f"/events/{EVENT}"] = _Seq([503, _event()])
    monkeypatch.setattr(hivee.requests, "get", get)
    assert fresh._Event() is None
    assert len(http.calls) == 1
    # Nothing is asked once stopping.
    assert fresh.GetStreamMatchId("x") is None
    assert len(http.calls) == 1


def test_a_failed_read_raises_none_of_its_url(fresh, http, logs):
    for path in list(http.answers):
        http.answers[path] = hivee.requests.ConnectionError(
            f"Max retries exceeded with url: {API}{path}")
    assert fresh.GetMatch("m-gf") == {}
    assert fresh.GetTournamentData() == {}
    assert fresh.GetStreamQueue() == {}
    assert fresh.GetStations() == []
    with pytest.raises(LookupError) as raised:
        fresh.GetIconURL(strict=True)
    assert raised.value.__cause__ is None
    with pytest.raises(LookupError):
        fresh.GetStations(strict=True)
    with pytest.raises(LookupError):
        fresh.GetStandings(8)
    assert not [m for m in logs if "Max retries" in m]


@pytest.mark.parametrize("failure", [
    503, hivee.requests.Timeout("read timed out"),
    hivee.requests.ConnectionError("reset"),
])
def test_a_transient_failure_answers_the_last_payload(provider, http, clock,
                                                      failure):
    """The follow's state does not flicker through a short outage; a strict
    read still raises."""
    assert provider.GetStreamMatchId("x") == {"id": "m-gf"}
    assert provider.GetTournamentData()["tournamentName"] == "Autona Cup"
    clock[0] += provider.SLOW_SECS + 0.1
    for path in list(http.answers):
        http.answers[path] = failure
    assert provider.GetStreamMatchId("x") == {"id": "m-gf"}
    assert provider.GetTournamentData()["tournamentName"] == "Autona Cup"
    with pytest.raises(LookupError):
        provider.GetIconURL(strict=True)
    # Within FAILURE_SECS too, without asking.
    asked = len(http.calls)
    assert provider.GetStreamMatchId("x") == {"id": "m-gf"}
    assert len(http.calls) == asked


def test_a_lasting_failure_answers_nothing(provider, http, clock):
    """A 404 (the event gone, or made private) is no outage to ride
    through."""
    assert provider.GetTournamentData()["tournamentName"] == "Autona Cup"
    clock[0] += provider.SLOW_SECS + 0.1
    http.answers[f"/events/{EVENT}"] = 404
    assert provider.GetTournamentData() == {}


# ── the characters ───────────────────────────────────────────────────────

def test_the_table_covers_every_hivee_code_once():
    assert sorted(hivee.HIVEE_TO_SSBU) == sorted(HIVEE_CODES)
    assert len(set(hivee.HIVEE_TO_SSBU.values())) == len(HIVEE_CODES)


@pytest.mark.skipif(not HIVEE_CHARACTERS.is_file(),
                    reason="Hivee's source is not next to this checkout")
def test_the_table_is_hivee_s_own_list():
    text = HIVEE_CHARACTERS.read_text(encoding="utf-8")
    pairs = re.findall(
        r"code:\s*'([a-z0-9_]+)',.*?nameEn:\s*'((?:[^'\\]|\\.)*)'", text,
        re.DOTALL)
    hivees = {code: name.replace("\\'", "'") for code, name in pairs}
    assert hivees == hivee.HIVEE_TO_SSBU


@pytest.mark.skipif(not SSBU_CONFIG.is_file(),
                    reason="the SSBU asset pack is not installed here")
def test_the_table_names_the_installed_config_s_characters():
    config = orjson.loads(SSBU_CONFIG.read_bytes())
    keys = set(config["character_to_codename"])
    names = set(hivee.HIVEE_TO_SSBU.values())
    assert names - keys == set()
    assert keys - names == {"Random"}
    assert config["smashgg_game_id"] == hivee.SSBU_STARTGG_ID


def test_the_characters_with_their_colour_as_the_skin(logs):
    characters = [
        {"code": "mario", "name_en": "Mario", "color": 3},
        {"code": "rob", "name_en": "R.O.B.", "color": None},
        {"code": "new_fighter", "name_en": "New Fighter", "color": 9},
        {"code": "nameless", "name_en": None},
        {"code": "luigi", "content": "other_title"},
        "junk",
    ]
    assert hivee.Mains(characters, "ssbu") == {
        "ssbu": [["Mario", 3], ["R.O.B.", 0], ["New Fighter", 0]]}
    assert hivee.Mains([], "ssbu") == {}
    assert hivee.Mains(None, "ssbu") == {}
    assert [m for m in logs if "unknown character" in m]


def test_an_unknown_code_is_warned_about_once(logs):
    for _ in range(3):
        hivee.Characters([{"code": "nope"}, {"code": "mario"},
                          {"code": "other"}])
    warned = [m for m in logs if "unknown character" in m]
    assert len(warned) == 2


def test_the_codename_is_the_loaded_ssbu_game_s(monkeypatch):
    from src.core.GameAssetCatalog import GameAssetCatalog

    def catalog(codename, game, first):
        return SimpleNamespace(
            Current=lambda: SimpleNamespace(codename=codename, game=game),
            GameFromStartGGId=lambda gameid: first)

    monkeypatch.setattr(GameAssetCatalog, "instance", catalog(
        "ssbu_mod", {"smashgg_game_id": 1386}, "ssbu"))
    assert HiveeDataProvider._Codename() == "ssbu_mod"
    monkeypatch.setattr(GameAssetCatalog, "instance", catalog(
        "ssbu_alt", {"smashgg_game_id": 4,
                     "alternate_versions": [{"smashgg_game_id": "1386"}]},
        "ssbu"))
    assert HiveeDataProvider._Codename() == "ssbu_alt"
    monkeypatch.setattr(GameAssetCatalog, "instance", catalog(
        "sf6", {"smashgg_game_id": 43868}, "ssbu"))
    assert HiveeDataProvider._Codename() == "ssbu"
    monkeypatch.setattr(GameAssetCatalog, "instance", None)
    assert HiveeDataProvider._Codename() == "ssbu"


# ── the tournament ───────────────────────────────────────────────────────

def _otherTitle(http):
    """The B bracket (m-b1) made a program of another title, its seats with
    Hivee codes of that title."""
    event = _event()
    event["programs"][2]["content"] = "other_title"
    http.answers[f"/events/{EVENT}"] = event
    matches = _matches()
    b1 = next(m for m in matches if m["id"] == "m-b1")
    b1["slots"] = [_seat("p-i", None, [("mario", 1)]),
                   _seat("p-j", None, [("fox", 2)])]
    http.answers[f"/events/{EVENT}/matches"] = matches
    queue = _streamQueue()
    queue["queue"][0]["match"] = copy.deepcopy(b1)
    http.answers[f"/events/{EVENT}/stream-queue"] = queue


def test_the_characters_of_another_title_s_match_are_not_read(provider,
                                                               http):
    _otherTitle(http)
    data = provider.GetMatch("m-b1")
    assert data["p1_name"] == "India"
    assert "mains" not in data["entrants"][0][0]
    assert "mains" not in data["entrants"][1][0]
    assert data["has_selection_data"] is False
    # An SSBU program's match keeps them.
    gf = provider.GetMatch("m-gf")
    assert gf["entrants"][0][0]["mains"]
    b1 = next(m for m in provider._Matches() if m["id"] == "m-b1")
    assert [s["characters"] for s in b1["slots"]] == [[], []]
    group = provider.GetAnalysisPhaseGroup(f"{P_SUB}#")
    rows = [row for row in group["entrants"] if row]
    assert [row["players"][0]["gamerTag"] for row in rows] == [
        "India", "Juliet"]
    assert all(not row["players"][0]["mains"] for row in rows)


def test_the_tournament_is_the_event(provider):
    assert provider.videogame is None
    assert provider.GetTournamentData() == {
        "tournamentName": "Autona Cup", "eventName": "",
        "address": "1-2-3 Example, Tokyo", "location": "東京都",
        "numEntrants": 10,
        "startAt": 1796086800, "endAt": 1796119200,
        "_videogame": hivee.SSBU_STARTGG_ID}
    assert provider.videogame == hivee.SSBU_STARTGG_ID
    assert provider.GetIconURL() == "https://img.example.com/icon.png"
    assert provider.GetBannerURL(strict=True) == \
        "https://img.example.com/cover.png"
    assert provider.name == "Hivee"


@pytest.mark.parametrize("venue, prefecture, location", [
    ("online", None, "Online"),
    ("online", "東京都", "Online"),
    ("offline", None, ""),
    ("hybrid", "大阪府", "大阪府"),
])
def test_the_place_is_the_prefectures_name(provider, http, venue, prefecture,
                                           location):
    event = _event()
    event["venue_type"] = venue
    event["prefecture_name"] = prefecture
    http.answers[f"/events/{EVENT}"] = event
    assert provider.GetTournamentData()["location"] == location


def test_an_event_of_another_title_selects_no_game(provider, http):
    event = _event()
    for program in event["programs"]:
        program["content"] = "other_title"
    event["venue_address"] = None
    event["cover_image_url"] = None
    http.answers[f"/events/{EVENT}"] = event
    data = provider.GetTournamentData()
    assert "_videogame" not in data and provider.videogame is None
    assert data["address"] == "Autona Hall"
    assert provider.GetBannerURL(strict=True) is None


def test_an_event_hivee_does_not_show_is_no_tournament(fresh, http):
    http.answers[f"/events/{EVENT}"] = 404
    assert fresh.GetTournamentData() == {}


def test_what_hivee_does_not_carry_answers_empty(provider, http):
    assert provider.GetTournamentPhaseGroup(1) == {}
    assert http.calls == []


# ── the set ──────────────────────────────────────────────────────────────

def test_the_match_on_stream_is_a_set_in_the_start_gg_shape(provider):
    data = provider.GetMatch("m-gf")
    entrants = data.pop("entrants")
    assert data == {
        "id": "m-gf",
        "team1score": 1,
        "team2score": 0,
        "round_name": "Grand Final",
        "round_name_en": "Grand Final",
        "tournament_phase": "決勝トーナメント",
        "tournament_pool": "",
        "bracket_type": "DOUBLE_ELIMINATION",
        "p1_name": "Alpha",
        "p2_name": "Bravo",
        "p1_seed": 1,
        "p2_seed": 2,
        "stream": "",
        "station": "配信台",
        "isOnline": False,
        "isPools": False,
        "round": 1,
        # Bravo came from the losers final (its winner_to is the GF).
        "team1losers": False,
        "team2losers": True,
        "bestOf": None,
        "has_selection_data": True,
    }
    alpha, bravo = entrants[0][0], entrants[1][0]
    assert alpha == {
        "gamerTag": "Alpha", "prefix": "", "twitter": "alpha_x",
        "avatar": "https://img.example.com/a-slot.png", "seed": 1,
        "selection_changed": True, "id": "hivee:p-a",
        "mains": {"ssbu": [["Mario", 2], ["Fox", 0]]},
        "filled_in": {"seed": 1, "twitter": "alpha_x",
                      "avatar": "https://img.example.com/a-slot.png",
                      "id": "hivee:p-a"}}
    assert bravo["mains"] == {"ssbu": [["Luigi", 5]]}
    assert bravo["avatar"] == "" and bravo["twitter"] == ""


def test_a_pool_is_named_when_the_program_has_pools(provider):
    data = provider.GetMatch("m-p2")
    assert data["tournament_phase"] == "予選"
    assert data["tournament_pool"] == "Pool 2"
    assert data["isPools"] is True
    assert data["bracket_type"] == "ROUND_ROBIN"


def test_the_round_name_is_translated_with_start_gg_s_spelling(
        provider, monkeypatch):
    from src.Helpers.AutonaLocaleHelper import AutonaLocaleHelper
    from src.TournamentDataProvider.StartGGDataProvider import (
        StartGGDataProvider)

    asked = []
    monkeypatch.setattr(AutonaLocaleHelper, "matchNames", {"x": "y"})
    monkeypatch.setattr(StartGGDataProvider, "TranslateRoundName",
                        staticmethod(lambda name: asked.append(name)
                                     or f"<{name}>"))
    assert hivee.RoundName("Winners Semi Final") == "<Winners Semi-Final>"
    assert hivee.RoundNameEn("Losers Quarter Final") == \
        "Losers Quarter-Final"
    assert hivee.RoundNameEn("準決勝") == ""
    assert asked == ["Winners Semi-Final"]


def test_an_unknown_match_is_none(provider, logs):
    assert provider.GetMatch("m-nope") == {}
    assert [m for m in logs if "not in the event" in m]


def test_a_dq_is_decided_as_start_gg_s():
    match = _match("m-dq", _seat("p-a"), _seat("p-b"), winner="p-a",
                   dq={"participant_id": "p-b", "both": False})
    assert hivee.Scores(match) == [0, -1]
    nothing = _match("m-x", _seat("p-a"), _seat("p-b"), winner="p-b")
    assert hivee.Scores(nothing) == [0, 1]
    entered = _match("m-y", _seat("p-a", 2), _seat("p-b", 1), winner="p-a")
    assert hivee.Scores(entered) == [2, 1]
    assert hivee.Scores(_byId("m-gf")) == [1, 0]


def test_an_update_carries_what_changed_since_the_last_read(http):
    """Per event and match, outside the provider: a player's characters
    are marked changed only when they changed since the last read, the
    seed / X handle / avatar only when filled in since -- across a forced
    reload (a new provider) too."""
    provider = HiveeDataProvider(PAGE, None)
    first = provider.GetMatch("m-gf")
    assert first["has_selection_data"] is True
    again = HiveeDataProvider(PAGE, None).GetMatch("m-gf")
    alpha = again["entrants"][0][0]
    assert again["has_selection_data"] is False
    assert alpha["selection_changed"] is False
    assert "filled_in" not in alpha
    # Alpha picks another colour: changed.
    changed = _streamQueue()
    changed["current_match"]["slots"][0]["characters"][0]["color"] = 4
    http.answers[f"/events/{EVENT}/stream-queue"] = changed
    third = HiveeDataProvider(PAGE, None).GetMatch("m-gf")
    assert third["entrants"][0][0]["selection_changed"] is True
    assert third["entrants"][1][0]["selection_changed"] is False


def test_a_seat_decided_later_is_filled_in(http):
    provider = HiveeDataProvider(PAGE, None)
    gf2 = provider.GetMatch("m-gf2")
    assert gf2["p1_name"] == "" and gf2["has_selection_data"] is False
    assert "filled_in" not in gf2["entrants"][0][0]
    matches = _matches()
    reset = next(m for m in matches if m["id"] == "m-gf2")
    reset["slots"] = [_seat("p-a"), _seat("p-b")]
    http.answers[f"/events/{EVENT}/matches"] = matches
    gf2 = HiveeDataProvider(PAGE, None).GetMatch("m-gf2")
    assert gf2["entrants"][0][0]["filled_in"]["seed"] == 1
    # The reset: both came through the losers side once.
    assert (gf2["team1losers"], gf2["team2losers"]) == (True, True)


def test_the_follow_s_update_writes_only_what_the_provider_marks():
    from src.core.SetFollowService import SetFollowService

    update = SetFollowService._PlayerUpdate
    mains = {"ssbu": [["Mario", 0]]}
    startgg = {"gamerTag": "A", "mains": mains}
    assert update({"has_selection_data": True}, startgg, False) == {
        "mains": mains}
    same = dict(startgg, selection_changed=False)
    assert update({"has_selection_data": True}, same, False) == {}
    filled = dict(same, filled_in={"seed": 2, "twitter": "x"})
    assert update({"has_selection_data": True}, filled, False) == {
        "seed": 2, "twitter": "x"}


# ── the set ids ──────────────────────────────────────────────────────────

def test_a_hivee_match_id_is_a_set_id_and_start_gg_s_stay_numbers():
    from src import AutonaWebOperations as WebOps

    assert WebOps.SetId("123") == 123
    assert WebOps.SetId(" 0F8E2A4C-1B3D-4E5F-8A9B-0C1D2E3F4A5B ") == EVENT
    for bad in ("abc", "", "12-34", None):
        with pytest.raises(ValueError):
            WebOps.SetId(bad)


def test_the_web_s_set_lookups_take_a_hivee_match_id(autonaApp, server,
                                                     monkeypatch):
    import json

    from src.AutonaTournamentDataProvider import AutonaTournamentDataProvider

    asked = []
    monkeypatch.setattr(
        AutonaTournamentDataProvider.instance, "provider",
        SimpleNamespace(url=PAGE, GetMatch=lambda setId: asked.append(
            setId) or {"id": setId}))
    app, socketio = server
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"

    assert client.get(f"/get-match-{EVENT}").get_json() == {"id": EVENT}
    body = client.get(f"/api/v1/sets/{EVENT.upper()}").get_json()
    assert body["data"] == {"id": EVENT}
    assert client.get("/api/v1/sets/42").get_json()["data"] == {"id": 42}

    ws = socketio.test_client(app, flask_test_client=client)
    ws.get_received()
    ws.emit("get_match", json.dumps({"setId": EVENT}), callback=True)
    assert [(item["name"], item["args"]) for item in ws.get_received()] == [
        ("get_match", [{"id": EVENT}])]
    ws.disconnect()
    assert asked == [EVENT, EVENT, 42, EVENT]


# ── the stations and the stream queue ────────────────────────────────────

def test_every_station_and_the_stream_are_rows(provider):
    assert provider.GetStations() == [
        {"type": "station", "id": "st-stream", "identifier": "配信台",
         "stream": "Autona Cup"},
        {"type": "station", "id": "st-1", "identifier": "台 1",
         "stream": ""},
        {"type": "station", "id": "st-2", "identifier": "台 2",
         "stream": ""},
        {"type": "stream", "id": None, "identifier": "Autona Cup",
         "stream": "Autona Cup"},
    ]
    assert provider.GetStations(strict=True) == provider.GetStations()


def test_a_station_s_set_is_the_match_on_it(provider):
    assert provider.GetStationMatchsId("st-1") == [{"id": "m-b1"}]
    assert provider.GetStationMatchsId("st-stream") == [{"id": "m-gf"}]
    assert provider.GetStationMatchsId("st-2") == []
    assert provider.GetStationMatchsId("st-none") == []


def test_the_stream_s_set_is_the_match_on_stream_whatever_its_name(
        fresh, http):
    path = f"/events/{EVENT}/stream-queue"
    assert fresh.GetStreamMatchId("twitch_channel") == {"id": "m-gf"}
    http.answers[path] = _streamQueue(current=None)
    assert fresh.GetStreamMatchId("x") == {"id": "m-b1"}
    http.answers[path] = _streamQueue(current=None, queue=())
    assert fresh.GetStreamMatchId("x") is None


def test_the_stream_queue_is_the_match_on_stream_then_the_queue(provider):
    queue = provider.GetStreamQueue()
    assert list(queue) == ["hivee"]
    sets = queue["hivee"]
    assert list(sets) == ["1", "2"]
    assert sets["1"]["id"] == "m-gf"
    assert sets["2"]["id"] == "m-b1"
    assert sets["1"]["team"]["1"]["player"]["1"]["name"] == "Alpha"
    assert sets["1"]["team"]["1"]["player"]["1"]["twitter"] == "alpha_x"
    assert sets["1"]["team"]["1"]["seed"] == 1
    assert sets["2"]["team"]["1"]["seed"] == 1        # India in the B
    assert sets["2"]["phase"] == "Bトーナメント"
    assert sets["2"]["station"] == "台 1"
    assert set(sets["1"]) == {
        "id", "match", "phase", "pool", "best_of", "best_of_text", "state",
        "team", "station", "event", "isCurrentEvent"}


# ── the phases, the sets, the match list ─────────────────────────────────

def test_the_programs_are_phases_and_their_pools_groups(provider):
    assert provider.GetTournamentPhases() == [
        {"id": P_POOL, "name": "予選", "groups": [
            {"id": f"{P_POOL}#1", "name": "Pool 1",
             "bracketType": "ROUND_ROBIN"},
            {"id": f"{P_POOL}#2", "name": "Pool 2",
             "bracketType": "ROUND_ROBIN"}]},
        {"id": P_MAIN, "name": "決勝トーナメント", "groups": [
            {"id": f"{P_MAIN}#", "name": "",
             "bracketType": "DOUBLE_ELIMINATION"}]},
        {"id": P_SUB, "name": "Bトーナメント", "groups": [
            {"id": f"{P_SUB}#", "name": "",
             "bracketType": "SINGLE_ELIMINATION"}]},
    ]


def test_a_read_that_failed_is_empty_or_raises_when_strict(fresh, http):
    http.answers[f"/events/{EVENT}/matches"] = 500
    assert fresh.GetTournamentPhases() == []
    assert fresh.GetMatches() == []
    assert fresh.GetAnalysisPhaseGroup(f"{P_MAIN}#") == {
        "entrants": [], "sets": {}, "progressionsOut": []}
    for call in (lambda: fresh.GetTournamentPhases(strict=True),
                 lambda: fresh.GetMatches(strict=True),
                 lambda: fresh.GetAnalysisPhaseGroup(f"{P_MAIN}#",
                                                     strict=True)):
        with pytest.raises(LookupError):
            call()


def test_the_sets_of_a_group_unfinished_unless_asked(provider):
    group = f"{P_MAIN}#"
    unfinished = provider.GetMatches(phaseGroupIds=[group])
    # The reset with no one seated is never listed.
    assert [s["id"] for s in unfinished] == ["m-gf"]
    every = provider.GetMatches(getFinished=True, phaseGroupIds=[group])
    assert [s["id"] for s in every] == [
        "m-w21", "m-w22", "m-w31", "m-l11", "m-l12", "m-l21", "m-l22",
        "m-l31", "m-l41", "m-gf"]
    assert provider.GetMatches(phaseGroupIds=["nope"]) == []
    listed = every[0]
    assert listed["p1_name"] == "Alpha" and listed["p1_seed"] == 1
    assert listed["entrants"][0][0]["id"] == "hivee:p-a"
    # Listing remembers nothing: loading it afterwards marks its fields.
    assert "filled_in" not in listed["entrants"][0][0]
    assert provider.GetMatch("m-w21")["entrants"][0][0]["filled_in"]


def test_the_match_list_reads_a_group_as_a_start_gg_phase_group(provider):
    group = provider.GetAnalysisPhaseGroup(f"{P_MAIN}#")
    assert sorted(group["sets"], key=int) == [
        "-4", "-3", "-2", "-1", "2", "3", "4", "5"]
    assert [p["players"][0]["gamerTag"] for p in group["entrants"]] == [
        "Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf",
        "Hotel"]
    w21, w22 = group["sets"]["2"]
    assert w21["id"] == "m-w21" and w21["score"] == [2, 1]
    assert w21["finished"] is True
    assert w21["fullRoundText"] == "Winners Semi Final"
    assert [s["seedNum"] for s in w21["slots"]] == [1, 4]
    wf, = group["sets"]["3"]
    assert [(s["prereqType"], s["prereqId"], s["prereqPlacement"])
            for s in wf["slots"]] == [("set", "m-w21", 1),
                                      ("set", "m-w22", 1)]
    lr2a, lr2b = group["sets"]["-2"]
    # Losers QF: the loser of a winners semi, the winner of a losers R1.
    assert [(s["prereqId"], s["prereqPlacement"]) for s in lr2a["slots"]] \
        == [("m-w22", 2), ("m-l11", 1)]
    assert [(s["prereqId"], s["prereqPlacement"]) for s in lr2b["slots"]] \
        == [("m-w21", 2), ("m-l12", 1)]
    gf, = group["sets"]["4"]
    assert gf["finished"] is False
    assert group["sets"]["5"][0]["id"] == "m-gf2"
    alpha = group["entrants"][0]["players"][0]
    assert alpha["mains"] == {"ssbu": [["Mario", 2], ["Fox", 0]]}
    # The rounds named as the set list names them (RoundName): the
    # Statistics page's match list and the scoreboard's alike.
    listed = {s["id"]: s["round_name"]
              for s in provider.GetMatches(getFinished=True)}
    named = [(s["id"], s["fullRoundText"]) for sets in group["sets"].values()
             for s in sets if s["id"] in listed]
    assert len(named) > 1
    assert named == [(id_, listed[id_]) for id_, _ in named]


def test_a_group_s_pool_and_its_unseeded_players(provider):
    group = provider.GetAnalysisPhaseGroup(f"{P_POOL}#1")
    assert list(group["sets"]) == ["1"]
    # No seed in the pools: numbered in order of appearance.
    assert [s["seedNum"] for s in group["sets"]["1"][0]["slots"]] == [1, 2]
    assert [p["players"][0]["gamerTag"] for p in group["entrants"]] == [
        "Alpha", "Bravo"]


def test_the_last_sets_are_the_player_s_decided_sets_latest_first(provider):
    answered = []
    provider.GetLastSets("hivee:p-c", "2",
                         SimpleNamespace(emit=answered.append))
    rows = answered[0]["last_sets"]
    assert answered[0]["playerNumber"] == "2"
    assert [r["round_name"] for r in rows] == [
        "Losers Final", "Losers Semi Final", "Losers Quarter Final",
        "Winners Semi Final", "Round 1"]
    lf = rows[0]
    assert lf == {
        "phase_id": "", "phase_name": "決勝トーナメント",
        "round_name": "Losers Final",
        "player1_score": 1, "player1_seed": 3, "player1_team": "",
        "player1_name": "Charlie",
        "player2_score": 2, "player2_seed": 2, "player2_team": "",
        "player2_name": "Bravo"}
    assert rows[-1]["phase_id"] == "2" and rows[-1]["player1_seed"] == 0


def test_the_last_sets_of_no_hivee_player_ask_nothing(provider, http):
    answered = []
    provider.GetLastSets(12345, "1", SimpleNamespace(emit=answered.append))
    assert answered == [{"playerNumber": "1", "last_sets": []}]
    assert http.calls == []


def test_a_hivee_player_id_never_reaches_start_gg_s_statistics(autonaApp):
    from src.AutonaTournamentDataProvider import AutonaTournamentDataProvider

    asked = []
    adapter = AutonaTournamentDataProvider()
    adapter.provider = SimpleNamespace(
        name="StartGG",
        GetRecentSets=lambda **kw: asked.append("recent"),
        GetLastSets=lambda **kw: asked.append("last"),
        GetPlayerHistoryStandings=lambda **kw: asked.append("history"))
    answered = []
    reply = SimpleNamespace(emit=answered.append)
    adapter.GetLastSets(reply, "hivee:p-a", "1")
    adapter.GetPlayerHistoryStandings(reply, "hivee:p-a", "2", 1386)
    assert asked == []
    assert answered[0] == {"playerNumber": "1", "last_sets": []}
    assert AutonaTournamentDataProvider._ForeignId(
        HiveeDataProvider(PAGE, None), "hivee:p-a") is False


# ── the entrants ─────────────────────────────────────────────────────────

def test_the_entrants_land_in_the_player_db_without_their_ids(
        provider, monkeypatch, tmp_path):
    """The participants with a name, once each, into the player DB as
    start.gg's entrants are -- seed, X handle, avatar, characters (the
    registered ones, else the ones played), no id, the DB's own SSBU mains
    kept -- saved with no participant id, made the name candidates and the
    stream title's top entrants. A team is not a player."""
    import json

    from src.AutonaPlayerDB import AutonaPlayerDB
    from src.core.PlayerDB import PlayerDB
    from src.core.StreamService import StreamService

    db = PlayerDB(path=str(tmp_path / "local_players.json"),
                  legacyCsvPath=str(tmp_path / "none.csv"))
    db.database["Alpha"] = {"gamerTag": "Alpha", "id": [11, 22],
                            "mains": {"ssbu": [["Peach", 3]]}}
    db.database["India"] = {"gamerTag": "India", "seed": 9, "mains": "{}"}
    monkeypatch.setattr(PlayerDB, "instance", db)
    candidates, top = [], []
    monkeypatch.setattr(
        AutonaPlayerDB, "SetTournamentPlayers",
        staticmethod(lambda tags, cancel_event=None: candidates.append(tags)))
    monkeypatch.setattr(StreamService, "instance", SimpleNamespace(
        SetTopEntrants=lambda entrants, cancelled=None: top.append(entrants)))
    monkeypatch.setattr(HiveeDataProvider, "_Codename",
                        staticmethod(lambda: "ssbu"))
    # The matches read: Bravo's characters come from them.
    provider.GetMatches()

    provider._EntrantsJob(cancel_event=threading.Event())

    assert candidates == [set(NAMES.values())]
    assert [e["gamerTag"] for e in top[0]][:3] == ["Alpha", "India",
                                                   "Bravo"]
    alpha = db.Get("Alpha")
    assert alpha["id"] == [11, 22]
    assert alpha["seed"] == 1 and alpha["twitter"] == "alpha_x"
    assert alpha["avatar"] == "https://img.example.com/a.png"
    assert alpha["mains"] == {"ssbu": [["Peach", 3]]}
    assert db.Get("Bravo")["mains"] == {"ssbu": [["Luigi", 0]]}
    assert db.Get("India")["seed"] == 1
    assert "mains" not in db.Get("Delta")
    assert not db.Contains("Team Zulu")
    saved = (tmp_path / "local_players.json").read_text(encoding="utf-8")
    for pid in NAMES:
        assert f'"{pid}"' not in saved
    assert {p["gamerTag"] for p in json.loads(saved)} == set(NAMES.values())

    stopped = threading.Event()
    stopped.set()
    candidates.clear()
    provider._EntrantsJob(cancel_event=stopped)
    assert candidates == []


def test_no_entrants_leaves_the_whole_player_db_as_the_candidates(
        fresh, http, monkeypatch):
    from src.AutonaPlayerDB import AutonaPlayerDB
    from src.core.PlayerDB import PlayerDB

    http.answers[f"/events/{EVENT}/entrants"] = 404
    monkeypatch.setattr(PlayerDB, "instance", SimpleNamespace(
        AddPlayers=lambda *a, **kw: pytest.fail("no players to add")))
    monkeypatch.setattr(
        AutonaPlayerDB, "SetTournamentPlayers",
        staticmethod(lambda *a, **kw: pytest.fail("no candidates")))
    fresh._EntrantsJob(cancel_event=threading.Event())


def test_the_entrants_job_starts_once_the_filter_is_dropped(provider,
                                                            monkeypatch):
    from src.AutonaPlayerDB import AutonaPlayerDB
    from src.core.TaskExecutor import TaskExecutor

    cleared, submitted = [], []
    monkeypatch.setattr(AutonaPlayerDB, "ClearTournamentPlayers",
                        staticmethod(lambda: cleared.append(1)))
    monkeypatch.setattr(TaskExecutor, "instance", SimpleNamespace(
        submit=lambda fn, **kw: submitted.append((fn, kw))))
    cancel = threading.Event()
    provider.GetEntrants(cancel_event=cancel)
    assert cleared == [1]
    assert [(fn.__name__, kw) for fn, kw in submitted] == [(
        "_EntrantsJob", {"cancel_event": cancel,
                         "task_name": "Hivee entrants"})]


def test_the_adapter_loads_a_hivee_url_with_this_provider(autonaApp,
                                                          monkeypatch):
    from src.AutonaTournamentDataProvider import AutonaTournamentDataProvider
    adapter = AutonaTournamentDataProvider()
    for name in ("GetTournamentData", "GetTournamentPhases",
                 "_StartEntrants", "_ForgetAnalysis", "_ForgetSetSelection"):
        monkeypatch.setattr(adapter, name, lambda *a, **kw: None)
    assert adapter.LoadTournament(PAGE) is True
    assert isinstance(adapter.provider, HiveeDataProvider)
    assert adapter.provider.target == HiveeUrl.HiveeTarget(ORIGIN, EVENT, "")

    selected = []
    adapter.selectGameFromStartGGId = selected.append
    adapter.SetGameFromProvider()
    assert selected == []
    adapter.provider.videogame = hivee.SSBU_STARTGG_ID
    adapter.SetGameFromProvider()
    assert selected == [hivee.SSBU_STARTGG_ID]


# ── the Top 8 ────────────────────────────────────────────────────────────

def test_the_top8_is_the_double_elimination_program_s(provider):
    players, matches = provider.GetTop8()
    names = {slot: player["name"] for slot, player in players.items()}
    assert sorted(names.values()) == sorted(
        NAMES[p] for p in ("p-a", "p-b", "p-c", "p-d", "p-e", "p-f", "p-g",
                           "p-h"))
    assert set(matches) >= {"wsf1", "wsf2", "wf", "lqf1", "lqf2", "lsf",
                            "lf", "gf"}
    assert sorted(matches["wf"]["score"]) == [1, 2]


def test_the_top8_follows_the_url_s_double_elimination_program():
    assert hivee.Top8Program(_event(), _matches(), P_MAIN)["id"] == P_MAIN
    # The URL names a program that is no double elimination: the last one.
    assert hivee.Top8Program(_event(), _matches(), P_SUB)["id"] == P_MAIN
    assert hivee.Top8Program(_event(), [], "") is None


def test_no_double_elimination_is_no_top8(provider, http):
    http.answers[f"/events/{EVENT}/matches"] = [
        m for m in _matches() if m["program_id"] != P_MAIN]
    assert provider.GetTop8() is None
    # Read, but no Top 8: None even when strict.
    assert provider.GetTop8(strict=True) is None


@pytest.mark.parametrize("path", [f"/events/{EVENT}",
                                  f"/events/{EVENT}/matches"])
def test_a_top8_that_could_not_be_read_raises_when_strict(fresh, http, path):
    http.answers[path] = 404
    assert fresh.GetTop8() is None
    with pytest.raises(LookupError):
        fresh.GetTop8(strict=True)


def test_no_phase_group_of_start_gg_s_shape_strict_or_not(provider, http):
    assert provider.GetTournamentPhaseGroup("x") == {}
    assert provider.GetTournamentPhaseGroup("x", strict=True) == {}
    assert http.calls == []


def test_the_top8_lands_in_the_state_through_the_import(autonaApp, provider,
                                                        monkeypatch):
    from src.core import Top8Service
    from src.core.StateManager import StateManager
    from tests.conftest import HARNESS_GAME

    autonaApp.loadCharacters()
    monkeypatch.setattr(HiveeDataProvider, "_Codename",
                        staticmethod(lambda: HARNESS_GAME))
    saved = copy.deepcopy(StateManager.Get("top8"))
    try:
        assert Top8Service.ImportFromProvider(provider) is True
        autonaApp.settle()
        names = {StateManager.Get(f"top8.players.{n}.name")
                 for n in range(1, 9)}
        assert "Alpha" in names and "Hotel" in names
    finally:
        if saved is not None:
            StateManager.Set("top8", saved)
        autonaApp.settle()


# ── the standings ────────────────────────────────────────────────────────

def test_the_standings_are_the_main_program_s(provider, http):
    standings = provider.GetStandings(6)
    assert [s["placement"] for s in standings] == [1, 2, 3, 4, 5, 5]
    assert standings[0] == {"placement": 1, "players": [{
        "gamerTag": "Alpha", "prefix": "", "twitter": "alpha_x",
        "avatar": "https://img.example.com/a.png",
        "mains": {"ssbu": [["Mario", 2], ["Fox", 0]]}}]}
    assert f"/programs/{P_MAIN}/standings" in http.paths()


def test_the_main_program_is_the_one_fed_from_the_top():
    event = _event()
    assert hivee.MainProgram(event)["id"] == P_MAIN
    assert hivee.MainProgram(event, named=P_SUB)["id"] == P_SUB
    event["programs"] = [p for p in event["programs"] if p["id"] != P_MAIN]
    assert hivee.MainProgram(event)["id"] == P_POOL
    for program in event["programs"]:
        program["format"] = "matchmaking"
    assert hivee.MainProgram(event) is None


def test_no_standings_yet_is_empty_and_a_failure_raises(fresh, http):
    http.answers[f"/programs/{P_MAIN}/standings"] = dict(_standings(),
                                                         rows=[])
    assert fresh.GetStandings(8) == []
    http.answers[f"/programs/{P_MAIN}/standings"] = 500
    with pytest.raises(LookupError):
        fresh.GetStandings(8)


# ── on the board ─────────────────────────────────────────────────────────

def test_the_set_lands_on_the_board_through_the_core(autonaApp, provider,
                                                     monkeypatch):
    from tests.conftest import HARNESS_GAME, apply_set

    autonaApp.loadCharacters()
    board = autonaApp.ready(1)
    monkeypatch.setattr(HiveeDataProvider, "_Codename",
                        staticmethod(lambda: HARNESS_GAME))
    data = provider.GetMatch("m-gf")
    data.update({"overwrite": True, "no_mains": False})
    apply_set(board, data)
    autonaApp.settle()

    team = f"score.{board}.team"
    assert autonaApp.get(f"{team}.1.player.1.name") == "Alpha"
    assert autonaApp.get(f"{team}.2.player.1.name") == "Bravo"
    assert autonaApp.get(f"{team}.1.score") == 1
    assert autonaApp.get(f"{team}.2.losers") is True
    assert autonaApp.get(f"{team}.1.player.1.seed") == 1
    assert autonaApp.get(f"{team}.1.player.1.twitter") == "alpha_x"
    assert autonaApp.get(f"score.{board}.match_en") == "Grand Final"
    bravo = autonaApp.get(f"{team}.2.player.1.character") or {}
    assert [c.get("name") for c in bravo.values()][:1] == ["Luigi"]


def _firstSkin(autonaApp, slot):
    rows = list((autonaApp.get(f"{slot}.character") or {}).values())
    return rows[0].get("skin") if rows else None


def test_an_update_keeps_a_picked_skin_until_the_characters_change(
        autonaApp, http, monkeypatch):
    from src.core.PlayerService import PlayerService
    from tests.conftest import HARNESS_GAME, apply_set

    autonaApp.loadCharacters()
    board = autonaApp.ready(1)
    monkeypatch.setattr(HiveeDataProvider, "_Codename",
                        staticmethod(lambda: HARNESS_GAME))
    bravo = f"score.{board}.team.2.player.1"
    data = HiveeDataProvider(PAGE, None).GetMatch("m-gf")
    data.update({"overwrite": True, "no_mains": False})
    apply_set(board, data)
    autonaApp.settle()
    assert PlayerService(bravo).EditCharacter(1, skin=2) is None
    autonaApp.settle()
    assert _firstSkin(autonaApp, bravo) == 2

    data = HiveeDataProvider(PAGE, None).GetMatch("m-gf")
    assert data["has_selection_data"] is False
    data.update({"overwrite": False, "no_mains": False})
    apply_set(board, data)
    autonaApp.settle()
    assert _firstSkin(autonaApp, bravo) == 2
