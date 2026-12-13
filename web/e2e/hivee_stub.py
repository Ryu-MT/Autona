"""A stand-in for Hivee's public API v1, for the scenario tests
(docs/qa/scenarios/hivee-stub-ops.md) and tests/test_hivee_stub.py.

Not a test module (pytest collects only tests/test_*.py) and not shipped
(packaging/autona.spec follows main.py's imports; scripts/gen_release.ps1
copies web/build only). Standard library only.

It serves one made-up public event -- made-up players only, no real event's
data -- on 127.0.0.1 and a free port, in the shape
src/TournamentDataProvider/HiveeDataProvider.py reads (Hivee's
src/lib/public-api/serialize.ts and schemas.ts): ``{"data": ...}`` with a
weak ETag of the body (a request sending it back gets a 304), no key, no
pages. The tournament URL to set in Autona is ``{url}/events/{event}``
(core/HiveeUrl.py takes plain http on this PC).

    GET /api/v1/events/{event}                  the event and its programs
    GET /api/v1/events/{event}/entrants
    GET /api/v1/events/{event}/matches          ?program= ?state=a,b
    GET /api/v1/events/{event}/stations
    GET /api/v1/events/{event}/stream-queue
    GET /api/v1/programs/{program}/standings
    GET /_stub/img/icon.png | cover.png         the community icon, the cover
    GET /_stub/state                            the phase, shape, scores, and
                                                the requests counted per path
    POST /_stub/phase   {"phase": ...}          as the stdin command
    POST /_stub/score   {"match", "a", "b"}     as the stdin command

The event: the programs "レート戦" (matchmaking, 14 entrants) and
"決勝トーナメント" (double elimination of the rate's top 8, grand final
reset played), one stream station "BST". The bracket has one of two shapes
(``--shape``), both laid out by Hivee's planDoubleElim
(src/lib/tournament/double-elim.ts) and named by bracket-sheet.ts:

    top8   (default) losersStart 4, losersEntryRound 1 -- what Hivee makes
           of 8 entrants (defaultLosersStart(8)): no winners round 1; the
           seeds 5-8 start from the losers side. 11 matches (W2-1 W2-2 W3-1
           L1-1 L1-2 L2-1 L2-2 L3-1 L4-1 GF) plus the grand final reset
    full   losersStart 0 -- all 8 start on the winners side: 14 matches
           (the top8 ones and W1-1..W1-4) plus the reset

The reset (GF2) exists only once the grand final is over and the losers
side's finalist (seat b) won it: Hivee makes it at that decision (the
comment at the top of double-elim.ts), so no match of it is listed before.

Its progress is a phase (the same ones in both shapes):

    before    no match; the programs not started
    during    the rate over; the bracket under way: Losers Quarter Final
              L2-2 on BST at 1-0, Winners Final W3-1 queued
    during2   the same, L2-2 at 1-1 (the score moved once)
    during3   L2-2 over 1-2; W3-1 on BST at 0-0, Losers Semi Final L3-1
              queued (the match on stream changed)
    after     every match over; the final standings

Protocol, one line each on stdout (as web/e2e/headless_server.py's):

    HIVEE_STUB_READY {"url": ..., "event": ..., "phase": ..., "shape": ...}
    HIVEE_STUB_PHASE {"phase": ...}
    HIVEE_STUB_SCORE {"match": ..., "a": ..., "b": ...}
    HIVEE_STUB_ERROR <reason>
    HIVEE_STUB_STOPPED {}

stdin commands: ``phase <name>`` (the scores set by ``score`` dropped),
``score <match code or id> <a> <b>`` (a match's two scores as entered on
Hivee, until the next phase), ``stop``. It also stops at the end of stdin,
so a caller that dies stops it.
"""
import argparse
import base64
import datetime
import hashlib
import json
import re
import struct
import sys
import threading
import zlib
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

EVENT_ID = "5ab5ab00-0000-4000-8000-000000000001"
COMMUNITY_ID = "5ab5ab00-0000-4000-8000-0000000000c1"
P_RATE = "5ab5ab00-0000-4000-8000-0000000000a1"
P_FINAL = "5ab5ab00-0000-4000-8000-0000000000a2"
ST_BST = "5ab5ab00-0000-4000-8000-0000000000b1"
STREAM_URL = "https://stream.example.com/stub"

PHASES = ("before", "during", "during2", "during3", "after")
MATCH_STATES = ("pending", "ready", "called", "in_progress", "completed")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-"
                   r"[0-9a-f]{12}$", re.IGNORECASE)

# The entrants, best rate rank first (the rate's top 8 are the bracket's
# seeds 1-8): (name, SSBU code, Japanese name, English name, colour).
# Made-up names (plants), each with its own first two letters.
PLAYERS = [
    ("Aster", "mario", "マリオ", "Mario", 0),
    ("Birch", "fox", "フォックス", "Fox", 1),
    ("Cedar", "link", "リンク", "Link", 2),
    ("Dahlia", "peach", "ピーチ", "Peach", 3),
    ("Elm", "pikachu", "ピカチュウ", "Pikachu", 4),
    ("Fern", "samus", "サムス", "Samus", 5),
    ("Gorse", "kirby", "カービィ", "Kirby", 6),
    ("Hazel", "marth", "マルス", "Marth", 7),
    ("Iris", "ness", "ネス", "Ness", 0),
    ("Juniper", "yoshi", "ヨッシー", "Yoshi", 1),
    ("Kale", "luigi", "ルイージ", "Luigi", 2),
    ("Laurel", "zelda", "ゼルダ", "Zelda", 3),
    ("Maple", "sheik", "シーク", "Sheik", 4),
    ("Nettle", "wolf", "ウルフ", "Wolf", 5),
]
BRACKET_SIZE = 8


def EntrantId(index):
    """The participant id of PLAYERS[index]."""
    return f"5ab5ab00-0000-4000-8000-0000000e{index + 1:04d}"


def UserId(index):
    return f"5ab5ab00-0000-4000-8000-0000000f{index + 1:04d}"


# The double elimination of 8 as Hivee lays it out (planDoubleElim; the
# labels and codes of bracket-sheet.ts): (code, bracket, round, match number,
# round label, seat a, seat b, winner to, loser to, on stream). A seat is
# ("seed", n) or filled through another match's winner_to / loser_to
# ((code, seat)). The grand final reset takes the grand final's two seats
# when its seat b won it (no link, as Hivee's). Round numbers are the
# database's: with no winners round 1 (top8) the winners rounds are 2 and 3
# (the labels count from the first that exists, the codes do not).
_WINNERS = [
    ("W2-1", "winners", 2, 1, "Winners Semi Final", None, None,
     ("W3-1", "a"), ("L2-2", "a"), True),
    ("W2-2", "winners", 2, 2, "Winners Semi Final", None, None,
     ("W3-1", "b"), ("L2-1", "a"), False),
    ("W3-1", "winners", 3, 1, "Winners Final", None, None,
     ("GF", "a"), ("L4-1", "a"), True),
]
_LOSERS_LATER = [
    ("L2-1", "losers", 2, 1, "Losers Quarter Final", None, None,
     ("L3-1", "a"), None, False),
    ("L2-2", "losers", 2, 2, "Losers Quarter Final", None, None,
     ("L3-1", "b"), None, True),
    ("L3-1", "losers", 3, 1, "Losers Semi Final", None, None,
     ("L4-1", "b"), None, True),
    ("L4-1", "losers", 4, 1, "Losers Final", None, None,
     ("GF", "b"), None, True),
    ("GF", "grand_final", 1, 1, "Grand Final", None, None, None, None,
     True),
    ("GF2", "grand_final", 2, 1, "Grand Final Reset", None, None, None,
     None, True),
]

SHAPES = ("top8", "full")
DEFAULT_SHAPE = "top8"

# top8: losersStart 4. Seeds 5-8 are the losers side's starters (the larger
# seed of each winners round 1 pairing 1-8 / 4-5 / 2-7 / 3-6, written into
# losers round 1's seats a, b: 8 and 5, 7 and 6); seeds 1, 4 / 2, 3 meet in
# winners round 2.
_TOP8 = [
    ("W2-1", "winners", 2, 1, "Winners Semi Final", ("seed", 1),
     ("seed", 4), ("W3-1", "a"), ("L2-2", "a"), True),
    ("W2-2", "winners", 2, 2, "Winners Semi Final", ("seed", 2),
     ("seed", 3), ("W3-1", "b"), ("L2-1", "a"), False),
    _WINNERS[2],
    ("L1-1", "losers", 1, 1, "Losers Round 1", ("seed", 8), ("seed", 5),
     ("L2-1", "b"), None, False),
    ("L1-2", "losers", 1, 2, "Losers Round 1", ("seed", 7), ("seed", 6),
     ("L2-2", "b"), None, False),
] + _LOSERS_LATER

# full: losersStart 0. Winners round 1 as planSingleElim places the seeds;
# its losers fill losers round 1.
_FULL = [
    ("W1-1", "winners", 1, 1, "Winners Quarter Final", ("seed", 1),
     ("seed", 8), ("W2-1", "a"), ("L1-1", "a"), False),
    ("W1-2", "winners", 1, 2, "Winners Quarter Final", ("seed", 4),
     ("seed", 5), ("W2-1", "b"), ("L1-1", "b"), False),
    ("W1-3", "winners", 1, 3, "Winners Quarter Final", ("seed", 2),
     ("seed", 7), ("W2-2", "a"), ("L1-2", "a"), False),
    ("W1-4", "winners", 1, 4, "Winners Quarter Final", ("seed", 3),
     ("seed", 6), ("W2-2", "b"), ("L1-2", "b"), False),
    ("W2-1", "winners", 2, 1, "Winners Semi Final", None, None,
     ("W3-1", "a"), ("L2-2", "a"), True),
    ("W2-2", "winners", 2, 2, "Winners Semi Final", None, None,
     ("W3-1", "b"), ("L2-1", "a"), False),
    _WINNERS[2],
    ("L1-1", "losers", 1, 1, "Losers Round 1", None, None,
     ("L2-1", "b"), None, False),
    ("L1-2", "losers", 1, 2, "Losers Round 1", None, None,
     ("L2-2", "b"), None, False),
] + _LOSERS_LATER

FINALS = {"top8": _TOP8, "full": _FULL}

# Every code of either shape in one order: an id is made from it, so a
# match has the same id in both shapes.
ALL_CODES = [row[0] for row in _FULL]


def Rows(shape):
    return FINALS[shape]


def Codes(shape):
    return [row[0] for row in FINALS[shape]]


# Each match's result when it is over: (score a, score b) -- the side with
# more won. The same cast in both shapes (Cedar champion after the reset,
# Aster the runner-up, Birch 3rd, Gorse 4th); only the opening differs.
_RESULTS_LATER = {
    "W2-2": (0, 2), "W3-1": (3, 2),
    "L1-1": (0, 2), "L1-2": (2, 1), "L2-1": (2, 0), "L2-2": (1, 2),
    "L3-1": (2, 1), "L4-1": (3, 1),
    "GF": (2, 3), "GF2": (1, 3),
}
RESULTS = {
    "top8": {**_RESULTS_LATER, "W2-1": (2, 0)},
    "full": {**_RESULTS_LATER, "W2-1": (2, 1), "W1-1": (2, 0),
             "W1-2": (1, 2), "W1-3": (2, 1), "W1-4": (2, 0)},
}

# What is still to play while the bracket is under way ("during"): the
# losers quarter final L2-2 (on BST), then the winners final, the losers
# semi final and later.
_NOT_YET = ("L2-2", "W3-1", "L3-1", "L4-1", "GF", "GF2")


def Progress(shape, phase):
    """{"done", "live", "queue"} of `phase`: the matches over, the match on
    stream with its scores so far, and the stream queue after it."""
    codes = Codes(shape)
    during = tuple(c for c in codes if c not in _NOT_YET)
    return {
        "before": {"done": (), "live": None, "queue": ()},
        "during": {"done": during, "live": ("L2-2", 1, 0),
                   "queue": ("W3-1",)},
        "during2": {"done": during, "live": ("L2-2", 1, 1),
                    "queue": ("W3-1",)},
        "during3": {"done": during + ("L2-2",), "live": ("W3-1", 0, 0),
                    "queue": ("L3-1",)},
        "after": {"done": tuple(codes), "live": None, "queue": ()},
    }[phase]


# The rate (matchmaking): who met whom (indices into PLAYERS; the first
# one won), played before the bracket.
RATE_PAIRS = ([(i, i + 1) for i in range(len(PLAYERS) - 1)]
              + [(i, i + 3) for i in range(0, 12, 2)])

_BASE_TIME = datetime.datetime(2026, 12, 20, 5, 0,
                               tzinfo=datetime.timezone.utc)


def _Time(minutes):
    moment = _BASE_TIME + datetime.timedelta(minutes=minutes)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def MatchId(code):
    """A bracket match's id (its code), or a rate match's ("R<n>")."""
    if code.startswith("R"):
        return f"5ab5ab00-0000-4000-8000-0000000d{int(code[1:]):04d}"
    return f"5ab5ab00-0000-4000-8000-0000000c{ALL_CODES.index(code) + 1:04d}"


# ── the payloads ────────────────────────────────────────────────────────

def _Program(pid, title, fmt, state, *, feeder=None, started=None,
             ended=None):
    return {
        "id": pid, "title": title, "content": "smash_sp", "format": fmt,
        "entry_mode": "progression" if feeder else "auto",
        "feeder": feeder, "startgg_event_slug": None, "pool_count": 1,
        "state": state, "starts_at": None, "ends_at": None,
        "started_at": started, "ended_at": ended}


def Event(phase, origin):
    rateState, finalState = {
        "before": ("before", "before"), "after": ("ended", "ended"),
    }.get(phase, ("ended", "running"))
    started = phase != "before"
    return {
        "id": EVENT_ID, "url": f"{origin}/events/{EVENT_ID}",
        "title": "Autona スタブ杯 #1", "status": "published",
        "progress": {"before": "before", "after": "ended"}.get(phase,
                                                              "live"),
        "starts_at": _Time(0), "ends_at": _Time(360),
        "venue_type": "offline", "venue": "スタブ会場",
        "venue_address": "東京都千代田区架空町 1-2-3", "country": "jp",
        "prefecture": "tokyo", "prefecture_name": "東京都",
        "cover_image_url": f"{origin}/_stub/img/cover.png",
        "eligibility": "open",
        "community": {"id": COMMUNITY_ID, "handle": "autona-stub",
                      "name": "Autona スタブ部",
                      "icon_url": f"{origin}/_stub/img/icon.png"},
        "programs": [
            _Program(P_RATE, "レート戦", "matchmaking", rateState,
                     started=_Time(0) if started else None,
                     ended=_Time(170) if started else None),
            _Program(P_FINAL, "決勝トーナメント", "double_elim", finalState,
                     feeder={"program_id": P_RATE, "rank_from": 1,
                             "rank_to": BRACKET_SIZE},
                     started=_Time(180) if started else None,
                     ended=_Time(350) if phase == "after" else None),
        ],
    }


def Entrants(phase):
    rows = []
    for index, (name, code, ja, en, _color) in enumerate(PLAYERS):
        programs = [{"program_id": P_RATE, "seed": None,
                     "disqualified": False}]
        if phase != "before" and index < BRACKET_SIZE:
            programs.append({"program_id": P_FINAL, "seed": index + 1,
                             "disqualified": False})
        rows.append({
            "id": EntrantId(index), "display_name": name,
            "stream_name": None, "is_team": False,
            "player": {"user_id": UserId(index), "handle": name.lower(),
                       "avatar_url": None},
            "startgg_user_id": None, "x_handle": None,
            "discord_user_id": None, "discord_username": None,
            "programs": programs, "member_ids": [],
            "characters": [{"content": "smash_sp", "code": code,
                            "name": ja, "name_en": en}],
            "answers": None,
        })
    return rows


def _Seat(index, score, characters):
    if index is None:
        return {"participant_id": None, "display_name": None,
                "avatar_url": None, "score": None, "characters": []}
    _name, code, ja, en, color = PLAYERS[index]
    return {
        "participant_id": EntrantId(index), "display_name": PLAYERS[index][0],
        "avatar_url": None, "score": score,
        "characters": [{"member_id": None, "code": code, "name": ja,
                        "name_en": en, "color": color}] if characters else [],
    }


def _Link(target):
    if target is None:
        return None
    return {"match_id": MatchId(target[0]), "seat": target[1]}


def _Match(mid, program, bracket, round_, label, number, code, state, seats,
           winner, winnerTo=None, loserTo=None, station=None, stream=None,
           called=None, started=None, ended=None):
    return {
        "id": mid, "event_id": EVENT_ID, "program_id": program,
        "bracket": bracket, "round": round_, "round_label": label,
        "match_number": number, "code": code, "pool": 1, "state": state,
        "slots": seats,
        "winner_id": EntrantId(winner) if winner is not None else None,
        "is_draw": False, "dq": {"participant_id": None, "both": False},
        "winner_to": winnerTo, "loser_to": loserTo, "station_id": station,
        "stream_url": stream, "called_at": called, "started_at": started,
        "ended_at": ended}


def RateMatches(phase):
    """The rate's matches: none before, all over from then on."""
    if phase == "before":
        return []
    matches = []
    for number, (winner, loser) in enumerate(RATE_PAIRS, start=1):
        a, b = (2, 0) if number % 2 else (2, 1)
        at = number * 8
        matches.append(_Match(
            MatchId(f"R{number}"), P_RATE, "main", 1, "マッチメイキング",
            number, None, "completed",
            [_Seat(winner, a, False), _Seat(loser, b, False)], winner,
            called=_Time(at), started=_Time(at + 1), ended=_Time(at + 7)))
    return matches


def FinalMatches(phase, overrides=None, shape=DEFAULT_SHAPE):
    """The bracket's matches in `phase`, with the scores `overrides`
    ({code: (a, b)}) as entered on Hivee since."""
    overrides = overrides or {}
    if phase == "before":
        return []
    progress = Progress(shape, phase)
    results = RESULTS[shape]
    done = set(progress["done"])
    live = progress["live"]
    rows = {row[0]: row for row in Rows(shape)}
    codes = Codes(shape)
    seats = {code: [None, None] for code in codes}
    for code in codes:
        row = rows[code]
        for i, source in enumerate((row[5], row[6])):
            if source is not None:
                seats[code][i] = source[1] - 1
    winners = {}
    for code in codes:
        row = rows[code]
        if code == "GF2":
            gf = winners.get("GF")
            if gf is None or gf != seats["GF"][1]:
                # The reset is made when seat b wins the grand final.
                continue
            seats["GF2"] = list(seats["GF"])
        if code not in done:
            continue
        a, b = results[code]
        won = 0 if a > b else 1
        winners[code] = seats[code][won]
        for target, player in ((row[7], seats[code][won]),
                               (row[8], seats[code][1 - won])):
            if target is not None:
                seats[target[0]][{"a": 0, "b": 1}[target[1]]] = player
    matches = []
    for order, code in enumerate(codes):
        if code == "GF2" and "GF2" not in winners:
            continue
        (_code, bracket, round_, number, label, _a, _b, winnerTo, loserTo,
         streamed) = rows[code]
        a, b = seats[code]
        at = 180 + order * 12
        if code in done:
            state = "completed"
            scores = results[code]
        elif live is not None and live[0] == code:
            state = "in_progress"
            scores = live[1:]
        else:
            state = "ready" if a is not None and b is not None else "pending"
            scores = (None, None)
        scores = overrides.get(code, scores)
        playing = state in ("completed", "in_progress")
        matches.append(_Match(
            MatchId(code), P_FINAL, bracket, round_, label, number, code,
            state,
            [_Seat(a, scores[0], playing), _Seat(b, scores[1], playing)],
            winners.get(code), _Link(winnerTo), _Link(loserTo),
            station=ST_BST if streamed and playing else None,
            stream=STREAM_URL if streamed else None,
            called=_Time(at) if playing else None,
            started=_Time(at + 1) if playing else None,
            ended=_Time(at + 10) if state == "completed" else None))
    return matches


def Matches(phase, overrides=None, shape=DEFAULT_SHAPE):
    """Every match of the event in `phase` (the rate's, then the
    bracket's)."""
    return RateMatches(phase) + FinalMatches(phase, overrides, shape)


def _ByCode(matches):
    return {m["code"]: m for m in matches if m["code"]}


def Stations(phase, overrides=None, shape=DEFAULT_SHAPE):
    live = Progress(shape, phase)["live"]
    current = _ByCode(FinalMatches(phase, overrides, shape)).get(live[0]) \
        if live else None
    return [{"id": ST_BST, "name": "BST", "type": "stream",
             "available": current is None, "description": None,
             "current_match": current}]


def StreamQueue(phase, overrides=None, shape=DEFAULT_SHAPE):
    progress = Progress(shape, phase)
    byCode = _ByCode(FinalMatches(phase, overrides, shape))
    live = progress["live"]
    return {
        "stream_url": STREAM_URL,
        "current_match": byCode.get(live[0]) if live else None,
        "queue": [{"position": i + 1, "match": byCode[code]}
                  for i, code in enumerate(progress["queue"])],
    }


def _Record(matches, pid):
    wins = losses = 0
    for match in matches:
        if match["state"] != "completed":
            continue
        pids = [s["participant_id"] for s in match["slots"]]
        if pid in pids:
            if match["winner_id"] == pid:
                wins += 1
            else:
                losses += 1
    return wins, losses


def _Row(placement, index, matches, programId):
    wins, losses = _Record(matches, EntrantId(index))
    return {"placement": placement, "participant_id": EntrantId(index),
            "display_name": PLAYERS[index][0], "wins": wins, "draws": 0,
            "losses": losses, "disqualified": False, "withdrawn": False,
            "pool": None, "source_program_id": programId}


# Where a player out of the bracket is placed, by the match they lost last.
_OUT_PLACEMENT = {"L1-1": 7, "L1-2": 7, "L2-1": 5, "L2-2": 5, "L3-1": 4,
                  "L4-1": 3}


def FinalPlacements(phase, overrides=None, shape=DEFAULT_SHAPE, bracket=None):
    """[(placement or None, player index)] of the bracket's 8: the ones out
    by where they went out, the champion and the runner-up once the grand
    final is decided; the ones still in None. In Hivee's order: still in
    first, then by placement (seed between equals)."""
    matches = _ByCode(bracket if bracket is not None
                      else FinalMatches(phase, overrides, shape))
    placed = {}
    for code, placement in _OUT_PLACEMENT.items():
        match = matches.get(code)
        if match and match["state"] == "completed":
            loser = next(s["participant_id"] for s in match["slots"]
                         if s["participant_id"] != match["winner_id"])
            placed[loser] = placement
    last = matches.get("GF2")
    if not (last and last["state"] == "completed"):
        gf = matches.get("GF")
        last = gf if gf and gf["state"] == "completed" \
            and gf["winner_id"] == gf["slots"][0]["participant_id"] else None
    if last is not None:
        for slot in last["slots"]:
            pid = slot["participant_id"]
            placed[pid] = 1 if pid == last["winner_id"] else 2
    rows = []
    for index in range(BRACKET_SIZE):
        rows.append((placed.get(EntrantId(index)), index))
    return sorted(rows, key=lambda r: (r[0] is not None, r[0] or 0, r[1]))


def Standings(phase, programId, overrides=None, shape=DEFAULT_SHAPE):
    """A program's standings: the rate's ranks once it is over; the
    bracket's placements as they come, followed (combined) by the rate's
    ranks past the bracket's 8. None for a program the event has not."""
    if programId not in (P_RATE, P_FINAL):
        return None
    rate = RateMatches(phase)
    bracket = FinalMatches(phase, overrides, shape)
    rows = []
    if phase != "before":
        if programId == P_RATE:
            rows = [_Row(index + 1, index, rate, P_RATE)
                    for index in range(len(PLAYERS))]
        else:
            rows = [_Row(placement, index, bracket, P_FINAL)
                    for placement, index in FinalPlacements(
                        phase, overrides, shape, bracket)]
            rows += [_Row(index + 1, index, rate, P_RATE)
                     for index in range(BRACKET_SIZE, len(PLAYERS))]
    final = programId == P_FINAL
    return {
        "program_id": programId,
        "format": "double_elim" if final else "matchmaking",
        "complete": phase == "after" or (not final and phase != "before"),
        "provisional": False, "combined": final,
        "phases": ([{"program_id": P_RATE, "title": "レート戦"}] if final
                   else []) + [{"program_id": programId,
                                "title": "決勝トーナメント" if final
                                else "レート戦"}],
        "rows": rows,
    }


def Png(width, height, rgb):
    """A plain PNG of one colour (no third-party encoder)."""
    def chunk(kind, data):
        body = kind + data
        return (struct.pack(">I", len(data)) + body
                + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))
    row = b"\x00" + bytes(rgb) * width
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0,
                                         0, 0))
            + chunk(b"IDAT", zlib.compress(row * height))
            + chunk(b"IEND", b""))


IMAGES = {"icon.png": Png(128, 128, (0xF2, 0xA9, 0x00)),
          "cover.png": Png(480, 270, (0x1E, 0x3A, 0x5F))}


def Etag(body):
    """A weak ETag of a body, as Hivee's (src/lib/public-api/http.ts)."""
    digest = base64.urlsafe_b64encode(
        hashlib.sha256(body).digest()).decode("ascii").rstrip("=")
    return f'W/"{digest[:27]}"'


# ── the server ──────────────────────────────────────────────────────────

class Stub:
    """The phase, the scores entered since (`score`) and the requests
    counted per path. Thread-safe."""

    def __init__(self, phase="before", shape=DEFAULT_SHAPE):
        if phase not in PHASES:
            raise ValueError(f"no such phase: {phase}")
        if shape not in SHAPES:
            raise ValueError(f"no such shape: {shape}")
        self.shape = shape
        self.lock = threading.Lock()
        self.phase = phase
        self.overrides = {}
        self.requests = Counter()

    def SetPhase(self, phase):
        if phase not in PHASES:
            raise ValueError(f"no such phase: {phase} (one of "
                             f"{', '.join(PHASES)})")
        with self.lock:
            self.phase = phase
            self.overrides = {}

    def SetScore(self, match, a, b):
        """Enter a bracket match's two scores (`match`: its code or id)."""
        code = next((c for c in Codes(self.shape)
                     if match in (c, MatchId(c))), None)
        if code is None:
            raise ValueError(f"no such bracket match: {match}")
        scores = []
        for value in (a, b):
            if isinstance(value, str):
                value = int(value)
            if not isinstance(value, int) or isinstance(value, bool) \
                    or value < 0:
                raise ValueError("a score is a whole number, 0 or more")
            scores.append(value)
        with self.lock:
            self.overrides[code] = tuple(scores)
        return code

    def Snapshot(self):
        with self.lock:
            return self.phase, dict(self.overrides)

    def State(self):
        with self.lock:
            return {"phase": self.phase, "shape": self.shape,
                    "event": EVENT_ID,
                    "scores": {code: list(s)
                               for code, s in self.overrides.items()},
                    "requests": dict(self.requests)}

    def Count(self, path):
        with self.lock:
            self.requests[path] += 1

    def Resource(self, path, query, origin):
        """(status, payload) of an API path (under /api/v1); an invalid
        query is (400, the reason), as Hivee's operations.ts."""
        phase, overrides = self.Snapshot()
        shape = self.shape
        event = f"/events/{EVENT_ID}"
        if path == event:
            return 200, Event(phase, origin)
        if path == f"{event}/entrants":
            return 200, Entrants(phase)
        if path == f"{event}/matches":
            program = (query.get("program") or [None])[0]
            if program and not _UUID.match(program):
                return 400, "program must be a uuid."
            states = (query.get("state") or [None])[0]
            wanted = set(states.split(",")) if states else None
            if wanted and not wanted <= set(MATCH_STATES):
                return 400, ("state must be one of "
                             f"{', '.join(MATCH_STATES)}.")
            matches = Matches(phase, overrides, shape)
            if program:
                matches = [m for m in matches if m["program_id"] == program]
            if wanted:
                matches = [m for m in matches if m["state"] in wanted]
            return 200, matches
        if path == f"{event}/stations":
            return 200, Stations(phase, overrides, shape)
        if path == f"{event}/stream-queue":
            return 200, StreamQueue(phase, overrides, shape)
        prefix, suffix = "/programs/", "/standings"
        if path.startswith(prefix) and path.endswith(suffix):
            standings = Standings(phase, path[len(prefix):-len(suffix)],
                                  overrides, shape)
            if standings is not None:
                return 200, standings
        return 404, None


class _Handler(BaseHTTPRequestHandler):
    server_version = "HiveeStub/1"
    stub: Stub = None
    verbose = False

    def log_message(self, format, *args):
        if self.verbose:
            sys.stderr.write("hivee_stub: " + (format % args) + "\n")

    def _Origin(self):
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}"

    def _Send(self, status, body, contentType, extra=None):
        self.send_response(status)
        headers = {"Access-Control-Allow-Origin": "*",
                   "Cache-Control": "private, no-cache"}
        if body is not None:
            headers["Content-Type"] = contentType
            headers["Content-Length"] = str(len(body))
        else:
            headers["Content-Length"] = "0"
        headers.update(extra or {})
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if body is not None:
            self.wfile.write(body)

    def _Problem(self, status, title, detail=None):
        payload = {"type": "about:blank", "title": title, "status": status}
        if detail:
            payload["detail"] = detail
        self._Send(status, json.dumps(payload).encode("utf-8"),
                   "application/problem+json")

    def _Json(self, payload):
        body = json.dumps({"data": payload}, ensure_ascii=False).encode(
            "utf-8")
        etag = Etag(body)
        sent = [v.strip() for v in
                (self.headers.get("If-None-Match") or "").split(",")]
        if etag in sent or "*" in sent:
            self._Send(304, None, None, {"ETag": etag})
            return
        self._Send(200, body, "application/json; charset=utf-8",
                   {"ETag": etag})

    def do_GET(self):
        parts = urlsplit(self.path)
        path = parts.path.rstrip("/") or "/"
        self.stub.Count(path)
        if path.startswith("/api/v1/"):
            status, payload = self.stub.Resource(
                path[len("/api/v1"):], parse_qs(parts.query), self._Origin())
            if status == 200:
                self._Json(payload)
            elif status == 400:
                self._Problem(400, "Bad Request", payload)
            else:
                self._Problem(404, "Not Found")
            return
        if path.startswith("/_stub/img/"):
            image = IMAGES.get(path[len("/_stub/img/"):])
            if image is None:
                self._Problem(404, "Not Found")
            else:
                self._Send(200, image, "image/png")
            return
        if path == "/_stub/state":
            self._Send(200, json.dumps(self.stub.State()).encode("utf-8"),
                       "application/json")
            return
        self._Problem(404, "Not Found")

    def do_POST(self):
        path = urlsplit(self.path).path.rstrip("/")
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("the body is a JSON object")
            if path == "/_stub/phase":
                self.stub.SetPhase(body.get("phase"))
                _Say("PHASE", json.dumps({"phase": body.get("phase")}))
            elif path == "/_stub/score":
                code = self.stub.SetScore(body.get("match"), body.get("a"),
                                          body.get("b"))
                _Say("SCORE", json.dumps({"match": code,
                                          "a": int(body.get("a")),
                                          "b": int(body.get("b"))}))
            else:
                self._Problem(404, "Not Found")
                return
        except (ValueError, TypeError) as e:
            self._Problem(400, "Bad Request", str(e))
            return
        self._Send(200, json.dumps(self.stub.State()).encode("utf-8"),
                   "application/json")


class _Server(ThreadingHTTPServer):
    # A port given with --port that is in use fails (SO_REUSEADDR would let
    # a second stub bind it on Windows).
    allow_reuse_address = False


def MakeServer(stub=None, port=0, verbose=False):
    """A server of `stub` (a new one, before) on 127.0.0.1:`port` (0: a free
    one), not serving yet: serve_forever() it on a thread, shutdown() and
    server_close() it to stop."""
    stub = stub or Stub()
    handler = type("Handler", (_Handler,), {"stub": stub,
                                            "verbose": verbose})
    server = _Server(("127.0.0.1", port), handler)
    server.daemon_threads = True
    server.stub = stub
    return server


def Url(server):
    host, port = server.server_address[:2]
    return f"http://{host}:{port}"


_sayLock = threading.Lock()


def _Say(kind, payload=""):
    with _sayLock:
        print(f"HIVEE_STUB_{kind} {payload}".rstrip(), flush=True)


def _Command(stub, line):
    """Run one stdin command; False for stop."""
    words = line.split()
    if not words:
        return True
    try:
        if words[0] == "stop":
            return False
        if words[0] == "phase" and len(words) == 2:
            stub.SetPhase(words[1])
            _Say("PHASE", json.dumps({"phase": words[1]}))
        elif words[0] == "score" and len(words) == 4:
            code = stub.SetScore(words[1], words[2], words[3])
            _Say("SCORE", json.dumps({"match": code, "a": int(words[2]),
                                      "b": int(words[3])}))
        else:
            _Say("ERROR", "commands: phase <name> | score <match> <a> <b>"
                          " | stop")
    except ValueError as e:
        _Say("ERROR", str(e))
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", default="before", choices=PHASES)
    parser.add_argument("--shape", default=DEFAULT_SHAPE, choices=SHAPES,
                        help="the bracket's shape: top8 (Hivee's default for "
                             "8, losersStart 4) or full (losersStart 0)")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--verbose", action="store_true",
                        help="log each request on stderr")
    args = parser.parse_args()
    stub = Stub(args.phase, args.shape)
    server = MakeServer(stub, args.port, args.verbose)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _Say("READY", json.dumps({"url": Url(server), "event": EVENT_ID,
                              "phase": args.phase,
                              "shape": args.shape}))
    try:
        for line in sys.stdin:
            if not _Command(stub, line):
                break
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
        _Say("STOPPED", "{}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
