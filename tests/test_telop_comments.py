"""The YouTube comments: core/TelopComments and its /api/v1 routes.

No request leaves the test: `get` is a script's, the clocks are the test's
and the thread is not started (``due`` / ``call`` make its steps), but in the
few tests about the thread itself, whose requests end when the test says.
The timers that clear the state are the test's too (``rig.timers``).
The key's cipher is a stand-in (DPAPI is Windows').
"""
import copy
import json
import threading
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
import requests

from src.core import StateSchema as schema
from src.core import TelopComments as module
from src.core import TelopService
from src.core.StateManager import StateManager
from src.core.TelopComments import Interval, TelopComments, VideoId
from tests.test_api_v1 import _assertRejected, client, webApp  # noqa: F401
from tests.test_api_v1_telop import saved  # noqa: F401
from tests.test_web_access import settings  # noqa: F401

COMMENTS = "/api/v1/telop/comments"
KEY = "AIzaSECRETSECRETSECRETSECRETSECRETSECRE"
VIDEO = "abcdefghijk"
OTHER = "ABCDEFGHIJK"
EPOCH = 1_800_000_000.0


def _iso(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat().replace(
        "+00:00", "Z")


class Answer:
    def __init__(self, data, status=200):
        self.status_code = status
        self._data = data

    def json(self):
        if isinstance(self._data, Exception):
            raise self._data
        return self._data


def refusal(status, reason="", detail=""):
    return Answer({"error": {
        "code": status, "message": "no", "errors": [{"reason": reason}],
        "details": [{"reason": detail}]}}, status)


def video(chatId="chat", title="Finals", **live):
    return Answer({"items": [{
        "snippet": {"title": title},
        "liveStreamingDetails": {"activeLiveChatId": chatId, **live}}]})


def message(key, text="hello", at=EPOCH, author="Ann", channel="ch-ann",
            **snippet):
    return {"id": key,
            "snippet": {"type": "textMessageEvent", "publishedAt": _iso(at),
                        "hasDisplayContent": True, "displayMessage": text,
                        **snippet},
            "authorDetails": {"displayName": author, "channelId": channel}}


def tombstone(key):
    return {"id": key, "snippet": {"type": "tombstone",
                                   "publishedAt": _iso(EPOCH)}}


def taken(kind, key):
    """A messageDeletedEvent or messageRetractedEvent."""
    details, field = module._DELETIONS[kind]
    return {"id": f"{kind}-{key}", "snippet": {
        "type": kind, "publishedAt": _iso(EPOCH), "hasDisplayContent": False,
        details: {field: key}}}


def ban(channel, at):
    return {"id": f"ban-{channel}", "snippet": {
        "type": "userBannedEvent", "publishedAt": _iso(at),
        "hasDisplayContent": False,
        "userBannedDetails": {"bannedUserDetails": {"channelId": channel}}}}


def page(*items, token="t1", polling=1000, **more):
    return Answer({"items": list(items), "nextPageToken": token,
                   "pollingIntervalMillis": polling, **more})


class Timer:
    """threading.Timer's stand-in: it fires when the test says."""

    def __init__(self, seconds, function, args):
        self.seconds = seconds
        self.on = False
        self._call = lambda: function(*args)

    def start(self):
        self.on = True

    def cancel(self):
        self.on = False

    def fire(self):
        assert self.on and self.daemon
        self.on = False
        self._call()


class Rig:
    """The service, its clocks, and YouTube's next answers."""

    def __init__(self, tmp_path):
        self.time = 1000.0
        self.answers = []
        self.requests = []
        self.timers = []
        self.keyPath = tmp_path / "user_data" / "youtube_key.bin"
        self.service = TelopComments(
            keyPath=self.keyPath, protect=lambda data: data[::-1],
            unprotect=lambda data: data[::-1], get=self.get,
            clock=lambda: self.time, now=lambda: EPOCH + self.time - 1000)
        self.service._Wake = lambda: None   # no thread

    def get(self, url, **options):
        self.requests.append((url, options))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    @property
    def wall(self):
        return EPOCH + self.time - 1000

    def due(self):
        with self.service._cond:
            return self.service._Due(
                Interval(self.service.Settings()["hours"]))

    def call(self, *answers):
        """The next calls, each made when it is due."""
        for answer in answers:
            self.answers.append(answer)
            self.time += self.due()
            self.service._Step(self.service._job)
            assert not self.answers

    def begin(self, *items, url=VIDEO, chatId="chat"):
        self.service.Start(url)
        self.call(video(chatId), page(*items))

    def status(self):
        return self.service.Status()

    def ids(self, which="comments"):
        return [row["id"] for row in self.status()[which]]

    def token(self):
        return self.requests[-1][1]["params"].get("pageToken")


@pytest.fixture
def rig(saved, tmp_path, monkeypatch):  # noqa: F811
    rig = Rig(tmp_path)

    def timer(*args):
        rig.timers.append(Timer(*args))
        return rig.timers[-1]

    monkeypatch.setattr(threading, "Timer", timer)
    rig.service.SetKey(KEY)
    monkeypatch.setattr(TelopComments, "instance", rig.service)
    return rig


def _state():
    return StateManager.GetFullState()["state"][schema.TELOP_ROOT]


# ── the URL, the interval ────────────────────────────────────────────────

@pytest.mark.parametrize("url", [
    VIDEO, f" {VIDEO} ",
    f"https://www.youtube.com/watch?v={VIDEO}",
    f"http://youtube.com/watch?feature=share&v={VIDEO}&t=10s",
    f"youtube.com/watch?v={VIDEO}", f"https://m.youtube.com/watch?v={VIDEO}",
    f"https://youtu.be/{VIDEO}?si=x", f"youtu.be/{VIDEO}",
    f"https://www.youtube.com/live/{VIDEO}?feature=share",
    f"https://www.youtube.com/shorts/{VIDEO}",
    f"https://www.youtube.com/embed/{VIDEO}",
    f"https://studio.youtube.com/video/{VIDEO}/livestreaming",
])
def test_the_video_of_a_youtube_url(url):
    assert VideoId(url) == VIDEO


@pytest.mark.parametrize("url", [
    None, 5, "", "abc", VIDEO + "x", "https://www.youtube.com/@channel/live",
    "https://www.youtube.com/watch?v=short", "https://www.youtube.com/",
    f"https://example.com/watch?v={VIDEO}",
    f"https://youtube.com.example.com/watch?v={VIDEO}",
    f"https://youtube.com@example.com/watch?v={VIDEO}",
    f"https://example.com/https://youtu.be/{VIDEO}",
    f"ftp://youtu.be/{VIDEO}", f"javascript://youtu.be/{VIDEO}",
    "https://[youtu.be/", f"https://youtu.be/{VIDEO}" + "x" * 2000,
])
def test_what_is_no_youtube_stream(url):
    with pytest.raises(ValueError):
        VideoId(url)


def test_the_interval_keeps_within_the_quota():
    assert [Interval(hours) for hours in (1, 2.5, 3, 8, 12.5, 24)] == [
        5, 5, 6, 16, 25, 48]
    for half in range(2, 49):
        hours = half / 2
        reads = hours * 3600 / Interval(hours)
        assert reads * module.MESSAGES_UNITS <= 0.9 * module.QUOTA_UNITS


# ── reading ──────────────────────────────────────────────────────────────

def test_a_stream_is_looked_up_and_its_chat_read(rig):
    assert rig.status()["status"] == "idle"
    rig.service.Start(f"https://youtu.be/{VIDEO}")
    assert rig.status()["status"] == "starting"
    assert rig.requests == []

    rig.call(video(), page(message("a"), message("b")))
    rig.call(page(message("c"), token="t2"))

    assert [url for url, _options in rig.requests] == [
        module.API + "videos", module.API + "liveChat/messages",
        module.API + "liveChat/messages"]
    assert [options["params"] for _url, options in rig.requests] == [
        {"part": "snippet,liveStreamingDetails", "id": VIDEO},
        {"part": "id,snippet,authorDetails", "liveChatId": "chat",
         "maxResults": 2000},
        {"part": "id,snippet,authorDetails", "liveChatId": "chat",
         "maxResults": 2000, "pageToken": "t1"}]
    for url, options in rig.requests:
        assert options["headers"] == {"X-Goog-Api-Key": KEY}
        assert options["timeout"] == 10
        assert options["allow_redirects"] is False
        assert KEY not in url + repr(options["params"])
    status = rig.status()
    assert (status["status"], status["code"]) == ("running", "")
    assert status["video"] == {"id": VIDEO, "title": "Finals"}
    assert status["usedUnits"] == 11
    assert status["interval"] == 16
    assert status["comments"][0] == {
        "id": "a", "videoId": VIDEO, "author": "Ann", "text": "hello",
        "publishedAt": _iso(EPOCH), "afterPause": False}
    assert rig.ids() == ["a", "b", "c"]


def test_the_wait_is_the_longer_of_the_interval_and_youtubes(rig):
    rig.begin()
    assert rig.due() == 16
    rig.time += 10
    assert rig.due() == 6
    rig.call(page(polling=30000))
    assert rig.due() == 30
    rig.service.UpdateSettings({"hours": 24})
    assert rig.due() == 48


def test_only_comments_with_words_are_taken(rig):
    rig.begin(
        message("text", " two\r\nlines\there\x00\u202e "),
        message("long", "あ" * 300),
        message("hidden", hasDisplayContent=False),
        message("empty", " \n "),
        message("super", "¥500 from Ann", type="superChatEvent",
                superChatDetails={"userComment": "nice"}),
        message("silent", "¥500 from Ann", type="superChatEvent",
                superChatDetails={"userComment": ""}),
        message("member", "x", type="memberMilestoneChatEvent",
                memberMilestoneChatDetails={"userComment": "1 year"}),
        message("sticker", "x", type="superStickerEvent"),
        message("new", "x", type="newSponsorEvent"),
        message("bad", None), {"id": 5}, None, "x", {})
    assert {row["id"]: row["text"] for row in rig.status()["comments"]} == {
        "text": "two lines here", "long": "あ" * 200, "super": "nice",
        "member": "1 year"}


def test_the_newest_thousand_are_kept_once_each_in_their_order(rig):
    rig.begin(message("late", at=EPOCH + 5), message("early", at=EPOCH + 1))
    assert rig.status()["older"] is False
    rig.call(page(message("late", "again", at=EPOCH + 5),
                  message("middle", at=EPOCH + 3)))
    assert rig.ids() == ["early", "middle", "late"]
    assert rig.status()["comments"][2]["text"] == "hello"

    rig.call(page(*(message(str(n), at=EPOCH + 10 + n) for n in range(999))))
    assert len(rig.service._comments) == 1000
    assert list(rig.service._comments)[0] == "late"
    assert rig.ids() == [str(n) for n in range(699, 999)]
    assert rig.status()["older"] is True


def test_the_version_moves_with_the_lists_only(rig):
    rig.begin(message("a"))
    first = rig.status()
    assert first["version"] > EPOCH * 1000   # from the clock
    rig.call(page(message("a")))
    same = rig.service.Status(first["version"])
    assert same["changed"] is False
    assert "comments" not in same and "candidates" not in same
    assert same["usedUnits"] == 11
    rig.call(page(message("b")))
    assert rig.service.Status(first["version"])["changed"] is True


# ── pausing, stopping ────────────────────────────────────────────────────

def test_paused_nothing_is_called_and_resumed_it_goes_on(rig):
    rig.begin(message("a", at=EPOCH))
    rig.time += 2
    rig.service.Pause()
    rig.service.Pause()
    assert rig.status()["status"] == "paused"
    assert rig.due() is None
    during = rig.wall + 600
    rig.time += 3600
    assert rig.due() is None
    rig.service.Resume()
    assert rig.status()["status"] == "running"
    after = rig.wall + 1
    rig.call(page(message("before", at=EPOCH + 1), message("in", at=during),
                  message("after", at=after)))
    assert rig.token() == "t1"
    assert {row["id"]: row["afterPause"]
            for row in rig.status()["comments"]} == {
        "a": False, "before": False, "in": True, "after": False}
    assert rig.status()["gap"] is False


def test_pressing_pause_and_resume_does_not_read_sooner(rig):
    rig.begin()
    for _press in range(5):
        rig.time += 1
        rig.service.Pause()
        rig.service.Resume()
    assert rig.due() == 11
    # Nor does stopping and starting the same stream (its look-up aside).
    rig.service.Stop()
    rig.service.Start(VIDEO)
    rig.service.Stop()
    rig.service.Start(VIDEO)
    rig.call(video())
    assert rig.due() == 11


def test_another_stream_is_not_read_sooner_either(rig):
    rig.begin()
    rig.service.Start(OTHER)
    assert rig.due() == module.LOOK_SECONDS
    rig.call(video("chat2"))
    assert rig.due() == 11
    assert rig.status()["status"] == "starting"
    # YouTube's own wait is the chat's that asked for it.
    rig.call(page(polling=60000))
    assert rig.due() == 60
    rig.service.Start(VIDEO)
    rig.call(video())
    assert rig.due() == 16


def test_a_look_at_a_stream_is_five_seconds_from_the_last(rig):
    for url in (VIDEO, VIDEO, OTHER):
        rig.service.Start(url)
        rig.call(Answer({"items": []}))
        rig.service.Start(url)
        assert rig.due() == 5
        rig.time += 2
        rig.service.Stop()
        rig.service.Start(OTHER)
        assert rig.due() == 3


@pytest.mark.parametrize("looking", [True, False])
def test_a_stop_and_a_start_do_not_skip_the_wait_after_a_failure(
        rig, looking):
    if looking:
        rig.service.Start(VIDEO)
    else:
        rig.begin()
    rig.call(*[refusal(503)] * 3)
    assert rig.due() == 64
    for url in (VIDEO, OTHER):
        rig.time += 1
        rig.service.Stop()
        rig.service.Start(url)
    assert rig.due() == 62
    status = rig.status()
    assert (status["status"], status["retrying"]) == ("starting", False)
    if looking:
        # Nor does the next failure start over.
        rig.call(refusal(503))
        assert rig.due() == 120


def test_a_failure_dropped_by_a_stop_is_waited_for_too(rig):
    rig.begin()
    get = rig.service._get

    def slow(url, **options):
        rig.service.Stop()
        rig.service.Start(OTHER)
        return get(url, **options)

    rig.service._get = slow
    rig.call(refusal(429))
    assert rig.due() == 16


def test_the_same_stream_again_goes_on_where_it_was(rig):
    rig.begin(message("a"))
    rig.service.Stop()
    assert rig.status()["status"] == "idle"
    assert rig.ids() == ["a"]
    rig.service.Start(VIDEO)
    rig.call(video(), page(message("a"), message("b"), token="t2"))
    assert rig.token() == "t1"
    assert rig.ids() == ["a", "b"]


def test_another_stream_empties_the_list_and_keeps_the_candidates(rig):
    rig.begin(message("a"), message("b"))
    assert rig.service.AddCandidate("a")
    rig.service.Start(OTHER)
    assert rig.ids() == ["a", "b"]      # until its chat is found
    rig.call(video("chat2", "Other"))
    assert rig.ids() == [] and rig.ids("candidates") == ["a"]
    rig.call(page(message("c")))
    assert rig.token() is None
    assert rig.status()["video"] == {"id": OTHER, "title": "Other"}
    assert rig.ids() == ["c"]
    assert [(row["id"], row["videoId"])
            for row in rig.status()["candidates"]] == [("a", VIDEO)]


@pytest.mark.parametrize("answer", [
    Answer({"items": []}), video(None), refusal(403, "quotaExceeded")])
def test_a_wrong_url_loses_neither_the_list_nor_the_place(rig, answer):
    rig.begin(message("a", at=EPOCH))
    rig.service.Pause()
    during = rig.wall + 1
    rig.time += 60
    version = rig.status()["version"]
    rig.service.Start(OTHER)
    rig.call(answer)
    status = rig.status()
    assert (status["status"], status["video"]["id"]) == ("error", OTHER)
    assert (rig.ids(), status["version"]) == (["a"], version)
    rig.service.Start(VIDEO)
    rig.call(video(), page(message("a", at=EPOCH), message("b", at=during)))
    assert rig.token() == "t1"
    assert [(row["id"], row["afterPause"])
            for row in rig.status()["comments"]] == [("a", False), ("b", True)]


def test_a_pause_of_the_stream_before_marks_nothing(rig):
    rig.begin()
    rig.service.Pause()
    during = rig.wall + 1
    rig.time += 60
    rig.service.Start(OTHER)
    rig.call(video("chat2"), page(message("a", at=during)))
    assert rig.status()["comments"][0]["afterPause"] is False


@pytest.mark.parametrize("act", [
    lambda service: service.Stop(), lambda service: service.Start(OTHER),
    lambda service: service.Shutdown(0)])
@pytest.mark.parametrize("answer", [
    page(message("late")), refusal(403, "quotaExceeded")])
def test_an_answer_after_a_stop_or_another_start_is_dropped(
        rig, act, answer):
    rig.begin()
    get = rig.service._get

    def slow(url, **options):
        act(rig.service)
        return get(url, **options)

    rig.service._get = slow
    before = rig.status()
    rig.call(answer)
    after = rig.status()
    assert rig.ids() == []
    assert after["status"] in ("idle", "starting") and after["code"] == ""
    # Made, so counted.
    assert after["usedUnits"] == before["usedUnits"] + 5


def test_an_answer_during_a_pause_is_kept(rig):
    rig.begin()
    get = rig.service._get

    def slow(url, **options):
        rig.service.Pause()
        return get(url, **options)

    rig.service._get = slow
    rig.call(page(message("a"), token="t2"))
    assert rig.status()["status"] == "paused"
    assert rig.ids() == ["a"]
    rig.service._get = get
    rig.service.Resume()
    rig.call(page())
    assert rig.token() == "t2"


# ── how it ends ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("answer, code", [
    (Answer({"items": []}), "not_found"), (Answer({}), "not_found"),
    (video(None), "not_live"),
    (video(None, actualStartTime="x", actualEndTime="y"), "not_live"),
    (video(None, actualStartTime="x"), "chat_disabled"),
    (Answer({"items": [{"snippet": {"title": "a video"}}]}), "not_live"),
    (refusal(400, "badRequest", "API_KEY_INVALID"), "key_invalid"),
    (refusal(400, "keyInvalid"), "key_invalid"),
    (refusal(401, "authError"), "key_invalid"),
    (refusal(403, "forbidden", "API_KEY_IP_ADDRESS_BLOCKED"), "key_invalid"),
    (refusal(403, "accessNotConfigured", "SERVICE_DISABLED"), "api_disabled"),
    (refusal(403, "quotaExceeded", "RATE_LIMIT_EXCEEDED"), "quota"),
    (refusal(403, "forbidden"), "forbidden"),
    (refusal(400, "badRequest"), "request_failed"),
])
def test_a_stream_that_cannot_be_read(rig, answer, code):
    rig.service.Start(VIDEO)
    rig.call(answer)
    status = rig.status()
    assert (status["status"], status["code"]) == ("error", code)
    assert status["retrying"] is False
    assert status["usedUnits"] == 1
    assert rig.due() is None


@pytest.mark.parametrize("answer, status, code", [
    (refusal(403, "quotaExceeded"), "error", "quota"),
    (refusal(403, "liveChatDisabled"), "error", "chat_disabled"),
    (refusal(404, "liveChatNotFound"), "error", "not_found"),
    (refusal(403, "liveChatEnded"), "ended", ""),
    (page(message("last"), offlineAt=_iso(EPOCH)), "ended", ""),
])
def test_a_chat_that_ends_the_reading(rig, answer, status, code):
    rig.begin(message("a"))
    rig.call(answer)
    data = rig.status()
    assert (data["status"], data["code"]) == (status, code)
    assert rig.due() is None
    # What was read stays, to be shown.
    assert rig.ids()[0] == "a"
    assert (len(rig.ids()) == 2) == ("offlineAt" in str(answer._data))
    assert rig.service.Show("a", True)["text"] == "hello"


@pytest.mark.parametrize("answer", [
    requests.ConnectionError(KEY), requests.Timeout(KEY),
    refusal(500, "backendError"), Answer(ValueError("html"), 502),
    refusal(403, "rateLimitExceeded"), refusal(429),
    Answer(None, 302), Answer([]), Answer(ValueError("cut")),
])
def test_a_passing_failure_is_tried_again_with_the_same_token(rig, answer):
    rig.begin()
    rig.call(answer)
    status = rig.status()
    assert (status["status"], status["code"]) == ("running", "network")
    assert status["retrying"] is True
    waits = [rig.due()]
    for _try in range(5):
        rig.call(answer)
        waits.append(rig.due())
    assert waits == [16, 32, 64, 120, 120, 120]
    rig.call(page(message("a")))
    assert rig.token() == "t1"
    status = rig.status()
    assert (status["retrying"], status["code"], status["gap"]) == (
        False, "", False)
    assert rig.due() == 16
    assert status["usedUnits"] == 1 + 5 * 8


def test_the_look_up_is_tried_again_too(rig):
    rig.service.Start(VIDEO)
    rig.call(requests.ConnectionError())
    status = rig.status()
    assert (status["status"], status["retrying"]) == ("starting", True)
    assert rig.due() == 16
    rig.call(video(), page(message("a")))
    assert rig.ids() == ["a"]


def test_a_token_no_longer_taken_is_dropped_and_said(rig):
    rig.begin(message("a"))
    rig.call(refusal(400, "invalidPageToken"))
    assert rig.status()["status"] == "running"
    assert rig.due() == 16
    rig.call(page(message("a"), message("b"), token="t9"))
    assert rig.token() is None
    status = rig.status()
    assert status["gap"] is True and status["retrying"] is False
    assert rig.ids() == ["a", "b"]
    rig.call(page())
    assert rig.token() == "t9"
    # Refused without one too: not the token's fault.
    rig.call(refusal(400, "invalidPageToken"), refusal(400, "badRequest"))
    assert rig.status()["code"] == "request_failed"


# ── what YouTube takes back ──────────────────────────────────────────────

def test_a_deleted_comment_leaves_the_lists_and_the_stream(rig):
    rig.begin(message("a", "bad"), message("b"))
    rig.service.AddCandidate("a")
    rig.service.Show("a", True)
    assert _state()["text"] == "bad"
    rig.call(page(tombstone("a")))
    assert rig.ids() == ["b"] and rig.ids("candidates") == []
    state = _state()
    assert (state["visible"], state["text"], state["subText"],
            state["source"]) == (False, "", "", "")


def test_a_banned_authors_comments_leave(rig):
    rig.begin(message("a", channel="x"), message("b", channel="y"),
              message("c", channel="x", at=EPOCH + 1))
    rig.service.AddCandidate("a")
    rig.service.Show("c", False)
    rig.call(page(message("d", channel="x", at=EPOCH + 2),
                  ban("x", EPOCH + 3),
                  message("e", channel="x", at=EPOCH + 300)))
    assert rig.ids() == ["b", "e"] and rig.ids("candidates") == []
    assert _state()["visible"] is False


def test_a_comment_on_air_but_in_no_list_is_taken_off_too(rig):
    rig.begin(message("a"))
    rig.service.Show("a", True)
    rig.service.Start(OTHER)
    rig.call(video(), page(ban("ch-ann", EPOCH + 5)))
    assert _state()["visible"] is False


@pytest.mark.parametrize("kind", sorted(module._DELETIONS))
def test_the_other_deletions_are_taken_too(rig, kind):
    rig.begin(message("a"), message("b"))
    rig.service.AddCandidate("a")
    rig.service.Show("a", True)
    rig.call(page(taken(kind, "a"), taken(kind, ""), taken(kind, None)))
    assert rig.ids() == ["b"] and rig.ids("candidates") == []
    assert _state()["visible"] is False
    rig.call(page(message("a")))
    assert rig.ids() == ["b"]


def test_what_was_taken_back_does_not_return_with_a_chat_read_anew(rig):
    old = [message("a"), message("b", channel="x", at=EPOCH + 1)]
    rig.begin(*old)
    rig.call(page(tombstone("a"), ban("x", EPOCH + 5)))
    assert rig.ids() == []
    rig.call(refusal(400, "invalidPageToken"))
    new = message("c", channel="x", at=EPOCH + 6)
    # An older time-out read again does not shorten the later one's.
    rig.call(page(ban("x", EPOCH), *old, new))
    assert rig.token() is None and rig.ids() == ["c"]
    # Nor after a stop; another stream has its own.
    rig.service.Stop()
    rig.service.Start(VIDEO)
    rig.call(video(), page(*old))
    assert rig.ids() == ["c"]
    rig.service.Start(OTHER)
    rig.call(video("chat2"), page(message("d", channel="x")))
    assert rig.ids() == ["d"]


def test_what_was_taken_back_is_remembered_up_to_a_limit(rig, monkeypatch):
    monkeypatch.setattr(module, "MAX_REMOVED", 2)
    rig.begin(*(tombstone(key) for key in "abca"),
              *(ban(channel, EPOCH) for channel in "xyzx"))
    chat = rig.service._chat
    assert list(chat.deleted) == ["c", "a"] and list(chat.bans) == ["z", "x"]


def test_another_telop_stays_when_a_comment_is_deleted(rig):
    rig.begin(message("a"), message("b"))
    rig.service.Show("a", True)
    rig.call(page(tombstone("b")))
    assert _state()["visible"] is True
    TelopService.Show({"text": "typed"})
    rig.call(page(tombstone("a")))
    assert _state()["visible"] is True and _state()["text"] == "typed"


def test_a_comment_deleted_while_it_is_being_shown_does_not_stay(
        rig, monkeypatch):
    rig.begin(message("a"))
    show = TelopService.ShowComment

    def slow(*args):
        rig.call(page(tombstone("a")))
        return show(*args)

    monkeypatch.setattr(TelopService, "ShowComment", slow)
    assert rig.service.Show("a", True) is None
    assert _state()["visible"] is False and _state()["text"] == ""


# ── on air ───────────────────────────────────────────────────────────────

def test_a_comment_is_shown_with_or_without_its_author(rig):
    rig.begin(message("a", "gg", author="Ann\nLee"))
    shown = rig.service.Show("a", True)
    assert shown == _state()
    assert (shown["text"], shown["subText"], shown["seconds"], shown["id"],
            shown["source"]) == ("gg", "Ann Lee", 10, "", "youtube")
    rig.service.UpdateSettings({"seconds": 0})
    shown = rig.service.Show("a", False)
    assert (shown["subText"], shown["seconds"]) == ("", 0)

    # From the candidates, once the list has it no more.
    rig.service.AddCandidate("a")
    rig.service.Start(OTHER)
    rig.call(video("chat2"))
    assert rig.ids() == []
    assert rig.service.Show("a", True)["subText"] == "Ann Lee"
    assert rig.service.Show("missing", True) is None

    # Another telop is not a comment; hidden, its text stays as ever.
    assert TelopService.Show({"text": "typed"})["source"] == ""
    assert TelopService.Hide()["text"] == "typed"


@pytest.mark.parametrize("end", ["hide", "seed", "shutdown"])
def test_a_comments_words_do_not_stay_in_the_state(rig, end):
    rig.begin(message("a", "WORDS", author="NAME"))
    rig.service.Show("a", True)
    # Over by its seconds alone it is there still, and goes all the same.
    {"hide": TelopService.Hide, "seed": TelopService.Seed,
     "shutdown": rig.service.Shutdown}[end]()
    text = json.dumps(StateManager.GetFullState())
    assert "WORDS" not in text and "NAME" not in text
    assert _state()["visible"] is False


def test_a_comments_words_leave_the_state_after_its_seconds(rig):
    rig.begin(message("a", "WORDS", author="NAME"))
    rig.service.Show("a", True)
    timer, = rig.timers
    assert timer.seconds == 10 + module.CLEAR_SECONDS
    assert _state()["visible"] is True
    # The reading has no part in it.
    rig.service.Stop()
    timer.fire()
    assert "WORDS" not in json.dumps(StateManager.GetFullState())
    state = _state()
    assert (state["visible"], state["text"], state["subText"],
            state["source"]) == (False, "", "", "")

    # Until hidden: no timer.
    rig.service.UpdateSettings({"seconds": 0})
    rig.service.Show("a", True)
    assert len(rig.timers) == 1


def test_the_state_is_cleared_of_that_one_show_only(rig):
    rig.begin(message("a"), message("b", "other"))
    rig.service.Show("a", True)
    rig.service.Show("a", True)     # again: its seconds anew
    first, second = rig.timers
    assert (first.on, second.on) == (False, True)
    rig.service.UpdateSettings({"seconds": 0})
    rig.service.Show("b", True)
    assert second.on is False
    first.on = second.on = True     # had they been firing already
    first.fire()
    second.fire()
    assert _state()["text"] == "other"

    rig.service.UpdateSettings({"seconds": 5})
    rig.service.Show("a", True)
    TelopService.Show({"text": "typed", "seconds": 60})
    before = _state()
    rig.timers[-1].fire()
    assert _state() == before

    rig.service.Show("a", True)
    TelopService.Hide()
    before = _state()
    rig.timers[-1].fire()
    assert _state() == before

    rig.service.Show("a", True)
    rig.service.Shutdown()
    assert rig.timers[-1].on is False


def test_with_no_thread_for_the_timer_the_comment_is_shown(rig, monkeypatch):
    def none(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(Timer, "start", none)
    rig.begin(message("a"))
    assert rig.service.Show("a", True)["text"] == "hello"
    assert rig.service.Shutdown() is True


def test_a_shutdown_leaves_another_telop_and_shows_nothing_more(rig):
    rig.begin(message("a"))
    TelopService.Show({"text": "typed"})
    assert rig.service.Shutdown() is True
    assert _state()["text"] == "typed"
    assert rig.service.Show("a", True) is None
    with pytest.raises(module.NotReading):
        rig.service.Start(VIDEO)


# ── the candidates ───────────────────────────────────────────────────────

def test_the_candidates_are_picked_once_each_and_a_hundred_at_most(rig):
    rig.begin(*(message(str(n), at=EPOCH + n) for n in range(101)))
    for n in range(100):
        assert rig.service.AddCandidate(str(n))
    assert rig.service.AddCandidate("0")
    with pytest.raises(module.TooManyCandidates):
        rig.service.AddCandidate("100")
    assert rig.ids("candidates") == [str(n) for n in range(100)]
    assert rig.service.DeleteCandidate("0")
    assert not rig.service.DeleteCandidate("0")
    assert rig.service.AddCandidate("100")
    assert not rig.service.AddCandidate("missing")


# ── the settings and the look ────────────────────────────────────────────

def test_the_comments_look_follows_the_telops_until_it_has_its_own(
        rig, saved):  # noqa: F811
    before = TelopService.Save({"text": "A"})
    style = TelopService.UpdateStyle({"position": "top-left",
                                      "size": "large"})
    assert _state()["commentStyle"] == style
    assert "comments" not in json.loads(saved.read_text(encoding="utf-8"))

    settings = rig.service.UpdateSettings({"style": {
        "same": False, "textColor": "#ABCDEF"}})
    assert settings == {"hours": 8, "seconds": 10, "style": {
        "same": False, "position": "bottom-center",
        "backgroundColor": "#1a2440", "accentColor": "#e8b923",
        "textColor": "#abcdef"}}
    own = {**schema.TELOP_STYLE_DEFAULTS, "size": "large",
           "textColor": "#abcdef"}
    assert _state()["commentStyle"] == own
    style = TelopService.UpdateStyle({"size": "small", "accentColor":
                                      "#000000"})
    assert _state()["style"] == style
    assert _state()["commentStyle"] == {**own, "size": "small"}

    # A launch: both looks as saved; the texts too.
    TelopService.Seed()
    assert _state()["commentStyle"] == {**own, "size": "small"}
    assert TelopService.Load()["items"] == before
    # The colors are kept for the next time they are used.
    rig.service.UpdateSettings({"style": {"same": True}})
    assert _state()["commentStyle"] == style
    assert TelopService.CommentSettings()["style"]["textColor"] == "#abcdef"


@pytest.mark.parametrize("bad", [
    {"hours": 0.5}, {"hours": 24.5}, {"hours": 1.25}, {"hours": "8"},
    {"hours": True}, {"hours": float("nan")}, {"hours": None},
    {"seconds": -1}, {"seconds": 601}, {"seconds": 1.0}, {"seconds": True},
    {"style": None}, {"style": {"same": 1}}, {"style": {"size": "large"}},
    {"style": {"position": "middle"}}, {"style": {"textColor": "red"}},
    {"other": 1}, {"hours": 4, "seconds": -1}, {},
])
def test_an_invalid_setting_writes_nothing(rig, client, saved, bad):  # noqa: F811
    _assertRejected(client.patch(COMMENTS + "/settings", json=bad))
    assert not saved.exists()


def test_an_unreadable_file_still_reads_comments(rig, saved):  # noqa: F811
    saved.parent.mkdir(exist_ok=True)
    saved.write_text('{"comments": {"hours": 0}}', encoding="utf-8")
    rig.begin(message("a"))
    assert rig.status()["settings"] == TelopService.COMMENT_DEFAULTS
    with pytest.raises(OSError):
        rig.service.UpdateSettings({"hours": 2})
    assert saved.read_text(encoding="utf-8") == '{"comments": {"hours": 0}}'


# ── the key ──────────────────────────────────────────────────────────────

def test_with_no_key_nothing_is_called(rig):
    rig.service.ClearKey()
    assert not rig.keyPath.exists()
    assert rig.status()["keySet"] is False
    rig.service.Start(VIDEO)
    rig.call()
    rig.service._Step(rig.service._job)
    status = rig.status()
    assert (status["status"], status["code"], status["usedUnits"]) == (
        "error", "key_missing", 0)
    rig.service.SetKey(KEY)
    assert rig.status()["status"] == "idle"


def test_the_key_is_saved_encrypted_and_read_back_by_the_next_launch(rig):
    assert KEY.encode() not in rig.keyPath.read_bytes()

    def broken(data):
        raise OSError("another user's")

    again = TelopComments(keyPath=rig.keyPath, protect=rig.service._protect,
                          unprotect=rig.service._unprotect)
    assert again.KeySet() is True
    assert TelopComments(keyPath=rig.keyPath, protect=broken,
                         unprotect=broken).KeySet() is False


def test_the_real_cipher_is_windows_alone(tmp_path):
    service = TelopComments(keyPath=tmp_path / "key.bin")
    if service.keySupported:
        service.SetKey(KEY)
        assert KEY.encode() not in (tmp_path / "key.bin").read_bytes()
        assert service._Key() == KEY
    else:
        with pytest.raises(module.KeyUnsupported):
            service.SetKey(KEY)
        assert not (tmp_path / "key.bin").exists()


def test_neither_the_key_nor_the_comments_are_logged_or_saved(
        rig, client, saved, tmp_path):  # noqa: F811
    from loguru import logger

    lines = []
    sink = logger.add(lambda line: lines.append(str(line)), level=0)
    try:
        answers = [client.put(COMMENTS + "/key", json={"key": KEY}),
                   client.put(COMMENTS + "/key", json={"key": KEY + "\n x"}),
                   client.put(COMMENTS + "/key", json=[KEY]),
                   client.post(COMMENTS + ":start",
                               json={"url": f"https://youtu.be/{VIDEO}"})]
        rig.call(video(), page(message("a", "WORDS", author="NAME")),
                 requests.ConnectionError(KEY), refusal(403, "forbidden"))
        rig.service.Start(VIDEO)
        rig.call(refusal(400, "keyInvalid"))

        def broken(*args, **kwargs):
            raise RuntimeError(KEY)

        rig.service._get = broken
        rig.service.Start(VIDEO)
        job = rig.service._job
        with pytest.raises(RuntimeError):
            rig.service._Step(job)
        answers += [
            client.post(COMMENTS + "/candidates", json={"id": "a"}),
            client.get(COMMENTS)]
    finally:
        logger.remove(sink)
    log = "".join(lines)
    assert "op=telop.comments.key.set" in log
    for secret in (KEY, "WORDS", "NAME", VIDEO):
        assert secret not in log, secret
    for answer in answers:
        assert KEY not in answer.get_data(as_text=True)
    assert "ch-ann" not in answers[-1].get_data(as_text=True)
    state = json.dumps(StateManager.GetFullState())
    for secret in (KEY, "WORDS", "NAME", VIDEO):
        assert secret not in state, secret
    for path in tmp_path.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert b"WORDS" not in data and KEY.encode() not in data, path


# ── the thread ───────────────────────────────────────────────────────────

@pytest.fixture
def threaded(rig):
    """The rig with its thread, whose requests end when the test says."""
    del rig.service.__dict__["_Wake"]
    gate = SimpleNamespace(asked=threading.Semaphore(0),
                           answer=threading.Semaphore(0))

    def get(url, **options):
        gate.asked.release()
        assert gate.answer.acquire(timeout=10)
        return rig.get(url, **options)

    rig.service._get = get
    yield rig, gate
    rig.service.Stop()
    gate.answer.release(10)
    thread = rig.service._thread
    if thread is not None:
        thread.join(10)


def _ended(rig):
    thread = rig.service._thread
    if thread is not None:
        thread.join(10)
        assert not thread.is_alive()
    return rig.service._thread is None


def test_the_thread_is_there_only_while_a_chat_is_read(threaded):
    rig, gate = threaded
    assert rig.service._thread is None
    rig.answers = [video(), page(message("a"))]
    rig.service.Start(VIDEO)
    assert gate.asked.acquire(timeout=10)
    first = rig.service._thread
    assert first.daemon and first.name == module.THREAD
    gate.answer.release(2)
    assert gate.asked.acquire(timeout=10)       # the chat's first read
    rig.service.Pause()
    assert _ended(rig)
    assert rig.ids() == ["a"]
    # Waiting for its interval, it is stopped at once.
    rig.service.Resume()
    assert rig.service._thread is not None
    rig.service.Stop()
    assert _ended(rig)
    assert rig.answers == []


def test_one_thread_whatever_is_pressed_during_a_request(
        threaded, monkeypatch):
    rig, gate = threaded
    monkeypatch.setattr(module, "LOOK_SECONDS", 0)  # the clock stands still
    rig.answers = [video("old", "Old"), video("new", "New"),
                   page(message("n"), offlineAt="x")]
    rig.service.Start(VIDEO)
    assert gate.asked.acquire(timeout=10)
    thread = rig.service._thread
    rig.service.Stop()
    rig.service.Start(OTHER)
    assert rig.service._thread is thread
    gate.answer.release(3)
    assert _ended(rig)
    status = rig.status()
    assert (status["status"], status["video"]["title"]) == ("ended", "New")
    assert rig.requests[2][1]["params"]["liveChatId"] == "new"


def test_a_shutdown_does_not_wait_for_a_request(threaded):
    rig, gate = threaded
    rig.answers = [video()]
    rig.service.Start(VIDEO)
    assert gate.asked.acquire(timeout=10)
    assert rig.service.Shutdown(0.01) is False
    gate.answer.release()
    assert _ended(rig)
    assert rig.requests and rig.answers == []


def test_a_thread_that_does_not_start_is_not_the_last(threaded, monkeypatch):
    rig, gate = threaded
    start = threading.Thread.start

    def none(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", none)
    rig.service.Start(VIDEO)
    status = rig.status()
    assert (status["status"], status["code"]) == ("error", "request_failed")
    assert rig.service._thread is None

    monkeypatch.setattr(threading.Thread, "start", start)
    rig.answers = [video(None)]
    rig.service.Start(VIDEO)
    gate.answer.release()
    assert _ended(rig)
    assert rig.status()["code"] == "not_live"


@pytest.mark.parametrize("where", ["_Due", "_Step", "_get"])
def test_an_unforeseen_error_ends_the_reading_not_the_service(
        threaded, monkeypatch, where):
    rig, gate = threaded
    working = getattr(rig.service, where)

    def broken(*args, **options):
        raise RuntimeError(KEY)

    monkeypatch.setattr(rig.service, where, broken)
    rig.service.Start(VIDEO)
    assert _ended(rig)
    status = rig.status()
    assert (status["status"], status["code"]) == ("error", "request_failed")

    monkeypatch.setattr(rig.service, where, working)
    rig.time += 5
    rig.answers = [video(None)]
    rig.service.Start(VIDEO)
    gate.answer.release()
    assert _ended(rig)
    assert rig.status()["code"] == "not_live"
    assert rig.service.Shutdown() is True


def test_a_join_that_fails_does_not_stop_the_close(rig):
    rig.service._thread = threading.Thread()    # never started
    assert rig.service.Shutdown() is False
    rig.service._thread = None


# ── the routes ───────────────────────────────────────────────────────────

def _ok(response):
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()["data"]


def test_the_routes(rig, client):  # noqa: F811
    data = _ok(client.get(COMMENTS))
    assert set(data) == {
        "version", "changed", "status", "code", "retrying", "gap", "video",
        "keySet", "keySupported", "settings", "interval", "usedUnits",
        "older", "candidates", "comments"}
    started = _ok(client.post(COMMENTS + ":start", json={"url": VIDEO}))
    assert started["status"] == "starting" and "comments" not in started
    rig.call(video(), page(message("a", "gg")))
    assert _ok(client.post(COMMENTS + ":pause"))["status"] == "paused"
    assert _ok(client.post(COMMENTS + ":resume"))["status"] == "running"
    _ok(client.post(COMMENTS + "/candidates", json={"id": "a"}))
    data = _ok(client.get(COMMENTS))
    assert [row["id"] for row in data["candidates"]] == ["a"]
    version = data["version"]
    again = _ok(client.get(f"{COMMENTS}?version={version}"))
    assert again["changed"] is False and "comments" not in again
    assert _ok(client.get(f"{COMMENTS}?version=x"))["changed"] is True

    shown = _ok(client.post(COMMENTS + ":show",
                            json={"id": "a", "withAuthor": False}))
    assert shown == _state() and shown["text"] == "gg"
    _ok(client.post(COMMENTS + "/candidates:delete", json={"id": "a"}))
    _ok(client.patch(COMMENTS + "/settings", json={"hours": 2.5}))
    assert _ok(client.get(COMMENTS))["settings"]["hours"] == 2.5
    assert _ok(client.post(COMMENTS + ":stop"))["status"] == "idle"
    assert _ok(client.delete(COMMENTS + "/key"))["keySet"] is False


def test_what_the_routes_refuse(rig, client, monkeypatch):  # noqa: F811
    before = copy.deepcopy(_state())
    for path in (":pause", ":resume"):
        _assertRejected(client.post(COMMENTS + path), "NOT_READY", 409)
    _assertRejected(client.post(COMMENTS + ":start",
                                json={"url": "https://example.com/"}))
    _assertRejected(client.post(COMMENTS + ":start"))
    for path, body in ((":show", {"withAuthor": True}),
                       ("/candidates", {}), ("/candidates:delete", {})):
        _assertRejected(client.post(COMMENTS + path,
                                    json={**body, "id": "missing"}),
                        "NOT_FOUND", 404)
        _assertRejected(client.post(COMMENTS + path, json=body))
    for withAuthor in (None, 1, "true"):
        _assertRejected(client.post(COMMENTS + ":show", json={
            "id": "a", "withAuthor": withAuthor}))
    for key in (None, "", " ", "a b", "あ", "x" * 201):
        _assertRejected(client.put(COMMENTS + "/key", json={"key": key}))
    rig.service.keySupported = False
    _assertRejected(client.put(COMMENTS + "/key", json={"key": KEY}),
                    "KEY_UNSUPPORTED", 409)
    monkeypatch.setattr(module, "MAX_CANDIDATES", 0)
    rig.begin(message("a"))
    _assertRejected(client.post(COMMENTS + "/candidates", json={"id": "a"}),
                    "CONFLICT", 409)
    assert _state() == before
