"""The YouTube live chat's comments, for the operator to show as telops.

Reads the chat of one stream with the YouTube Data API v3 and the operator's
own API key, and keeps what it read, and the comments the operator picked as
candidates, in memory only: neither the comments, the candidates, the
stream's URL nor the key is in the state, a log line or an exception's text.
Nothing goes on air by itself: Show() is the operator's press, and the state
then holds that one comment (TelopService.ShowComment) until it is taken
down, or CLEAR_SECONDS after its seconds are over. A comment YouTube deletes,
or whose author is banned, leaves the lists and, if it is the one on air, the
stream; it is remembered (_Chat), so that a chat read anew does not bring it
back.

The list is the last chat read's (``_chat``, with the place in it): another
stream's Start empties it only once that stream's chat is found, so a wrong
URL loses nothing.

The quota
---------
A project has QUOTA_UNITS a day; a look at a stream costs 1 (videos.list) and
each read of its chat 5 (liveChatMessages.list). Interval() spreads 90 % of
them over the hours the operator asks for. YouTube's pollingIntervalMillis is
kept when it is longer, and a read is always counted from the one before it,
whatever was pressed in between and whichever stream it was of; a look at a
stream comes LOOK_SECONDS after the one before. Paused, nothing is called;
resumed, the reading goes on from the page token it had. A token YouTube takes
no more is dropped: the chat's latest comments are read anew and ``gap`` says
that some are missing.

Failures
--------
The network's, a 5xx and a rate limit are tried again with the same token
(``retrying``), further and further apart, never closer than the interval;
neither a stop nor another start shortens that wait. The others end the
reading with a code (CODES), whose words are the page's.

Threads and locks
-----------------
One daemon thread (``_Run``), started by Start / Resume and gone once there is
nothing to call: paused, stopped, ended. A timer of its own, not that thread,
takes a comment whose seconds are over out of the state (``_ClearLater``).
``_cond`` guards the fields; it is a leaf (nothing is called, read or waited
for under it but its own wait), so never held during a request or a write of
the state. A request belongs to its ``_Job``: one that answers after a Stop,
or another Start, is dropped (``_job`` is another by then). ``_showLock`` puts
Show()s in order and ``_settingsLock`` the settings' reads and writes; both
are outermost: never taken with StateManager.lock held.

One instance, made by bootstrap_core(); nothing at import.
"""
import math
import os
import re
import sys
import threading
import time
import unicodedata
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import requests
from loguru import logger

from . import ImageImport, PluginSecrets, TelopService

KEY_PATH = os.path.join("user_data", "youtube_key.bin")
# Not a secret: keeps another use's blob from reading as this one's.
_KEY_ENTROPY = b"Autona.YouTubeKey.1"
# What a header can carry; Google decides about the rest.
_KEY = re.compile(r"[\x21-\x7e]{1,200}")

API = "https://www.googleapis.com/youtube/v3/"
TIMEOUT_SECONDS = 10
VIDEO_UNITS = 1
MESSAGES_UNITS = 5
QUOTA_UNITS = 10000
MIN_INTERVAL_SECONDS = 5
# Between two looks at a stream, whatever is pressed.
LOOK_SECONDS = 5
# The longest wait between two tries, unless the interval is longer.
RETRY_MAX_SECONDS = 120

MAX_COMMENTS = 1000
SENT_COMMENTS = 300
MAX_CANDIDATES = 100
# The deleted comments, and the banned authors, remembered of a chat.
MAX_REMOVED = 1000
# From the end of a comment's seconds until its words leave the state: the
# overlay counts from when the show reaches it, and then takes it away.
CLEAR_SECONDS = 2

THREAD = "AutonaTelopComments"

IDLE = "idle"
STARTING = "starting"
RUNNING = "running"
PAUSED = "paused"
ENDED = "ended"
ERROR = "error"

KEY_MISSING = "key_missing"
KEY_INVALID = "key_invalid"
API_DISABLED = "api_disabled"
QUOTA = "quota"
NOT_FOUND = "not_found"
NOT_LIVE = "not_live"
CHAT_DISABLED = "chat_disabled"
FORBIDDEN = "forbidden"
REQUEST_FAILED = "request_failed"
# The one that does not end the reading (``retrying``).
NETWORK = "network"
CODES = (KEY_MISSING, KEY_INVALID, API_DISABLED, QUOTA, NOT_FOUND, NOT_LIVE,
         CHAT_DISABLED, FORBIDDEN, REQUEST_FAILED, NETWORK)

# A refusal's reasons (error.errors[].reason and error.details[].reason).
_REASONS = (
    (QUOTA, {"quotaExceeded", "dailyLimitExceeded"}),
    (NETWORK, {"rateLimitExceeded", "userRateLimitExceeded",
               "userRequestsExceedRateLimit", "RATE_LIMIT_EXCEEDED",
               "backendError", "internalError"}),
    (API_DISABLED, {"accessNotConfigured", "SERVICE_DISABLED"}),
    (KEY_INVALID, {"keyInvalid", "keyExpired", "API_KEY_INVALID",
                   "API_KEY_EXPIRED", "API_KEY_SERVICE_BLOCKED",
                   "API_KEY_HTTP_REFERRER_BLOCKED",
                   "API_KEY_IP_ADDRESS_BLOCKED",
                   "API_KEY_ANDROID_APP_BLOCKED", "API_KEY_IOS_APP_BLOCKED",
                   "ipRefererBlocked", "CREDENTIALS_MISSING"}),
    (ENDED, {"liveChatEnded"}),
    (CHAT_DISABLED, {"liveChatDisabled"}),
    (NOT_FOUND, {"liveChatNotFound", "videoNotFound"}),
)

# What takes one message back, beside a tombstone (whose id is the message's).
# Neither is in the API's current list of types; taken in should one come.
_DELETIONS = {
    "messageDeletedEvent": ("messageDeletedDetails", "deletedMessageId"),
    "messageRetractedEvent": ("messageRetractedDetails",
                              "retractedMessageId"),
}

_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_WATCH_HOSTS = frozenset({
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtube-nocookie.com", "www.youtube-nocookie.com"})
# Marks that turn the direction of the text after them.
_DIRECTION_MARKS = frozenset("\u200e\u200f\u061c\u202a\u202b\u202c\u202d"
                             "\u202e\u2066\u2067\u2068\u2069")


class KeyUnsupported(Exception):
    """This platform cannot encrypt the key (DPAPI is Windows')."""


class NotReading(Exception):
    """There is no reading to pause or resume."""


class TooManyCandidates(Exception):
    """MAX_CANDIDATES are picked already."""


class _Failure(Exception):
    """A call that brought nothing: a code of CODES, or ENDED."""

    def __init__(self, code, badRequest=False):
        super().__init__(code)
        self.code = code
        self.badRequest = badRequest


class _Comment:
    """One comment. The candidates hold the list's own object: nothing
    changes in it but ``removed``."""

    def __init__(self, key, videoId, author, channelId, text, publishedAt,
                 at, afterPause):
        self.id = key
        self.videoId = videoId      # a candidate can be another stream's
        self.author = author
        self.channelId = channelId
        self.text = text
        self.publishedAt = publishedAt
        self.at = at
        self.afterPause = afterPause
        self.removed = False

    def Payload(self):
        return {"id": self.id, "videoId": self.videoId,
                "author": self.author, "text": self.text,
                "publishedAt": self.publishedAt,
                "afterPause": self.afterPause}


class _Chat:
    """The chat the list is of: the place in it, and what was taken back."""

    def __init__(self, key, videoId):
        self.id = key
        self.videoId = videoId
        self.token = None
        self.deleted = {}       # message ids
        self.bans = {}          # channelId: until when (epoch seconds)


class _Job:
    """One reading of a stream, from a Start to its end."""

    def __init__(self, videoId, title, pausesBefore):
        self.videoId = videoId
        self.title = title
        # How many of the pauses are from before it.
        self.pausesBefore = pausesBefore
        self.chat = None        # the _Chat, once found
        self.read = False       # the chat was read by it
        self.paused = False
        self.retrying = False
        self.gap = False


class _Pace:
    """One kind of call, whichever job made it."""

    def __init__(self):
        self.at = None          # when the last one ended (None: none yet)
        self.failures = 0       # in a row


def Interval(hours):
    """Seconds between two reads for the quota to last `hours`: 90 % of it
    (9,000 units) at 5 units a read."""
    return max(MIN_INTERVAL_SECONDS, math.ceil(2 * hours))


def VideoId(url):
    """The video a YouTube URL (or a bare id) names; ValueError."""
    if not isinstance(url, str) or len(url) > 2000:
        raise ValueError("not a YouTube URL")
    url = url.strip()
    if _VIDEO_ID.fullmatch(url):
        return url
    parts = urlsplit(url if "://" in url else "https://" + url)
    if parts.scheme.lower() not in ("http", "https"):
        raise ValueError("not a YouTube URL")
    host = (parts.hostname or "").lower()
    path = parts.path.strip("/").split("/")
    video = ""
    if host in ("youtu.be", "www.youtu.be"):
        video = path[0]
    elif host == "studio.youtube.com":
        if len(path) >= 2 and path[0] == "video":
            video = path[1]
    elif host in _WATCH_HOSTS:
        if path == ["watch"]:
            video = parse_qs(parts.query).get("v", [""])[0]
        elif len(path) >= 2 and path[0] in ("live", "shorts", "embed"):
            video = path[1]
    if not _VIDEO_ID.fullmatch(video):
        raise ValueError("not a YouTube URL")
    return video


def _Text(value):
    """One line of at most TEXT_MAX characters, with no control character."""
    if not isinstance(value, str):
        return ""
    line = " ".join(value.replace("\t", " ").splitlines())
    line = "".join(mark for mark in line
                   if unicodedata.category(mark) not in ("Cc", "Cs")
                   and mark not in _DIRECTION_MARKS)
    return line.strip()[:TelopService.TEXT_MAX].strip()


def _Dict(value):
    return value if isinstance(value, dict) else {}


def _String(value):
    return value if isinstance(value, str) else ""


def _Remember(held, key, value):
    """held[key] = value, as the newest of at most MAX_REMOVED."""
    held.pop(key, None)
    held[key] = value
    if len(held) > MAX_REMOVED:
        del held[next(iter(held))]


def _Moment(text):
    """An RFC 3339 time as epoch seconds, or None."""
    try:
        moment = datetime.fromisoformat(text)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _Refusal(response):
    """The _Failure an answer that is not 200 stands for."""
    status = response.status_code
    try:
        error = _Dict(_Dict(response.json()).get("error"))
    except ValueError:
        error = {}
    reasons = {_String(_Dict(row).get("reason"))
               for field in ("errors", "details")
               for row in (error.get(field)
                           if isinstance(error.get(field), list) else [])}
    for code, known in _REASONS:
        if reasons & known:
            return _Failure(code)
    if status == 429 or status == 408 or status >= 500 or status < 400:
        return _Failure(NETWORK)
    if status == 401:
        return _Failure(KEY_INVALID)
    if status == 403:
        return _Failure(FORBIDDEN)
    if status == 404:
        return _Failure(NOT_FOUND)
    return _Failure(REQUEST_FAILED, badRequest=status == 400)


class TelopComments:
    instance = None

    def __init__(self, keyPath=KEY_PATH, protect=None, unprotect=None,
                 get=None, clock=time.monotonic, now=time.time):
        """`protect` / `unprotect`: the key's cipher (DPAPI by default).
        `get`: requests.get's signature. `clock` measures the waits, `now`
        (epoch seconds) says when it was paused."""
        self.keyPath = os.path.abspath(keyPath)
        self.keySupported = protect is not None or sys.platform == "win32"
        self._protect = protect or (
            lambda data: PluginSecrets.Protect(data, entropy=_KEY_ENTROPY))
        self._unprotect = unprotect or (
            lambda data: PluginSecrets.Unprotect(data, entropy=_KEY_ENTROPY))
        self._get = get or requests.get
        self._clock = clock
        self._now = now
        self._keyLock = threading.Lock()
        self._keySet = None         # None: not looked at yet
        self._showLock = threading.Lock()
        self._cond = threading.Condition()
        self._thread = None
        self._closed = False
        self._settingsLock = threading.Lock()
        self._settings = None       # TelopService's, once read
        self._job = None            # the reading going on
        self._last = None           # the one before, once it is over
        self._chat = None
        self._looks = _Pace()       # videos.list
        self._reads = _Pace()       # liveChatMessages.list
        self._polling = 0.0         # YouTube's own least wait for a read
        # No call of either kind before (after a failure).
        self._retryAt = -math.inf
        self._over = (IDLE, "")     # the status with no job, and its code
        # [from, to] in epoch seconds (to: None while paused), the stream's.
        self._pauses = []
        self._usedUnits = 0
        self._comments = {}
        self._candidates = {}
        # What Show() put on air, and its shownAt (None: being shown).
        self._onAir = None
        self._onAirAt = None
        self._clearTimer = None     # under _showLock
        # From the clock: a page kept open over a restart must not find the
        # number it had before.
        self._version = int(now() * 1000)

    # ── the key ──────────────────────────────────────────────────────────

    def _Key(self):
        """The key, or "" for none (another PC's or user's file reads as
        none). OSError when the file is there but cannot be read now."""
        try:
            with open(self.keyPath, "rb") as file:
                blob = file.read()
        except FileNotFoundError:
            return ""
        try:
            key = self._unprotect(blob).decode("ascii")
        except Exception as error:
            logger.warning("telop comments: the API key could not be "
                           f"decrypted ({type(error).__name__})")
            return ""
        return key if _KEY.fullmatch(key) else ""

    def KeySet(self):
        with self._keyLock:
            if self._keySet is None:
                try:
                    self._keySet = bool(self._Key())
                except OSError:
                    return True
            return self._keySet

    def SetKey(self, key):
        """Save the API key. ValueError (which does not hold it) for what is
        no key, KeyUnsupported off Windows, OSError."""
        if not isinstance(key, str) or not _KEY.fullmatch(key.strip()):
            raise ValueError("not an API key")
        if not self.keySupported:
            raise KeyUnsupported
        with self._keyLock:
            ImageImport.WriteFile(
                self.keyPath, self._protect(key.strip().encode("ascii")))
            self._keySet = True
        self._ForgetKeyError()

    def ClearKey(self):
        """Forget the API key; a reading going on ends at its next call."""
        with self._keyLock:
            try:
                os.remove(self.keyPath)
            except FileNotFoundError:
                pass
            self._keySet = False

    def _ForgetKeyError(self):
        with self._cond:
            if self._over[1] in (KEY_MISSING, KEY_INVALID):
                self._over = (IDLE, "")

    # ── the settings ─────────────────────────────────────────────────────

    def Settings(self):
        """As saved; the defaults while the file cannot be read."""
        with self._settingsLock:
            if self._settings is None:
                try:
                    self._settings = TelopService.CommentSettings()
                except OSError:
                    return TelopService.COMMENT_DEFAULTS
            return self._settings

    def UpdateSettings(self, changes):
        """ValueError, OSError. The interval is the next wait's."""
        with self._settingsLock:
            self._settings = TelopService.UpdateCommentSettings(changes)
            return self._settings

    # ── the reading, from the page ───────────────────────────────────────

    def Start(self, url):
        """Read the chat of the stream `url` names (ValueError when it names
        none). Returns at once: how it went is Status()'s."""
        videoId = VideoId(url)
        with self._cond:
            if self._closed:
                raise NotReading
            last = self._job or self._last
            self._EndPause()
            self._last = None
            self._job = _Job(
                videoId,
                last.title if last and last.videoId == videoId else "",
                len(self._pauses))
            self._Wake()

    def Pause(self):
        """Call nothing until Resume(). NotReading when nothing is read."""
        with self._cond:
            if self._job is None:
                raise NotReading
            if not self._job.paused:
                self._job.paused = True
                self._pauses.append([self._now(), None])
                self._cond.notify_all()

    def Resume(self):
        with self._cond:
            if self._job is None:
                raise NotReading
            if self._job.paused:
                self._job.paused = False
                self._EndPause()
                self._Wake()

    def Stop(self):
        with self._cond:
            self._Over(IDLE)

    def Shutdown(self, timeout=1.0):
        """The shells' close: nothing is called or shown any more, and a
        comment on air leaves the state before it is last saved. A request
        under way is left to its daemon thread after `timeout` seconds
        (False). Not called holding StateManager.lock."""
        with self._cond:
            self._closed = True
            self._Over(IDLE)
            thread = self._thread
        with self._showLock:
            self._CancelClear()
            TelopService.HideComment()
        if thread is None:
            return True
        try:
            thread.join(timeout)
        except RuntimeError:    # its own thread, or never started
            return False
        return not thread.is_alive()

    # The next three: under _cond.

    def _EndPause(self):
        if self._pauses and self._pauses[-1][1] is None:
            self._pauses[-1][1] = self._now()

    def _Over(self, status, code=""):
        if self._job is not None:
            self._last, self._job = self._job, None
        self._EndPause()
        self._over = (status, code)
        self._cond.notify_all()

    def _Wake(self):
        if self._thread is None:
            thread = threading.Thread(
                target=self._Run, name=THREAD, daemon=True)
            try:
                thread.start()
            except Exception as error:
                logger.error("telop comments: no thread to read on "
                             f"({type(error).__name__})")
                self._Over(ERROR, REQUEST_FAILED)
                return
            self._thread = thread
        self._cond.notify_all()

    # ── the reading, on its thread ───────────────────────────────────────

    def _Run(self):
        try:
            while self._Turn():
                pass
        except Exception as error:
            logger.error("telop comments: the thread failed "
                         f"({type(error).__name__})")
        finally:
            with self._cond:
                # Not after a normal end: the next Start's can be there.
                if self._thread is threading.current_thread():
                    self._thread = None
                    self._Over(ERROR, REQUEST_FAILED)

    def _Turn(self):
        """One wait or one call. False: there is nothing to call."""
        interval = Interval(self.Settings()["hours"])
        with self._cond:
            due = self._Due(interval)
            if due is None:
                # Under the lock: the next Start makes another thread.
                self._thread = None
                return False
            if due > 0:
                self._cond.wait(due)
                return True
            job = self._job
        try:
            self._Step(job)
        except Exception as error:
            # No traceback: a request's own can say what was read.
            logger.error("telop comments: the reading failed "
                         f"({type(error).__name__})")
            self._Finish(job, ERROR, REQUEST_FAILED)
        return True

    def _Due(self, interval):
        """Seconds until the next call, or None for none. Under _cond."""
        job = self._job
        if job is None or job.paused:
            return None
        if job.chat is None:
            pace, wait = self._looks, LOOK_SECONDS
        else:
            pace, wait = self._reads, max(interval, self._polling)
        due = self._retryAt
        if pace.at is not None:
            due = max(due, pace.at + wait)
        return max(0, due - self._clock())

    def _BackOff(self, pace, interval):
        """A passing failure: the next call, further away each time. Under
        _cond."""
        pace.failures += 1
        self._retryAt = self._clock() + min(
            interval * 2 ** min(pace.failures - 1, 10),
            max(interval, RETRY_MAX_SECONDS))

    def _Step(self, job):
        """The job's next call, and what comes of it."""
        try:
            if job.chat is None:
                self._Resolve(job)
            else:
                self._Read(job)
        except _Failure as failure:
            self._Fail(job, failure)

    def _Call(self, job, path, units, params, pace):
        """GET `path`; the answer, or None when the job was over by then.
        _Failure."""
        interval = Interval(self.Settings()["hours"])
        try:
            key = self._Key()
        except OSError:
            with self._cond:
                self._BackOff(pace, interval)
            raise _Failure(NETWORK) from None
        if not key:
            raise _Failure(KEY_MISSING)
        with self._cond:
            if self._job is not job or job.paused:
                return None
            self._usedUnits += units
            # Again when it ends; an unforeseen error leaves this one.
            pace.at = self._clock()
        failure = None
        try:
            response = self._get(
                API + path, params=params, headers={"X-Goog-Api-Key": key},
                timeout=TIMEOUT_SECONDS, allow_redirects=False)
            if response.status_code != 200:
                failure = _Refusal(response)
            else:
                data = response.json()
                if not isinstance(data, dict):
                    failure = _Failure(NETWORK)
        except (requests.RequestException, ValueError, OSError) as error:
            # Its type only: its text holds the request.
            logger.info("telop comments: a request failed "
                        f"({type(error).__name__})")
            failure = _Failure(NETWORK)
        with self._cond:
            # The job over by now or not: the next one keeps to it.
            pace.at = self._clock()
            if failure is None:
                pace.failures = 0
            elif failure.code == NETWORK:
                self._BackOff(pace, interval)
            if self._job is not job:
                return None
        if failure is not None:
            raise failure
        return data

    def _Resolve(self, job):
        data = self._Call(job, "videos", VIDEO_UNITS, {
            "part": "snippet,liveStreamingDetails", "id": job.videoId},
            self._looks)
        if data is None:
            return
        items = data.get("items")
        if not isinstance(items, list) or not items:
            raise _Failure(NOT_FOUND)
        video = _Dict(items[0])
        live = _Dict(video.get("liveStreamingDetails"))
        chatId = _String(live.get("activeLiveChatId"))
        with self._cond:
            if self._job is not job:
                return
            job.title = _Text(_Dict(video.get("snippet")).get("title"))
            job.retrying = False
            if chatId:
                self._Enter(job, chatId)
                return
        # On the air with no chat, or not on the air.
        raise _Failure(CHAT_DISABLED if live.get("actualStartTime")
                       and not live.get("actualEndTime") else NOT_LIVE)

    def _Enter(self, job, chatId):
        """The stream's chat is found: on from the place in it, or the list
        is this stream's from now on. Under _cond."""
        chat = self._chat
        if chat is None or chat.id != chatId:
            if chat is None or chat.videoId != job.videoId:
                self._pauses = self._pauses[job.pausesBefore:]
                if self._comments:
                    self._comments = {}
                    self._version += 1
            chat = self._chat = _Chat(chatId, job.videoId)
            self._polling = 0.0
        job.chat = chat

    def _Read(self, job):
        params = {"part": "id,snippet,authorDetails",
                  "liveChatId": job.chat.id, "maxResults": 2000}
        if job.chat.token:
            params["pageToken"] = job.chat.token
        data = self._Call(job, "liveChat/messages", MESSAGES_UNITS, params,
                          self._reads)
        if data is None:
            return
        items = data.get("items")
        with self._cond:
            if self._job is not job:
                return
            job.read = True
            job.retrying = False
            job.chat.token = (_String(data.get("nextPageToken"))
                              or job.chat.token)
            polling = data.get("pollingIntervalMillis")
            self._polling = (polling / 1000 if type(polling) in (int, float)
                             and polling > 0 else 0)
            hide = self._Take(
                job.chat, items if isinstance(items, list) else [])
            if data.get("offlineAt"):
                self._Over(ENDED)
        if hide is not None:
            TelopService.HideComment(hide)

    def _Fail(self, job, failure):
        if failure.code == ENDED:
            self._Finish(job, ENDED)
            return
        with self._cond:
            if self._job is not job:
                return
            if failure.badRequest and job.chat and job.chat.token:
                # What an outdated page token is answered with.
                job.chat.token = None
                job.gap = True
                job.retrying = True
                self._polling = 0.0
                return
            if failure.code == NETWORK:
                job.retrying = True
                return
        self._Finish(job, ERROR, failure.code)

    def _Finish(self, job, status, code=""):
        with self._cond:
            if self._job is not job:
                return
            self._Over(status, code)
        logger.info(f"telop comments: the reading is over ({code or status})")

    # ── the comments (under _cond) ───────────────────────────────────────

    def _Take(self, chat, items):
        """Take in an answer's messages, in their order. The shownAt of a
        comment to take off air, or None."""
        hide = None
        changed = False
        for item in items:
            item = _Dict(item)
            key = _String(item.get("id"))
            snippet = _Dict(item.get("snippet"))
            kind = snippet.get("type")
            at = _Moment(snippet.get("publishedAt"))
            if kind == "tombstone" or kind in _DELETIONS:
                if kind in _DELETIONS:
                    details, field = _DELETIONS[kind]
                    key = _String(_Dict(snippet.get(details)).get(field))
                if not key:
                    continue
                _Remember(chat.deleted, key, True)
                gone = self._Remove(lambda comment: comment.id == key)
            elif kind == "userBannedEvent":
                channel = _String(_Dict(_Dict(
                    snippet.get("userBannedDetails")).get(
                        "bannedUserDetails")).get("channelId"))
                # What they wrote until then: a time-out read again later
                # does not take what came after it.
                if not channel:
                    continue
                until = max(math.inf if at is None else at,
                            chat.bans.get(channel, -math.inf))
                _Remember(chat.bans, channel, until)
                gone = self._Remove(
                    lambda comment: comment.channelId == channel
                    and comment.at <= until)
            else:
                changed = self._Add(chat, key, kind, snippet, at, _Dict(
                    item.get("authorDetails"))) or changed
                continue
            changed = gone or changed
            if self._onAir is not None and self._onAir.removed:
                hide, self._onAir = self._onAirAt, None
        if changed:
            ordered = sorted(self._comments.values(),
                             key=lambda comment: comment.at)
            self._comments = {comment.id: comment
                              for comment in ordered[-MAX_COMMENTS:]}
            self._version += 1
        return hide

    def _Remove(self, matches):
        gone = False
        for held in (self._comments, self._candidates):
            for comment in [each for each in held.values() if matches(each)]:
                comment.removed = True
                del held[comment.id]
                gone = True
        # It may be in neither by now.
        if self._onAir is not None and matches(self._onAir):
            self._onAir.removed = True
        return gone

    def _Add(self, chat, key, kind, snippet, at, author):
        if (not key or key in self._comments or key in chat.deleted
                or snippet.get("hasDisplayContent") is False):
            return False
        if kind == "textMessageEvent":
            text = snippet.get("displayMessage")
        elif kind == "superChatEvent":
            text = _Dict(snippet.get("superChatDetails")).get("userComment")
        elif kind == "memberMilestoneChatEvent":
            text = _Dict(snippet.get("memberMilestoneChatDetails")).get(
                "userComment")
        else:
            return False
        text = _Text(text)
        if not text:
            return False
        publishedAt = snippet.get("publishedAt")
        if at is None:
            at = self._now()
            publishedAt = datetime.fromtimestamp(at, timezone.utc).isoformat()
        channel = _String(author.get("channelId"))
        if channel and at <= chat.bans.get(channel, -math.inf):
            return False
        # A candidate dropped from the list, read again: the same object.
        candidate = self._candidates.get(key)
        if candidate is not None:
            self._comments[key] = candidate
            return True
        self._comments[key] = _Comment(
            key, chat.videoId, _Text(author.get("displayName")),
            channel, text, publishedAt, at,
            any(begin <= at and (end is None or at < end)
                for begin, end in self._pauses))
        return True

    # ── the operator's picks ─────────────────────────────────────────────

    def AddCandidate(self, key):
        """False when no comment has that id; TooManyCandidates."""
        with self._cond:
            if key in self._candidates:
                return True
            comment = self._comments.get(key)
            if comment is None:
                return False
            if len(self._candidates) >= MAX_CANDIDATES:
                raise TooManyCandidates
            self._candidates[key] = comment
            self._version += 1
            return True

    def DeleteCandidate(self, key):
        with self._cond:
            if self._candidates.pop(key, None) is None:
                return False
            self._version += 1
            return True

    def Show(self, key, withAuthor):
        """Put a comment of either list on air. The state's ``telop``, or
        None for an id in neither (deleted meanwhile, too)."""
        seconds = self.Settings()["seconds"]
        with self._showLock:
            with self._cond:
                comment = self._comments.get(key) or self._candidates.get(key)
                if comment is None or self._closed:
                    return None
                # Before it is on air: deleted from here on, it is seen
                # below or by _Take.
                self._onAir, self._onAirAt = comment, None
            shown = TelopService.ShowComment(
                comment.text, comment.author if withAuthor else "", seconds)
            with self._cond:
                removed = comment.removed
                if not removed:
                    self._onAirAt = shown["shownAt"]
            if removed:
                TelopService.HideComment(shown["shownAt"])
                return None
            self._ClearLater(shown)
            return shown

    # The next two: under _showLock.

    def _CancelClear(self):
        if self._clearTimer is not None:
            self._clearTimer.cancel()
            self._clearTimer = None

    def _ClearLater(self, shown):
        """Take the words of a comment whose seconds are over out of the
        state. Nothing comes of it once that one is off the air, or
        another telop is on: HideComment asks for its own ``shownAt``."""
        self._CancelClear()
        if shown["seconds"] == 0:
            return
        timer = threading.Timer(shown["seconds"] + CLEAR_SECONDS,
                                TelopService.HideComment, [shown["shownAt"]])
        timer.daemon = True
        try:
            timer.start()
        except Exception as error:
            # It is on air all the same; Hide() and the close clear it.
            logger.error("telop comments: no timer to clear the state "
                         f"({type(error).__name__})")
            return
        self._clearTimer = timer

    # ── what the page shows ──────────────────────────────────────────────

    def Status(self, version=None):
        """Everything but the lists when `version` is the one they have.
        ``comments``: the newest SENT_COMMENTS, the oldest first;
        ``older``: there are some before them."""
        keySet = self.KeySet()
        settings = self.Settings()
        with self._cond:
            job = self._job
            shown = job or self._last
            status, code = self._over
            if job is not None:
                code = NETWORK if job.retrying else ""
                status = (PAUSED if job.paused
                          else RUNNING if job.read else STARTING)
            data = {
                "version": self._version, "status": status, "code": code,
                "retrying": job is not None and job.retrying,
                "gap": shown is not None and shown.gap,
                "video": {"id": shown.videoId if shown else "",
                          "title": shown.title if shown else ""},
                "keySet": keySet, "keySupported": self.keySupported,
                "settings": settings,
                "interval": Interval(settings["hours"]),
                "usedUnits": self._usedUnits,
                "older": len(self._comments) > SENT_COMMENTS,
                "changed": version != self._version,
            }
            if data["changed"]:
                data["candidates"] = [
                    comment.Payload() for comment in self._candidates.values()]
                data["comments"] = [
                    comment.Payload() for comment in list(
                        self._comments.values())[-SENT_COMMENTS:]]
        return data
