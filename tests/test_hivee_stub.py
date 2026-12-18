"""The stand-in for Hivee's public API v1 (web/e2e/hivee_stub.py) that the
scenario docs/qa/scenarios/hivee-stub-ops.md runs against, read by the real
Hivee provider (src/TournamentDataProvider/HiveeDataProvider.py) over HTTP.

Pinned here, for both shapes of the bracket (top8, Hivee's default for 8,
and full): what the provider reads from the stub in each phase -- the
tournament, the programs, the stations, the match on stream and its score,
the Top 8, the sets, the standings -- equals the fixed expectations the
scenario is written with. This checks the stub and the provider against
each other (a change of one without the other fails here before the
scenario does); it does not check either against Hivee's real schema --
the shapes and wiring come from reading Hivee's source, not from a test.
Also the stub's own protocol (its READY line, the phase and score commands,
stopping at the end of stdin), its ETag and its images.
"""
import copy
import importlib.util
import io
import json
import queue
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import requests

from src.core import TournamentService as tournament
from src.core.SettingsManager import SettingsManager
from src.TournamentDataProvider import HiveeDataProvider as hivee
from src.TournamentDataProvider.HiveeDataProvider import HiveeDataProvider

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STUB_PATH = PROJECT_ROOT / "web" / "e2e" / "hivee_stub.py"


def _load_stub():
    spec = importlib.util.spec_from_file_location("hivee_stub", STUB_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stub = _load_stub()

# The bracket's 8 in the Top 8's slots (wsf1, wsf2, lr1a, lr1b).
TOP8_PLAYERS = {
    # losersStart 4: winners round 2 is seed 1 v 4 and 2 v 3; losers round 1
    # is 8 v 5 and 7 v 6.
    "top8": {"1": "Aster", "2": "Dahlia", "3": "Birch", "4": "Cedar",
             "5": "Hazel", "6": "Elm", "7": "Gorse", "8": "Fern"},
    # losersStart 0: winners round 1 is 1 v 8, 4 v 5, 2 v 7, 3 v 6; its
    # winners are the semi finals' seats, its losers losers round 1's.
    "full": {"1": "Aster", "2": "Elm", "3": "Birch", "4": "Cedar",
             "5": "Hazel", "6": "Dahlia", "7": "Gorse", "8": "Fern"},
}
# Once it is over: each Top 8 match's slots and score, in the Top 8's slot
# order (not Hivee's seats: lqf1 is Hivee's L2-1 turned round).
TOP8_AFTER = {
    "top8": {
        "wsf1": ([1, 2], [2, 0]), "wsf2": ([3, 4], [0, 2]),
        "lr1a": ([5, 6], [0, 2]), "lr1b": ([7, 8], [2, 1]),
        "wf": ([1, 4], [3, 2]), "lqf1": ([6, 3], [0, 2]),
        "lqf2": ([7, 2], [2, 1]), "lsf": ([3, 7], [2, 1]),
        "lf": ([3, 4], [1, 3]), "gf": ([1, 4], [2, 3]),
        "gf_reset": ([1, 4], [1, 3]),
    },
    "full": {
        "wsf1": ([1, 2], [2, 1]), "wsf2": ([3, 4], [0, 2]),
        "lr1a": ([5, 6], [0, 2]), "lr1b": ([7, 8], [2, 1]),
        "wf": ([1, 4], [3, 2]), "lqf1": ([6, 3], [0, 2]),
        "lqf2": ([7, 2], [2, 1]), "lsf": ([3, 7], [2, 1]),
        "lf": ([3, 4], [1, 3]), "gf": ([1, 4], [2, 3]),
        "gf_reset": ([1, 4], [1, 3]),
    },
}
# The matches finished by "during" (the rest not yet); "during3" adds lqf2.
TOP8_DONE_DURING = {"wsf1", "wsf2", "lr1a", "lr1b", "lqf1"}
TOP8_DONE_DURING3 = TOP8_DONE_DURING | {"lqf2"}
STANDINGS_AFTER = [
    (1, "Cedar"), (2, "Aster"), (3, "Birch"), (4, "Gorse"), (5, "Dahlia"),
    (5, "Elm"), (7, "Fern"), (7, "Hazel"), (9, "Iris"), (10, "Juniper"),
    (11, "Kale"), (12, "Laurel"), (13, "Maple"), (14, "Nettle")]
# Per shape: the losers quarter final on stream during "during" (its two
# players and their seeds), the sets with a seat filled and not yet over
# during "during", the bracket's matches counted by the provider.
ON_STREAM = {"top8": (("Dahlia", 4), ("Gorse", 7)),
             "full": (("Elm", 5), ("Gorse", 7))}
UNFINISHED_DURING = {
    "top8": {("Winners Final", "Aster", "Cedar"),
             ("Losers Quarter Final", "Dahlia", "Gorse"),
             ("Losers Semi Final", "Birch", "")},
    "full": {("Winners Final", "Aster", "Cedar"),
             ("Losers Quarter Final", "Elm", "Gorse"),
             ("Losers Semi Final", "Birch", "")},
}
# Who is out in 5th during "during" (the loser of L2-1; the other 5th is
# still playing L2-2).
DURING_FIFTH = {"top8": "Elm", "full": "Dahlia"}
# (shown with the decided ones, only the unfinished) during "during"; the
# decided ones after.
BRACKET_SETS = {"top8": ((8, 3), 11), "full": ((12, 3), 15)}
# The bracket's matches the API lists, by phase: GF2 only once the grand
# final's seat b has won it.
API_FINAL_COUNT = {"top8": {"before": 0, "during": 10, "after": 11},
                   "full": {"before": 0, "during": 14, "after": 15}}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    """Every read asks the stub (no cache, no budget left by another test),
    the labels as Hivee gives them, the characters under "ssbu", no API key
    saved (a copy of the settings), no proxy between the provider and the
    stub."""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    from src.Helpers.AutonaLocaleHelper import AutonaLocaleHelper
    monkeypatch.setattr(AutonaLocaleHelper, "matchNames", {})
    monkeypatch.setattr(AutonaLocaleHelper, "phaseNames", {})
    for name in ("LIVE_SECS", "SLOW_SECS", "STANDINGS_SECS", "FAILURE_SECS"):
        monkeypatch.setattr(HiveeDataProvider, name, 0)
    monkeypatch.setattr(HiveeDataProvider, "BUDGET", 100000)
    monkeypatch.setattr(HiveeDataProvider, "RETRY_WAIT_SECS", 0)
    monkeypatch.setattr(HiveeDataProvider, "_Codename",
                        staticmethod(lambda: hivee.SSBU_CODENAME))
    monkeypatch.setattr(SettingsManager, "settings",
                        copy.deepcopy(SettingsManager.settings))
    SettingsManager.settings.pop(tournament.HIVEE_KEYS_SETTING, None)
    HiveeDataProvider.ForgetMemories()
    HiveeDataProvider.ForgetReads()
    yield
    HiveeDataProvider.ForgetMemories()
    HiveeDataProvider.ForgetReads()


@pytest.fixture(params=stub.SHAPES)
def server(request):
    srv = stub.MakeServer(stub.Stub("before", request.param))
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=10)


def _goto(server, phase):
    """Move the stub to `phase` and empty the provider's caches: they are
    shared by every provider (class variables) and a read with no maximum
    age (maxAge=None) does not look at the phase it was made in."""
    server.stub.SetPhase(phase)
    HiveeDataProvider.ForgetMemories()
    HiveeDataProvider.ForgetReads()


def _provider(server, phase):
    _goto(server, phase)
    return HiveeDataProvider(
        f"{stub.Url(server)}/events/{stub.EVENT_ID}", None)


def _match(provider):
    """The set on stream, without its entrants."""
    found = provider.GetStreamMatchId("anything")
    assert found is not None
    data = provider.GetMatch(found["id"])
    data.pop("entrants")
    return data


def _top8(provider):
    players, matches = provider.GetTop8()
    return ({slot: player["name"] for slot, player in players.items()},
            {mid: (m["slots"], m["score"], m["finished"])
             for mid, m in matches.items()})


# ── what the provider reads, phase by phase ─────────────────────────────

def test_the_tournament_is_the_same_in_every_phase(server):
    for phase in stub.PHASES:
        provider = _provider(server, phase)
        assert provider.GetTournamentData() == {
            "tournamentName": "Autona スタブ杯 #1", "eventName": "",
            "address": "東京都千代田区架空町 1-2-3", "location": "東京都",
            "numEntrants": 14,
            "startAt": 1797742800, "endAt": 1797764400,
            "_videogame": hivee.SSBU_STARTGG_ID}, phase
        origin = stub.Url(server)
        assert provider.GetIconURL(strict=True) == \
            f"{origin}/_stub/img/icon.png"
        assert provider.GetBannerURL(strict=True) == \
            f"{origin}/_stub/img/cover.png"
        assert [row["identifier"] for row in provider.GetStations()] == [
            "BST", "Autona スタブ杯 #1"]


def test_before_there_is_no_match(server):
    provider = _provider(server, "before")
    assert [(p["name"], p["groups"]) for p in
            provider.GetTournamentPhases()] == [
        ("レート戦", []), ("決勝トーナメント", [])]
    assert provider.GetMatches(getFinished=True) == []
    assert provider.GetStreamMatchId("anything") is None
    assert provider.GetStationMatchsId(stub.ST_BST) == []
    assert provider.GetTop8() is None
    assert provider.GetStandings(16) == []
    seeds = {e.name: e.Seed(stub.P_FINAL)
             for e in provider._Entrants().values()}
    assert len(seeds) == 14 and set(seeds.values()) == {None}


def test_during_the_losers_quarter_final_is_on_stream_and_its_score_moves(
        server):
    shape = server.stub.shape
    (name1, seed1), (name2, seed2) = ON_STREAM[shape]
    provider = _provider(server, "during")
    onStation = provider.GetStationMatchsId(stub.ST_BST)
    assert onStation == [provider.GetStreamMatchId("x")] == [
        {"id": stub.MatchId("L2-2")}]
    data = _match(provider)
    expected = {
        "id": stub.MatchId("L2-2"), "team1score": 1, "team2score": 0,
        "round_name": "Losers Quarter Final",
        "round_name_en": "Losers Quarter-Final",
        "tournament_phase": "決勝トーナメント", "tournament_pool": "",
        "bracket_type": "DOUBLE_ELIMINATION", "p1_name": name1,
        "p2_name": name2, "p1_seed": seed1, "p2_seed": seed2, "stream": "",
        "station": "BST", "isOnline": False, "isPools": False, "round": 2,
        "team1losers": False, "team2losers": False, "bestOf": None}
    assert {k: data[k] for k in expected} == expected

    # during2: the score moved once.
    _goto(server, "during2")
    data = _match(provider)
    assert (data["p1_name"], data["team1score"], data["team2score"],
            data["p2_name"]) == (name1, 1, 1, name2)

    # during3: the stream moved to the winners final; the losers semi
    # final is queued.
    _goto(server, "during3")
    data = _match(provider)
    assert (data["round_name"], data["p1_name"], data["team1score"],
            data["team2score"], data["p2_name"]) == (
        "Winners Final", "Aster", 0, 0, "Cedar")
    queue = provider.GetStreamQueue()[hivee.STREAM_NAME]
    assert [(s["match"], s["team"]["1"]["player"]["1"]["name"],
             s["team"]["2"]["player"]["1"]["name"])
            for s in queue.values()] == [
        ("Winners Final", "Aster", "Cedar"),
        ("Losers Semi Final", "Birch", "Gorse")]

    # after: nothing on stream, nothing queued.
    _goto(server, "after")
    assert provider.GetStreamMatchId("x") is None
    assert provider.GetStationMatchsId(stub.ST_BST) == []


def test_the_losers_final_is_read_once_it_is_over(server):
    provider = _provider(server, "after")
    final = provider.GetMatches(
        getFinished=True, phaseGroupIds=[
            p["groups"][0]["id"] for p in provider.GetTournamentPhases()
            if p["name"] == "決勝トーナメント"])
    lf = [s for s in final if s["round_name"] == "Losers Final"]
    assert len(lf) == 1
    data = provider.GetMatch(lf[0]["id"])
    assert (data["p1_name"], data["team1score"], data["team2score"],
            data["p2_name"]) == ("Cedar", 3, 1, "Birch")


def test_the_entrants_and_the_seeds_once_the_rate_is_over(server):
    provider = _provider(server, "during")
    seeds = {e.name: e.Seed(stub.P_FINAL)
             for e in provider._Entrants().values()}
    assert seeds == {
        "Aster": 1, "Birch": 2, "Cedar": 3, "Dahlia": 4, "Elm": 5,
        "Fern": 6, "Gorse": 7, "Hazel": 8, "Iris": None, "Juniper": None,
        "Kale": None, "Laurel": None, "Maple": None, "Nettle": None}


def test_the_programs_and_their_sets(server):
    shape = server.stub.shape
    provider = _provider(server, "during")
    phases = provider.GetTournamentPhases()
    assert [(p["name"], [g["bracketType"] for g in p["groups"]])
            for p in phases] == [
        ("レート戦", [""]), ("決勝トーナメント", ["DOUBLE_ELIMINATION"])]
    rate, final = (p["groups"][0]["id"] for p in phases)

    def count(groups, finished):
        return len(provider.GetMatches(getFinished=finished,
                                       phaseGroupIds=groups))

    # The ones with neither seat filled never; the decided ones only when
    # asked for.
    (withDecided, undecided), afterwards = BRACKET_SETS[shape]
    assert (count([rate], True), count([rate], False)) == (19, 0)
    assert (count([final], True), count([final], False)) == (
        withDecided, undecided)
    assert count(None, True) == 19 + withDecided
    unfinished = {(s["round_name"], s["p1_name"], s["p2_name"])
                  for s in provider.GetMatches(phaseGroupIds=[final])}
    assert unfinished == UNFINISHED_DURING[shape]

    provider = _provider(server, "after")
    assert (count([rate], True), count([final], True),
            count([final], False)) == (19, afterwards, 0)


def test_the_top8_is_the_same_eight_in_every_phase_with_the_results_so_far(
        server):
    shape = server.stub.shape
    after = TOP8_AFTER[shape]
    for phase, done in (("during", TOP8_DONE_DURING),
                        ("during2", TOP8_DONE_DURING),
                        ("during3", TOP8_DONE_DURING3)):
        players, matches = _top8(_provider(server, phase))
        assert players == TOP8_PLAYERS[shape], phase
        assert {mid for mid, m in matches.items() if m[2]} == done, phase
        for mid in done:
            assert matches[mid] == (*after[mid], True), (phase, mid)

    players, matches = _top8(_provider(server, "after"))
    assert players == TOP8_PLAYERS[shape]
    assert matches == {mid: (*value, True) for mid, value in after.items()}


def test_the_standings_are_final_after_only(server):
    provider = _provider(server, "after")
    standings = provider.GetStandings(16)
    assert [(s["placement"], s["players"][0]["gamerTag"])
            for s in standings] == STANDINGS_AFTER
    assert standings[0]["players"][0]["mains"] == {"ssbu": [["Link", 2]]}
    # During: the players out so far, then the rate's ranks past the 8.
    provider = _provider(server, "during")
    assert [(s["placement"], s["players"][0]["gamerTag"])
            for s in provider.GetStandings(4)] == [
        (5, DURING_FIFTH[server.stub.shape]), (7, "Fern"), (7, "Hazel"),
        (9, "Iris")]


# ── the stub itself ─────────────────────────────────────────────────────

def test_a_score_entered_is_read_until_the_next_phase(server):
    provider = _provider(server, "during")
    assert server.stub.SetScore("L2-2", 2, 1) == "L2-2"
    data = _match(provider)
    assert (data["team1score"], data["team2score"]) == (2, 1)
    server.stub.SetScore(stub.MatchId("L2-2"), "0", "2")
    data = _match(provider)
    assert (data["team1score"], data["team2score"]) == (0, 2)
    _goto(server, "during")
    assert _match(provider)["team1score"] == 1
    with pytest.raises(ValueError):
        server.stub.SetScore("R1", 1, 0)
    with pytest.raises(ValueError):
        server.stub.SetPhase("halftime")
    if server.stub.shape == "top8":
        with pytest.raises(ValueError):
            server.stub.SetScore("W1-1", 1, 0)  # no such match in top8


def test_a_match_has_the_same_id_in_both_shapes():
    assert stub.MatchId("L2-2") == "5ab5ab00-0000-4000-8000-0000000c0011"
    assert stub.ALL_CODES[:4] == ["W1-1", "W1-2", "W1-3", "W1-4"]
    assert set(stub.Codes("top8")) < set(stub.Codes("full"))
    assert stub.Codes("full") == stub.ALL_CODES


def test_the_reset_exists_only_when_the_grand_final_was_won_by_seat_b(server):
    shape = server.stub.shape
    for phase in stub.PHASES:
        codes = [m["code"] for m in stub.FinalMatches(phase, None, shape)]
        assert ("GF2" in codes) == (phase == "after"), phase
        if phase == "after":
            gf, reset = (m for m in stub.FinalMatches(phase, None, shape)
                         if m["code"] in ("GF", "GF2"))
            assert gf["winner_id"] == gf["slots"][1]["participant_id"]
            assert [s["participant_id"] for s in reset["slots"]] == [
                s["participant_id"] for s in gf["slots"]]
    # A grand final won by seat a ends the bracket with no reset.
    saved = stub.RESULTS[shape]["GF"]
    stub.RESULTS[shape]["GF"] = (3, 2)
    try:
        codes = [m["code"] for m in stub.FinalMatches("after", None, shape)]
        assert "GF2" not in codes
    finally:
        stub.RESULTS[shape]["GF"] = saved


def test_the_api_answers_as_hivee_does(server):
    shape = server.stub.shape
    api = f"{stub.Url(server)}/api/v1"
    first = requests.get(f"{api}/events/{stub.EVENT_ID}", timeout=10)
    assert first.status_code == 200
    assert first.json()["data"]["progress"] == "before"
    etag = first.headers["ETag"]
    assert etag.startswith('W/"')
    again = requests.get(f"{api}/events/{stub.EVENT_ID}",
                         headers={"If-None-Match": etag}, timeout=10)
    assert again.status_code == 304 and again.content == b""
    server.stub.SetPhase("after")
    changed = requests.get(f"{api}/events/{stub.EVENT_ID}",
                           headers={"If-None-Match": etag}, timeout=10)
    assert changed.status_code == 200
    assert changed.json()["data"]["progress"] == "ended"
    completed = requests.get(
        f"{api}/events/{stub.EVENT_ID}/matches",
        params={"program": stub.P_FINAL, "state": "completed"}, timeout=10)
    assert len(completed.json()["data"]) == API_FINAL_COUNT[shape]["after"]
    for phase in ("before", "during", "after"):
        server.stub.SetPhase(phase)
        listed = requests.get(
            f"{api}/events/{stub.EVENT_ID}/matches",
            params={"program": stub.P_FINAL}, timeout=10).json()["data"]
        assert len(listed) == API_FINAL_COUNT[shape][phase], phase
    missing = requests.get(f"{api}/events/{stub.MatchId('GF')}", timeout=10)
    assert missing.status_code == 404
    assert missing.headers["Content-Type"] == "application/problem+json"
    # A bad filter is a 400 problem, as Hivee's.
    for params, detail in (
            ({"program": "nope"}, "program must be a uuid."),
            ({"state": "completed,done"},
             "state must be one of pending, ready, called, in_progress, "
             "completed.")):
        bad = requests.get(f"{api}/events/{stub.EVENT_ID}/matches",
                           params=params, timeout=10)
        assert bad.status_code == 400
        assert bad.headers["Content-Type"] == "application/problem+json"
        assert bad.json() == {"type": "about:blank",
                              "title": "Bad Request", "status": 400,
                              "detail": detail}


def test_the_requests_are_counted_per_path(server):
    provider = _provider(server, "during")
    before = server.stub.State()["requests"]
    provider.GetMatches(getFinished=True)
    after = server.stub.State()["requests"]
    path = f"/api/v1/events/{stub.EVENT_ID}/matches"
    assert after.get(path, 0) == before.get(path, 0) + 1


def test_the_images_are_pngs(server):
    from PIL import Image
    for name, size in (("icon.png", (128, 128)), ("cover.png", (480, 270))):
        response = requests.get(f"{stub.Url(server)}/_stub/img/{name}",
                                timeout=10)
        assert response.headers["Content-Type"] == "image/png"
        image = Image.open(io.BytesIO(response.content))
        image.load()
        assert (image.format, image.size) == ("PNG", size)


def test_the_phase_and_the_score_over_http(server):
    base = stub.Url(server)
    answer = requests.post(f"{base}/_stub/phase", json={"phase": "during3"},
                           timeout=10)
    assert answer.status_code == 200 and answer.json()["phase"] == "during3"
    answer = requests.post(f"{base}/_stub/score",
                           json={"match": "W3-1", "a": 1, "b": 0},
                           timeout=10)
    assert answer.json()["scores"] == {"W3-1": [1, 0]}
    assert requests.post(f"{base}/_stub/phase", json={"phase": "x"},
                         timeout=10).status_code == 400
    # A bad Content-Length is a 400, not a dropped connection.
    bad = requests.post(f"{base}/_stub/phase", data=b"{}",
                        headers={"Content-Length": "abc"}, timeout=10)
    assert bad.status_code == 400


def test_a_port_in_use_is_refused():
    first = stub.MakeServer()
    try:
        with pytest.raises(OSError):
            stub.MakeServer(port=first.server_address[1])
    finally:
        first.server_close()


class _Lines:
    """A child's stdout read line by line on a thread, each wait with a
    timeout (a child that goes quiet fails the test, it does not hang it)."""

    def __init__(self, stream):
        self.queue = queue.Queue()
        threading.Thread(target=self._Pump, args=(stream,),
                         daemon=True).start()

    def _Pump(self, stream):
        for line in stream:
            self.queue.put(line)
        self.queue.put(None)

    def Next(self, timeout=30):
        try:
            line = self.queue.get(timeout=timeout)
        except queue.Empty:
            raise AssertionError("the stub said nothing in "
                                 f"{timeout} s") from None
        assert line is not None, "the stub's stdout closed"
        return line


@pytest.mark.parametrize("shape", stub.SHAPES)
def test_the_protocol_over_stdin(shape):
    process = subprocess.Popen(
        [sys.executable, str(STUB_PATH), "--shape", shape],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        encoding="utf-8")
    try:
        lines = _Lines(process.stdout)

        def say(text):
            process.stdin.write(text + "\n")
            process.stdin.flush()

        ready = lines.Next()
        assert ready.startswith("HIVEE_STUB_READY ")
        info = json.loads(ready.split(" ", 1)[1])
        assert info["event"] == stub.EVENT_ID and info["phase"] == "before"
        assert info["shape"] == shape
        say("phase during2")
        assert lines.Next().strip() == 'HIVEE_STUB_PHASE {"phase": "during2"}'
        say("score L2-2 2 1")
        assert lines.Next().strip() == (
            'HIVEE_STUB_SCORE {"match": "L2-2", "a": 2, "b": 1}')
        say("phase nope")
        assert lines.Next().startswith("HIVEE_STUB_ERROR ")
        state = requests.get(f"{info['url']}/_stub/state", timeout=10).json()
        assert state["phase"] == "during2" and state["shape"] == shape
        assert state["scores"] == {"L2-2": [2, 1]}
        # The end of stdin stops it.
        process.stdin.close()
        assert lines.Next().strip() == "HIVEE_STUB_STOPPED {}"
        assert process.wait(timeout=30) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=30)
