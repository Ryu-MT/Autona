"""Setting and clearing the tournament (大会の設定・解除, ADR-005 S4f).

Until S4f a tournament was set or cleared through four entrances that did
not agree:

- the EVENT panel's button and the sidebar's "Set tournament" opened the Qt
  URL dialog, which resolved an admin/brackets URL with a start.gg request
  *on the GUI thread* and re-fetched even the loaded URL;
- the panel's and the sidebar's "clear" called the adapter's
  ``SetTournament(None)``, which kept the selected game;
- /api/v1, the legacy route and Socket.IO emitted the adapter's
  ``tournament_url_update`` as a command, which re-fetched nothing already
  loaded, took the event form only, and -- cleared -- forgot the selected
  game (a slot of the same signal, in bootstrap's wiring).

Now every entrance calls this service, and the differences that were meant
are arguments: ``SetTournament(url, force, fetchMedia)`` and
``ClearTournament()``. What it does, in order:

1. an admin/brackets URL (``start.gg/admin/tournament/<t>/brackets/<id>``)
   is resolved to its event URL by a job of the task executor (a start.gg
   request), never on the caller's thread; an event URL is normalised
   (``/events/`` -> ``/event/``, anything after the event slug dropped),
   and so is a Hivee URL (to its event page's, core/HiveeUrl.py: an older
   overlay URL's token dropped);
2. on the main thread (the injected ``onMain``): the URL is saved
   (settings.json ``TOURNAMENT_URL``), the provider adapter loads it -- and
   a tournament newly loaded (a re-fetch with ``force`` too) turns the
   modded content off: the game loader is asked to load the game it ends
   on without them (the injected ``turnModsOff``; ADR-005 S-final SF-5b-1,
   the Qt window's mods checkbox did it until then, the desktop only) -- or
   the selected game is forgotten (``GameAssetCatalog.ForgetSelection``:
   owner's decision 2, every clear; ``game.selected`` goes False) and the
   adapter unloads the tournament (its ``tournament_changed`` then shows no
   game), with no game loaded again, all in one save cycle -- and the
   adapter announces the URL to the shell (the sidebar's buttons);
3. with ``fetchMedia``, the tournament's icon and banner are fetched
   (``TournamentMediaService.FetchMedia``).

A set or clear that comes after another one wins: an admin URL whose
resolution answers after a later set / clear is dropped.

How the newest set / clear is going is published in the state (ADR-005
S4g; S4g review M1), so that every client sees it without asking:
``tournamentInfo.load`` -- ``{status, error, revision}``, shaped like
``tournamentInfo.media`` -- with ``tournamentInfo.url``, the URL set last,
beside it. status: ``idle`` (none set), ``resolving`` (an admin URL),
``loading`` (the tournament's data being fetched), ``loaded``, or ``error``
with what went wrong -- ``unresolved`` (the admin URL stood for no event:
nothing changed), ``key_rejected`` (Hivee answered 401 to the community's
API key saved for its origin: the provider's payload says so,
``LOAD_ERROR_KEY``) or ``load_failed`` (the data did not come: start.gg or
Hivee did not answer, there is no such event, the adapter's load raised, or
the payload did not apply). Every set / clear takes the next revision, published by the
call itself on the caller's thread, so a request answered (/api/v1's 202)
is in the state already; its progress keeps that revision. The data's
arrival is the shell's to report (``PayloadApplied``, from
bootstrap.wire_tournament_data); the adapter drops the data of a
tournament replaced meanwhile. The launch seeds ``idle``
(StateSchema.SeedPanelState) and the restore then loads.

Lock order: ``StateManager.lock``, then this service's own lock, which is
held only around its own fields -- nothing is called with it held.

The provider adapter is injected (``provider``: an object with
``LoadTournament(url, initialLoading, force)``, ``UnloadTournament()``,
``AnnounceUrl(url)`` and a blocking ``ResolveEventUrl(url)``), because core
may not import it; so is the mods' turning off (``turnModsOff()``: the
shell's game loader, asked and not waited for). ``TournamentService
.instance`` is built by ``bootstrap_core()``. Import side effects: none
(pitfalls #1).
"""
import base64
import re
import threading

from loguru import logger

from . import HiveeUrl
from . import PluginSecrets
from . import StateSchema as schema
from .GameAssetCatalog import GameAssetCatalog
from .SettingsManager import SettingsManager
from .StateManager import StateManager
from .TaskExecutor import TaskExecutor
from .TournamentMediaService import TournamentMediaService

URL_SETTING = schema.TOURNAMENT_URL_SETTING
URL_PATH = f"{schema.TOURNAMENT_INFO_ROOT}.{schema.TOURNAMENT_URL_KEY}"
LOAD_PATH = f"{schema.TOURNAMENT_INFO_ROOT}.{schema.TOURNAMENT_LOAD_KEY}"

# The two URL forms taken (the Qt dialog's validators, unchanged: searched,
# not anchored -- a pasted URL may carry a scheme, "www." and more path).
EVENT = "event"
ADMIN = "admin"
_URL_FORMS = (
    (EVENT, re.compile(r"start.gg/tournament/[^/]+/event[s]?/[^/]+")),
    (ADMIN, re.compile(r"start.gg/admin/tournament/[^/]+/brackets/[^/]+")),
)
_EVENT_PREFIX = re.compile(r"(.*start.gg/tournament/[^/]*/event[s]?/[^/]*)")
# A Hivee event's URL (core/HiveeUrl.py): loaded like an event URL, by the
# Hivee provider. A log line here shows a URL as it was asked for through
# HiveeUrl.Mask (an old overlay URL pasted again carries its token).
HIVEE = "hivee"

# The community API keys of Hivee sites (settings.json): a list of
# {"origin", "protected"}, one per origin -- the key encrypted for this
# Windows user (DPAPI, PluginSecrets' mechanism with an entropy of its own;
# base64): another user or another PC reads it as no key, and the operator
# enters it again. {"origin", "key"} is the key as it is: what was saved
# before (moved to the protected form at the next launch, Restore), and
# what is saved where DPAPI is not there (not Windows) -- settings.json is
# then not to be shared. A key is sent to its own origin only
# (HiveeDataProvider), and never published: the state, the READ APIs, out/
# and the log lines carry whether one is saved, not its value.
HIVEE_KEYS_SETTING = schema.HIVEE_KEYS_SETTING
_HIVEE_KEY_ENTROPY = b"Autona.HiveeKeys.1"
# {protected text: key} of the keys decrypted so far (each request asks
# for its key), and the protected texts that could not be decrypted
# (warned about once each); under _sealLock.
_unsealed = {}
_unreadable = set()
_sealLock = threading.Lock()


def _Seal(key):
    """`key` encrypted for this Windows user, as base64 text; None when
    DPAPI is not there or fails (logged by its kind only)."""
    try:
        blob = PluginSecrets.Protect(key.encode("utf-8"),
                                     entropy=_HIVEE_KEY_ENTROPY)
    except Exception as error:
        logger.warning("Tournament: the Hivee API key could not be "
                       f"encrypted ({type(error).__name__})")
        return None
    text = base64.b64encode(blob).decode("ascii")
    with _sealLock:
        _unsealed[text] = key
    return text


def _Unseal(text):
    """The key `text` (_Seal's) holds; None when it cannot be decrypted
    (another user's or PC's, damaged), warned about once."""
    with _sealLock:
        if text in _unsealed:
            return _unsealed[text]
        if text in _unreadable:
            return None
    try:
        key = PluginSecrets.Unprotect(base64.b64decode(text, validate=True),
                                      entropy=_HIVEE_KEY_ENTROPY
                                      ).decode("utf-8")
    except Exception as error:
        with _sealLock:
            first = text not in _unreadable
            _unreadable.add(text)
        if first:
            logger.warning(
                "Tournament: a saved Hivee API key could not be decrypted "
                f"({type(error).__name__}; saved by another Windows user or "
                "on another PC?): enter it again on the Event page")
        return None
    with _sealLock:
        _unsealed[text] = key
    return key
# What a community API key looks like (Hivee's src/lib/public-api/auth.ts).
_HIVEE_KEY = re.compile(r"^hv_[0-9a-f]{40}$")

# What SetTournament answers.
STARTED = "started"
INVALID_URL = "invalid_url"

# How the newest set / clear is going (tournamentInfo.load; see the module
# docstring).
IDLE = "idle"
RESOLVING = "resolving"
LOADING = "loading"
LOADED = "loaded"
ERROR = "error"
# What went wrong, with ERROR ("" otherwise).
UNRESOLVED = "unresolved"
LOAD_FAILED = "load_failed"
KEY_REJECTED = "key_rejected"

# A provider payload's key that says why its load failed (KEY_REJECTED):
# read here, never published (TournamentInfoService skips the payload's
# "_" keys).
LOAD_ERROR_KEY = "_loadError"

# What SetHiveeKey / ClearHiveeKey answer when the tournament URL is no
# Hivee one, and SetHiveeKey when the key is not a key's shape.
NOT_HIVEE = "not_hivee"
INVALID_KEY = "invalid_key"


def UrlKind(url):
    """EVENT or ADMIN when `url` is a start.gg URL of that form, HIVEE when
    it is a Hivee event's URL (core/HiveeUrl.py), else None."""
    if not isinstance(url, str):
        return None
    for kind, pattern in _URL_FORMS:
        if pattern.search(url):
            return kind
    if HiveeUrl.IsHiveeUrl(url):
        return HIVEE
    return None


def NormalizeEventUrl(url):
    """An event URL up to its event slug, with start.gg's "/events/" made
    "/event/" (the API does not take the plural) -- what the dialog and the
    web operation each did. A Hivee URL becomes its event page's URL
    (HiveeUrl.Normalize). Anything else is returned as it is."""
    if UrlKind(url) == HIVEE:
        return HiveeUrl.Normalize(url)
    if not isinstance(url, str) or "start.gg" not in url:
        return url
    match = _EVENT_PREFIX.match(url)
    if not match:
        return url
    return match.group(0).replace("/events/", "/event/")


class TournamentService:
    """The tournament's set / clear (see the module docstring)."""

    instance: "TournamentService" = None

    def __init__(self, provider, onMain, turnModsOff=None):
        """`provider`: the tournament provider adapter (see the module
        docstring). `onMain(fn)` runs `fn` on the main thread: right away
        when called there, queued otherwise (the GUI executor).
        `turnModsOff()` asks the shell's game loader to load the game it
        ends on without its modded content, and returns without waiting
        for it (bootstrap_core() passes the web operations' turn_mods_off,
        which reaches the loader both shells register: core's GameLoader
        .TurnModsOff decides what to ask); None: a
        tournament newly loaded leaves the mods as they are."""
        self._provider = provider
        self._onMain = onMain
        self._turnModsOff = turnModsOff
        # Every SetTournament / ClearTournament takes the next generation;
        # an apply that is not the newest one's is dropped.
        self._lock = threading.Lock()
        self._generation = 0
        # The loaded tournament's data -- LOADING until its payload is
        # reported, then LOADED / ERROR -- and the generation that loaded
        # it. What a set of the loaded URL again (not re-fetched) reports.
        self._data = (IDLE, "")
        self._dataGeneration = 0

    # ── reading ──────────────────────────────────────────────────────────

    @staticmethod
    def TournamentUrl() -> str:
        """The tournament URL last set ("" when none): settings.json's
        TOURNAMENT_URL, which survives a restart (Restore loads it) -- a
        Hivee URL saved in an older form in its event page's
        (HiveeUrl.Canonical: an old overlay URL's token is never handed
        on). Also what the state, the READ APIs and out/ show."""
        url = SettingsManager.Get(URL_SETTING, "")
        return HiveeUrl.Canonical(url) if isinstance(url, str) else ""

    # ── the Hivee API keys ───────────────────────────────────────────────

    @staticmethod
    def _SavedHiveeKeys() -> list:
        """The saved entries as they are, {"origin", "protected"} or
        {"origin", "key"} (entries of another shape left out)."""
        keys = SettingsManager.Get(HIVEE_KEYS_SETTING, [])
        return [entry for entry in (keys if isinstance(keys, list) else [])
                if isinstance(entry, dict)
                and isinstance(entry.get("origin"), str)
                and (isinstance(entry.get("protected"), str)
                     or isinstance(entry.get("key"), str))]

    @staticmethod
    def _HiveeKeys() -> list:
        """The saved keys, [{"origin", "key"}] (decrypted; one that cannot
        be is left out)."""
        keys = []
        for entry in TournamentService._SavedHiveeKeys():
            protected = entry.get("protected")
            key = _Unseal(protected) if isinstance(protected, str) \
                else entry["key"]
            if key is not None:
                keys.append({"origin": entry["origin"], "key": key})
        return keys

    @staticmethod
    def _Sealed(origin, key) -> dict:
        """The entry `key` is saved as for `origin`: protected, else (no
        DPAPI) as it is."""
        text = _Seal(key)
        if text is not None:
            return {"origin": origin, "protected": text}
        logger.warning(f"Tournament: the Hivee API key of {origin} is saved "
                       "unencrypted in settings.json (do not share the file)")
        return {"origin": origin, "key": key}

    @staticmethod
    def ProtectSavedHiveeKeys():
        """Move the keys saved as they are (before they were encrypted) to
        the protected form. Nothing when there is none, or DPAPI is not
        there (they stay as they are). Any thread."""
        if not any("protected" not in entry
                   for entry in TournamentService._SavedHiveeKeys()):
            return
        moved = 0
        try:
            with SettingsManager.lock:
                SettingsManager.PrepareWrite()
                keys = []
                for entry in TournamentService._SavedHiveeKeys():
                    if "protected" not in entry:
                        text = _Seal(entry["key"])
                        if text is None:
                            return
                        entry = {"origin": entry["origin"], "protected": text}
                        moved += 1
                    keys.append(entry)
                SettingsManager.SetMany([(HIVEE_KEYS_SETTING, keys)])
        except Exception as error:
            logger.warning("Tournament: the saved Hivee API keys could not "
                           f"be encrypted ({type(error).__name__})")
            return
        logger.info(f"Tournament: {moved} saved Hivee API key(s) encrypted")

    @staticmethod
    def HiveeKey(origin):
        """The community API key saved for the Hivee site at `origin`, or
        None. The provider's, for its requests to that origin only; never
        published or logged. Any thread."""
        for entry in TournamentService._HiveeKeys():
            if entry["origin"] == origin:
                return entry["key"]
        return None

    @staticmethod
    def HiveeKeyStatus():
        """Whether a key is saved for the tournament URL's Hivee site:
        {"origin", "configured"}; None when the tournament URL is no Hivee
        one. What the READ API shows of the keys (GET /api/v1/tournament)."""
        target = HiveeUrl.Parse(TournamentService.TournamentUrl())
        if target is None:
            return None
        return {"origin": target.origin,
                "configured": TournamentService.HiveeKey(target.origin)
                is not None}

    def SetHiveeKey(self, key) -> str:
        """Save `key` as the community API key of the tournament URL's Hivee
        site (one per origin: it replaces the one saved), and load the
        tournament again with it (force: the provider's reads so far were
        made without it). STARTED; NOT_HIVEE (nothing saved) when the URL is
        no Hivee one; INVALID_KEY when `key` is not a key's shape. Raises
        SettingsUnreadable while settings.json cannot be read (nothing
        saved). Any thread."""
        if not isinstance(key, str) or not _HIVEE_KEY.match(key.strip()):
            return INVALID_KEY
        return self._WriteHiveeKey(key.strip())

    def ClearHiveeKey(self) -> str:
        """Forget the key of the tournament URL's Hivee site (nothing when
        none is saved) and load the tournament again without it. STARTED, or
        NOT_HIVEE; raises as SetHiveeKey."""
        return self._WriteHiveeKey(None)

    def _WriteHiveeKey(self, key) -> str:
        url = self.TournamentUrl()
        target = HiveeUrl.Parse(url)
        if target is None:
            return NOT_HIVEE
        # The list written is made from the saved one (PrepareWrite under the
        # lock: never from the stand-in of a file that could not be read).
        sealed = None if key is None else self._Sealed(target.origin, key)
        with SettingsManager.lock:
            SettingsManager.PrepareWrite()
            keys = [entry for entry in self._SavedHiveeKeys()
                    if entry["origin"] != target.origin]
            if sealed is not None:
                keys.append(sealed)
            SettingsManager.SetMany([(HIVEE_KEYS_SETTING, keys)])
        logger.info(f"Tournament: the Hivee API key of {target.origin} was "
                    f"{'saved' if key is not None else 'removed'}")
        self.SetTournament(url, force=True)
        return STARTED

    @staticmethod
    def Load() -> dict:
        """How the newest set / clear is going, as published:
        tournamentInfo.load's {"status", "error", "revision"} (see the
        module docstring). Any thread."""
        return schema.ReadTournamentLoad()

    # ── setting / clearing ───────────────────────────────────────────────

    def SetTournament(self, url, force=False, fetchMedia=False,
                      initialLoading=False) -> str:
        """Load the tournament at `url`, a start.gg event or admin/brackets
        URL or a Hivee event's URL; STARTED. The loaded URL again is not
        re-fetched unless `force`.
        With `fetchMedia`, the tournament's icon and banner are fetched once
        it is loaded. INVALID_URL (nothing changes) when `url` is none of
        these. Any thread; the load itself runs on the main thread (right
        away when called there with an event or Hivee URL). Started, its
        status (resolving / loading) is published at the next revision
        before this returns."""
        kind = UrlKind(url)
        if kind is None:
            logger.warning(
                f"Tournament: refusing the URL {HiveeUrl.Mask(repr(url))}")
            return INVALID_URL
        generation = self._NextGeneration(
            RESOLVING if kind == ADMIN else LOADING)
        if kind in (EVENT, HIVEE):
            self._onMain(lambda: self._Apply(
                generation, NormalizeEventUrl(url), force, fetchMedia,
                initialLoading))
            return STARTED

        def resolved(eventUrl):
            if UrlKind(eventUrl) != EVENT:
                unresolved()
                return
            self._onMain(lambda: self._Apply(
                generation, NormalizeEventUrl(eventUrl), force, fetchMedia,
                initialLoading))

        def unresolved(error=None):
            # Nothing changes (S4f): the tournament loaded until now stays.
            # Told to whoever asked through the status, not only logged
            # (S4f review L14).
            logger.error(
                f"Tournament: {url} could not be resolved "
                "to an event")
            self._SetStatus(generation, ERROR, UNRESOLVED)

        TaskExecutor.instance.submit(
            self._provider.ResolveEventUrl, url,
            task_name="tournament URL", then=resolved, on_error=unresolved)
        return STARTED

    def ClearTournament(self):
        """Unload the tournament: its URL is forgotten, the tournament info
        is emptied, and so is the selected game. Any thread; the clear
        itself runs on the main thread (right away when called there).
        Idle is published at the next revision before this returns."""
        generation = self._NextGeneration(IDLE)
        self._onMain(lambda: self._ApplyClear(generation))

    def Restore(self):
        """Load the tournament URL saved by the last session, as the launch's
        restore (the payload keeps the fields the operator edited). Nothing
        when there is none. A Hivee URL saved in an older form (an overlay
        URL and its token) is saved in its event page's first: the token
        does not stay in settings.json; so are Hivee API keys saved
        unencrypted (ProtectSavedHiveeKeys)."""
        self.ProtectSavedHiveeKeys()
        url = self.TournamentUrl()
        saved = SettingsManager.Get(URL_SETTING, "")
        if url and saved != url:
            logger.info("Tournament: the saved Hivee URL is moved to its "
                        "event page's form")
            SettingsManager.Set(URL_SETTING, url)
        if url:
            self.SetTournament(url, initialLoading=True)

    def PayloadApplied(self, data, applied):
        """The shell's report of a tournament payload (tournament_data_
        updated) having been applied -- `applied` False when it failed
        (TournamentInfoService.ApplyProviderPayload). It settles the load
        the status is waiting for: LOADED, or ERROR / LOAD_FAILED when the
        payload failed or carries no tournament name (what the provider
        answers when start.gg did not answer or has no such event) --
        ERROR / KEY_REJECTED when the payload says so (LOAD_ERROR_KEY: Hivee
        refused the API key saved for its origin). Ignored
        when no load is waiting (the empty payload of a clear, a late one).
        The URL is published again whatever it was: a payload that failed
        dropped it (TournamentInfoService.ApplyTournamentData). Main
        thread."""
        loaded = bool(applied) and isinstance(data, dict) and bool(
            data.get(schema.TOURNAMENT_NAME_KEY))
        with StateManager.lock:
            self._PublishUrl()
            with self._lock:
                if self._data[0] != LOADING:
                    return
                rejected = isinstance(data, dict) and data.get(
                    LOAD_ERROR_KEY) == KEY_REJECTED
                self._data = (LOADED, "") if loaded else (
                    ERROR, KEY_REJECTED if rejected else LOAD_FAILED)
                status, error = self._data
                # Published only while the set that loaded it is the newest
                # one: a later set still queued says LOADING for its own.
                current = self._dataGeneration == self._generation
            load = self.Load()
            if current and load["status"] == LOADING:
                self._Publish(status, error, load["revision"])

    # ── the published status ─────────────────────────────────────────────

    @staticmethod
    def _Publish(status, error, revision):
        # One write of the whole dict: a reader never sees half of it.
        StateManager.SetIfChanged(LOAD_PATH, {
            "status": status, "error": error, "revision": revision})

    def _PublishUrl(self):
        StateManager.SetIfChanged(URL_PATH, self.TournamentUrl())

    def _NextGeneration(self, status):
        """The next generation, its status published at the next revision
        (in the same hold of StateManager.lock: generations and revisions
        go up together)."""
        with StateManager.lock:
            with self._lock:
                self._generation += 1
                generation = self._generation
            self._Publish(status, "", self.Load()["revision"] + 1)
        return generation

    def _IsCurrent(self, generation):
        with self._lock:
            return generation == self._generation

    def _SetStatus(self, generation, status, error=""):
        """Publish the status of `generation` (at its revision), while it
        is the newest set / clear."""
        with StateManager.lock:
            if not self._IsCurrent(generation):
                return
            self._Publish(status, error, self.Load()["revision"])

    # ── on the main thread ───────────────────────────────────────────────

    def _Apply(self, generation, url, force, fetchMedia, initialLoading):
        if not self._IsCurrent(generation):
            logger.info(f"Tournament: {url} was superseded "
                        "before it loaded")
            return
        SettingsManager.Set(URL_SETTING, url)
        self._PublishUrl()
        # Waiting for the payload from here: it may be reported before the
        # load returns (a provider that answers at once).
        with self._lock:
            previous = self._data
            self._data = (LOADING, "")
            self._dataGeneration = generation
        try:
            reloaded = self._provider.LoadTournament(
                url, initialLoading=initialLoading, force=force)
        except Exception:
            # No payload is coming for it (S4g review L2): a failed load,
            # not one left loading.
            logger.opt(exception=True).error(
                f"Tournament: {url} could not be loaded")
            with self._lock:
                if self._dataGeneration == generation:
                    self._data = (ERROR, LOAD_FAILED)
            self._SetStatus(generation, ERROR, LOAD_FAILED)
            self._provider.AnnounceUrl(url)
            return
        if reloaded:
            # Where the window's mods checkbox was unchecked until SF-5b-1
            # (on tournament_changed, emitted inside the load): after the
            # load -- a new tournament, or the same one re-fetched with
            # `force` -- ahead of the announcement.
            self._TurnModsOff()
        with self._lock:
            if not reloaded and self._data == (LOADING, ""):
                # The loaded URL again, not re-fetched: what its data did.
                self._data = previous
            status, error = self._data
        self._SetStatus(generation, status, error)
        self._provider.AnnounceUrl(url)
        if fetchMedia:
            media = TournamentMediaService.instance
            if media is not None:
                media.FetchMedia()

    def _TurnModsOff(self):
        """A tournament newly loaded turns the modded content off (ADR-005
        S-final SF-5b-1): the game loader is asked to load the game it ends
        on without them (game.mods_active False). Both shells, through the
        injected `turnModsOff`; until SF-5b-1 the Qt window unchecked its
        mods checkbox on tournament_changed, which reloaded the game -- the
        desktop only. Asked, not waited for (the loader is a job).

        What is asked is the loader's (GameLoader.TurnModsOff, under its
        request lock): the selected game again without the mods when they
        are on and nothing is loading, else an intent the loader applies to
        what it loads next -- a game the operator asked for is not dropped
        -- and, once nothing waits, to the game it ends on; nothing when no
        game is selected (after a clear: the tournament's own game comes
        with its data, mods off). The game the tournament's data selects
        comes to this thread later (queued), as a request for the same game
        without reload: it keeps the reload it supersedes, or the loader's
        intent makes it one, so it does not undo this. A failed
        request is logged: the tournament is loaded all the same."""
        if self._turnModsOff is None:
            return
        try:
            self._turnModsOff()
        except Exception:
            logger.opt(exception=True).error(
                "Tournament: could not turn the modded content off")

    def _ApplyClear(self, generation):
        if not self._IsCurrent(generation):
            return
        # One save cycle for the clear's writes (ADR-005 S-final SF-5b-1
        # review): the URL, game.selected, the unload's (the tournament
        # info emptied, the match list and the set selection forgotten).
        # Readers in between read the live state, which each write sets at
        # once.
        with StateManager.SaveBlock():
            SettingsManager.Set(URL_SETTING, "")
            self._PublishUrl()
            # Ahead of the unload, whose empty payload waits for nothing.
            with self._lock:
                self._data = (IDLE, "")
            # Every clear forgets the selected game (owner's decision 2,
            # S4f): the next tournament's game is picked from it, not from
            # the last one's leftovers. Ahead of the unload, whose
            # tournament_changed the sidebar's game button re-reads the
            # selection on, and of the announcement. The state's
            # game.selected goes False there (ADR-005 S-final SF-5b-1), and
            # no game is loaded again: until SF-5b-1 the window's mods
            # checkbox, unchecked on that tournament_changed, asked for a
            # reload of "no game" (skipped).
            if GameAssetCatalog.instance is not None:
                GameAssetCatalog.instance.ForgetSelection()
            self._provider.UnloadTournament()
            self._provider.AnnounceUrl("")
