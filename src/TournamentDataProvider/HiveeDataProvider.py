"""The Hivee tournament provider: a Hivee event read through Hivee's public
API v1 (``{origin}/api/v1``, Hivee's ADR-0073), read only. core/HiveeUrl.py
has the URL (the event's page) and its origin.

What is read, one resource each (snake_case JSON in a ``data`` envelope):

- ``events/{id}``: the event (its title, dates, venue, cover image, its
  community's icon) and its programs (title, content -- ``smash_sp`` is
  Super Smash Bros. Ultimate --, format, pools, when they started);
- ``events/{id}/entrants``: the participants, each with their display name,
  the stream name (with an API key only), the X handle, the avatar, the
  characters they registered and their seed in each program;
- ``events/{id}/matches``: every match of the event (bracket, round, label,
  number, pool, state, the two slots with their participant, score and
  characters, the winner, where the winner and the loser go next, the
  station);
- ``events/{id}/stations`` (each station and the match on it) and
  ``events/{id}/stream-queue`` (the match on stream and the queue);
- ``programs/{id}/standings``: a program's placements.

No key: the public events of public communities. A community's API key
(``hv_…``; TournamentService.HiveeKey, saved per origin in settings.json) is
sent as ``Authorization: Bearer`` to the origin it was saved for and to no
other host, and never after a redirect (none is followed: a 3xx is a
failure that says to check the URL's host) -- every event of that
community, and the stream names, which are then the names used. A key Hivee
refuses (401 to a request that sent it; a 401 without one is an ordinary
failure) is warned about once, the tournament's load fails as
``key_rejected`` (TournamentService.LOAD_ERROR_KEY) and the provider sends
that key no more. Neither the key nor anything else secret is logged, put in
the state, the READ APIs or out/.

How it fits what the app asks a provider for:

- the tournament (``GetTournamentData``): the title, the venue's address,
  the start and end, the number of entrants; the icon is the community's,
  the banner the event's cover image. The game is SSBU when a program's
  content is ``smash_sp``: start.gg's SSBU id (``SSBU_STARTGG_ID``), selected
  the way a start.gg tournament's is. The characters are Hivee's SSBU codes
  mapped to the asset config's keys (``HIVEE_TO_SSBU``; its English name for
  a code the table does not know), on the colour entered (Hivee's 0-7, the
  skin) under the loaded game's codename when it is an SSBU game (a mod of
  it included), else the first scanned SSBU game's. A match's characters
  are read only when its program is SSBU's (``SsbuOnly``).
- the entrants (``GetEntrants``): the participants with a name into the
  player DB and the name candidates the way start.gg's are, with their X
  handle, avatar, characters (registered, else played) and seed -- never
  their participant id (it names a player within this event only) -- and
  the stream title's top entrants.
- the phases are the programs, their groups the pools (one group for a
  program without pools); their sets (``GetMatches``: the set selection),
  the match list (``GetAnalysisPhaseGroup``, start.gg's phase group shape,
  wired by Hivee's winner_to / loser_to) and a player's last sets
  (``GetLastSets``: a board slot's id is the participant's, tagged,
  ``PlayerId``) come from the matches. The adapter does not ask start.gg's
  statistics for such an id.
- the stream follow (core/SetFollowService.py): ``GetStations`` answers
  every station and one stream row (the event's stream queue);
  ``GetStationMatchsId`` the match on a station, ``GetStreamMatchId`` the
  match on stream (else the first one queued) whatever the stream is called,
  and ``GetMatch`` a match as a set in StartGGDataProvider.GetMatch's shape
  (Hivee's match id, a uuid string, is the set id). The stream queue is
  ``streamQueue.hivee`` (a fixed key).
- what an update writes (SetFollowService._PlayerUpdate): per event and
  match, outside the provider (a forced reload keeps it), each player's
  characters and their seed, X handle and avatar as last handed out
  (``_Memory``): a player's characters are written only when they changed
  since (``selection_changed``; writing them again would put back the skin
  the operator picked), and the seed, X handle and avatar when they were
  filled in since (``filled_in``). "Since the last read" is the provider's,
  not a board's: a read of the match by anything else in between -- v1's
  GET /sets/{id}, the legacy /get-match -- takes the change, and the
  board's next tick sees none (a change is seen once).
- the Top 8 (``GetTop8``, core/Top8Service.py): the matches of the double
  elimination program (the URL's ``?p=``, else the last one) as start.gg's
  phase group, through Top8Model.FromBracket.
- the standings (``GetStandings``, the result's import): the placements of
  the URL's program, else of the last program with a format that is not
  fed from a lower rank (a "B bracket" is not the event's result).
- what Hivee does not carry -- players' history across events -- answers
  empty. The head-to-head and the placement history are start.gg's only
  (AutonaStatsUtil.IsStartGG).

The request budget. Without a key Hivee takes 60 requests a minute from an
IP (300 a key, and 600 an IP whatever the key), a 304 included. Each
resource is kept and answers the reads after it: the live ones (the
matches, the stations, the stream queue) for ``LIVE_SECS`` (4 s), the
event and the entrants for ``SLOW_SECS`` (60 s), a program's standings for
``STANDINGS_SECS``, a read that failed for ``FAILURE_SECS``; a read made
while another read of the same resource is asking Hivee waits for its
answer (one asking with the same key, by this provider or a newer one),
and each request sends the ETag it has (``If-None-Match``: a 304
costs a request, but no body). ``GetMatch`` answers from the stream queue
(which the follow's tick reads anyway), then the stations when they are
fresh, then the matches -- no request of its own. The follow's 5-second
tick (each board: the set, the stream queue, a station's or the stream's
set) therefore asks at most each live resource once per ``LIVE_SECS``,
however many boards follow: the stream queue, the stations and the matches
15 times a minute at most -- 45 -- and the event and the entrants once each:
47 a minute in the worst case (a board following one match on stream: 12,
the stream queue alone). On top of that a hard cap, ``BUDGET`` (50 a minute
without a key, 250 with one): a read past it answers what it has (an older
payload) without asking. A 429 is not asked again for its ``Retry-After``
(answered the same way meanwhile). The budget and a 429's wait are kept per
origin, with a key and without one, and the payloads with their ETags per
event, outside the provider instances: a forced reload (再取得, an API key
saved or removed) neither gives the budget back nor asks during a 429's
wait (its first read of each resource asks again, with the ETag kept). A
payload answers only reads made with the key it was read with (or with
none): a key removed takes what it read along. They
are this app's: several PCs behind one address (one NAT) share Hivee's
limit of that address without knowing of each other -- three PCs following
at once can come near 60 a minute without a key.

A transient failure (a connection error, a 5xx) is asked again once after
``RETRY_WAIT_SECS``; a timeout, a 404 (no such event, or not readable without
a key -- Hivee does not say which), a 401 and a 429 are not, nor anything
once the app is stopping. Through a transient failure (a timeout included)
a read that is not strict answers the last payload, as one past the budget
does: the follow's state does not flicker through a short outage. A strict
read raises.

Threads: the reads come from jobs of the task executor (the follow, the
Top 8, the tournament's data, the media, the result), several at once, and
``GetMatch`` also from a web request's thread (the legacy /get-match,
Socket.IO's get_match, v1's GET /sets/{id}); the constructor and
``videogame`` are the adapter's, on the main thread. Nothing here needs the
GUI thread or holds a lock while asking Hivee. Import side effects: none
(pitfalls #1).
"""
import collections
import datetime
import hashlib
import re
import threading
import time
from collections import Counter, OrderedDict

import orjson
import requests
from loguru import logger

from ..AutonaPlayerDB import AutonaPlayerDB
from ..core import HiveeUrl
from ..core import Top8Model as top8
from ..core.Bracket import Bracket
from ..core.GameAssetCatalog import GameAssetCatalog
from ..core.PlayerDB import PlayerDB
from ..core.StreamService import StreamService
from ..core.TaskExecutor import TaskExecutor
from ..core.TournamentService import (
    KEY_REJECTED, LOAD_ERROR_KEY, TournamentService)
from ..Helpers.AutonaLocaleHelper import AutonaLocaleHelper
from .StartGGDataProvider import StartGGDataProvider
from .TournamentDataProvider import TournamentDataProvider

# start.gg's videogame id of Super Smash Bros. Ultimate: what the asset
# config's smashgg_game_id names the game by (GameAssetCatalog
# .GameFromStartGGId).
SSBU_STARTGG_ID = 1386
# The game's codename when no scanned game has that id.
SSBU_CODENAME = "ssbu"
# A program's content that is SSBU (Hivee's character titles).
SSBU_CONTENT = "smash_sp"

# The resources read (paths under the event, and the standings').
EVENT = "event"
ENTRANTS = "entrants"
MATCHES = "matches"
STATIONS = "stations"
STREAM_QUEUE = "stream-queue"
STANDINGS = "standings"

# A Hivee player's id on a board slot (`score.*.player.*.id`): the
# participant's id, which names them within this event only, tagged so that
# nothing takes it for a start.gg id (the adapter answers start.gg's
# statistics nothing for it). Never in the player DB.
PLAYER_ID_PREFIX = "hivee:"

# The phase of the matches that belong to no program.
NO_PROGRAM = "none"

# A match's bracket side, in the order a player goes through them: the
# winners side (or a single bracket's "main" and its third place match), the
# losers side, the grand final. A player's path never goes back.
_STAGES = {"main": 0, "third_place": 0, "winners": 0, "losers": 1,
           "grand_final": 2}

# A program's format as start.gg's bracketType ("" for one start.gg has no
# name for: matchmaking).
_BRACKET_TYPES = {
    "single_elim": "SINGLE_ELIMINATION",
    "double_elim": "DOUBLE_ELIMINATION",
    "round_robin": "ROUND_ROBIN",
    "swiss": "SWISS",
}
# The formats that rank the players (standings).
_RANKED = frozenset(_BRACKET_TYPES)

# How many of a player's sets the last sets list (start.gg's query asks 10).
LAST_SETS_KEPT = 10

# Hivee's SSBU character codes (Hivee's src/lib/ssbu/characters.ts) -> the
# character's key in the asset config (character_to_codename: its en_name).
# Hivee's English name is the config's key for every fighter; the config's
# "Random" has no Hivee code.
HIVEE_TO_SSBU = {
    "mario": "Mario",
    "donkey_kong": "Donkey Kong",
    "link": "Link",
    "samus": "Samus",
    "dark_samus": "Dark Samus",
    "yoshi": "Yoshi",
    "kirby": "Kirby",
    "fox": "Fox",
    "pikachu": "Pikachu",
    "luigi": "Luigi",
    "ness": "Ness",
    "captain_falcon": "Captain Falcon",
    "jigglypuff": "Jigglypuff",
    "peach": "Peach",
    "daisy": "Daisy",
    "bowser": "Bowser",
    "ice_climbers": "Ice Climbers",
    "sheik": "Sheik",
    "zelda": "Zelda",
    "dr_mario": "Dr. Mario",
    "pichu": "Pichu",
    "falco": "Falco",
    "marth": "Marth",
    "lucina": "Lucina",
    "young_link": "Young Link",
    "ganondorf": "Ganondorf",
    "mewtwo": "Mewtwo",
    "roy": "Roy",
    "chrom": "Chrom",
    "mr_game_and_watch": "Mr. Game & Watch",
    "meta_knight": "Meta Knight",
    "pit": "Pit",
    "dark_pit": "Dark Pit",
    "zero_suit_samus": "Zero Suit Samus",
    "wario": "Wario",
    "snake": "Snake",
    "ike": "Ike",
    "pokemon_trainer": "Pokémon Trainer",
    "diddy_kong": "Diddy Kong",
    "lucas": "Lucas",
    "sonic": "Sonic",
    "king_dedede": "King Dedede",
    "olimar": "Olimar",
    "lucario": "Lucario",
    "rob": "R.O.B.",
    "toon_link": "Toon Link",
    "wolf": "Wolf",
    "villager": "Villager",
    "mega_man": "Mega Man",
    "wii_fit_trainer": "Wii Fit Trainer",
    "rosalina_and_luma": "Rosalina & Luma",
    "little_mac": "Little Mac",
    "greninja": "Greninja",
    "mii_brawler": "Mii Brawler",
    "mii_swordfighter": "Mii Swordfighter",
    "mii_gunner": "Mii Gunner",
    "palutena": "Palutena",
    "pac_man": "Pac-Man",
    "robin": "Robin",
    "shulk": "Shulk",
    "bowser_jr": "Bowser Jr.",
    "duck_hunt": "Duck Hunt",
    "ryu": "Ryu",
    "ken": "Ken",
    "cloud": "Cloud",
    "corrin": "Corrin",
    "bayonetta": "Bayonetta",
    "inkling": "Inkling",
    "ridley": "Ridley",
    "simon": "Simon",
    "richter": "Richter",
    "king_k_rool": "King K. Rool",
    "isabelle": "Isabelle",
    "incineroar": "Incineroar",
    "piranha_plant": "Piranha Plant",
    "joker": "Joker",
    "hero": "Hero",
    "banjo_and_kazooie": "Banjo & Kazooie",
    "terry": "Terry",
    "byleth": "Byleth",
    "min_min": "Min Min",
    "steve": "Steve",
    "sephiroth": "Sephiroth",
    "pyra_mythra": "Pyra / Mythra",
    "kazuya": "Kazuya",
    "sora": "Sora",
}

# Hivee names a double elimination's rounds as start.gg does, but without
# the hyphen ("Winners Semi Final"); the round names are translated from
# start.gg's spelling (StartGGDataProvider.TranslateRoundName).
_UNHYPHENATED = re.compile(r" (Semi|Quarter) Final$")

# The stream queue's one stream (streamQueue.<this>).
STREAM_NAME = "hivee"

# The matches remembered per event (the newest ones), and the events.
_KEPT = 32
_EVENTS_KEPT = 4

# The character codes the table does not know, warned about once each.
_unknownCodes = set()
_unknownLock = threading.Lock()


# ── the characters ──────────────────────────────────────────────────────

def _Picks(characters):
    """[(config key, skin)] of a slot's or an entrant's characters (Hivee's
    [{"code", "name_en", "color"?, "content"?}]), in order: the key from the
    table, else Hivee's English name (logged, once a code); the skin is the
    colour entered (0-7), else 0. An entrant's characters of another title
    than SSBU are left out."""
    if not isinstance(characters, list):
        return []
    picks = []
    for character in characters:
        if not isinstance(character, dict):
            continue
        content = character.get("content")
        if content is not None and content != SSBU_CONTENT:
            continue
        code = character.get("code")
        name = HIVEE_TO_SSBU.get(code) if isinstance(code, str) else None
        if name is None:
            key = code if isinstance(code, str) else repr(code)
            with _unknownLock:
                first = key not in _unknownCodes
                _unknownCodes.add(key)
            if first:
                logger.warning(f"Hivee: unknown character code {code!r}")
            english = character.get("name_en")
            if not isinstance(english, str) or not english:
                continue
            name = english
        color = character.get("color")
        skin = color if isinstance(color, int) and not isinstance(
            color, bool) and 0 <= color <= 7 else 0
        picks.append((name, skin))
    return picks


def Characters(characters):
    """The asset config's keys of `characters`, in order (_Picks)."""
    return [name for name, _ in _Picks(characters)]


def Mains(characters, codename):
    """A player's `mains` (PlayerService.ApplyData's dict form) for
    `characters`: {codename: [[key, skin], ...]}; {} when none."""
    picks = _Picks(characters)
    if not picks:
        return {}
    return {codename: [[name, skin] for name, skin in picks]}


def _PickKey(characters):
    """What is compared across reads of a seat's characters."""
    return tuple(_Picks(characters))


def RoundName(label):
    """The board's round name for a Hivee round label: translated where it
    is start.gg's (the double elimination's), the label itself otherwise."""
    if not isinstance(label, str) or not label:
        return ""
    if not AutonaLocaleHelper.matchNames:
        # The round names are not loaded (a test, a shell that did not
        # load them): nothing to translate with.
        return label
    translated = StartGGDataProvider.TranslateRoundName(
        _UNHYPHENATED.sub(r" \1-Final", label))
    return translated or label


def RoundNameEn(label):
    """The English round text (match_en): the double elimination's label in
    start.gg's spelling; "" for one that is not English."""
    if not isinstance(label, str) or not label.isascii():
        return ""
    return _UNHYPHENATED.sub(r" \1-Final", label)


def PoolName(number):
    """A pool's name (tournament_pool)."""
    template = AutonaLocaleHelper.phaseNames.get("group") \
        if isinstance(AutonaLocaleHelper.phaseNames, dict) else None
    try:
        return (template or "Pool {0}").format(number)
    except (IndexError, KeyError, ValueError):
        return f"Pool {number}"


def _IsSsbu(game):
    """Whether a game config is SSBU: start.gg's SSBU id is its own or an
    alternate version's (GameAssetCatalog.GameFromStartGGId's test)."""
    if not isinstance(game, dict):
        return False
    ids = [game.get("smashgg_game_id")] + [
        alternate.get("smashgg_game_id")
        for alternate in game.get("alternate_versions") or []
        if isinstance(alternate, dict)]
    return str(SSBU_STARTGG_ID) in {str(i) for i in ids if i is not None}


def PlayerId(participantId):
    """A participant's id as a board slot's id (PLAYER_ID_PREFIX); "" for
    none."""
    if not isinstance(participantId, str) or not participantId:
        return ""
    return PLAYER_ID_PREFIX + participantId


def ParticipantOf(playerId):
    """The participant id in a slot's id made by PlayerId; None for any
    other id (a start.gg one, a local one)."""
    if isinstance(playerId, str) and playerId.startswith(PLAYER_ID_PREFIX):
        return playerId[len(PLAYER_ID_PREFIX):] or None
    return None


def _Int(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _Str(value):
    return value if isinstance(value, str) and value else ""


def _Epoch(text):
    """An ISO 8601 time as unix seconds (an int), or None."""
    if not isinstance(text, str) or not text:
        return None
    try:
        moment = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return int(moment.timestamp())


# ── the event's pieces ──────────────────────────────────────────────────

def Programs(event):
    """The event's programs (dicts with an id), in the event page's order."""
    programs = (event or {}).get("programs") if isinstance(event, dict) \
        else None
    if not isinstance(programs, list):
        return []
    return [p for p in programs if isinstance(p, dict) and p.get("id")]


def _ProgramsById(event):
    return {p["id"]: p for p in Programs(event)}


def _SsbuProgramIds(event):
    """The ids of the event's SSBU programs (content ``smash_sp``)."""
    return {p["id"] for p in Programs(event)
            if p.get("content") == SSBU_CONTENT}


def SsbuOnly(match, ssbuPrograms):
    """`match` with its slots' characters left out unless its program is
    one of `ssbuPrograms` (_SsbuProgramIds): Hivee's codes of another title
    are no SSBU character. `match` itself when they are kept, else a
    copy."""
    if match.get("program_id") in ssbuPrograms:
        return match
    slots = match.get("slots")
    if not isinstance(slots, list) or not any(
            isinstance(s, dict) and s.get("characters") for s in slots):
        return match
    copied = dict(match)
    copied["slots"] = [dict(s, characters=[]) if isinstance(s, dict) else s
                       for s in slots]
    return copied


def _HasPools(program):
    return (_Int((program or {}).get("pool_count")) or 1) > 1


def BracketType(program):
    """start.gg's bracketType of a program's format; "" when start.gg has
    none for it."""
    return _BRACKET_TYPES.get((program or {}).get("format"), "")


def MatchList(payload):
    """The matches of a matches payload (dicts with an id)."""
    if not isinstance(payload, list):
        return []
    return [m for m in payload if isinstance(m, dict) and m.get("id")]


def _Slots(match):
    """The match's two slots ({} for one missing)."""
    slots = match.get("slots")
    if not isinstance(slots, list):
        slots = []
    slots = [s if isinstance(s, dict) else {} for s in slots[:2]]
    return slots + [{}] * (2 - len(slots))


def _Pid(slot):
    pid = (slot or {}).get("participant_id")
    return pid if isinstance(pid, str) and pid else None


def _Round(match):
    return _Int(match.get("round")) or 0


def _Number(match):
    return _Int(match.get("match_number")) or 0


def _Progress(match):
    """Where a match sits on a player's way through a program: its side
    (_STAGES), round and number."""
    return (_STAGES.get(match.get("bracket"), 0), _Round(match),
            _Number(match))


def _PhaseId(match):
    return match.get("program_id") or NO_PROGRAM


def GroupId(match, programs):
    """The phase group a match is in: its program's pool when the program
    has pools, else the program."""
    program = programs.get(match.get("program_id"))
    pool = _Int(match.get("pool")) if _HasPools(program) else None
    return f"{_PhaseId(match)}#{'' if pool is None else pool}"


def _Winner(match):
    """The index of the slot that won (0 / 1), or None while undecided."""
    winner = match.get("winner_id")
    if not winner:
        return None
    for index, slot in enumerate(_Slots(match)):
        if _Pid(slot) == winner:
            return index
    return None


def _Completed(match):
    return match.get("state") == "completed" and _Winner(match) is not None


def Scores(match):
    """A match's [a, b]: the scores entered; a decided match whose scores
    do not say who won (a DQ, nothing entered) as start.gg answers one --
    the DQ'd side -1 against 0, else 1-0 to the winner. A score not
    entered is None."""
    slots = _Slots(match)
    scores = [_Int(slot.get("score")) for slot in slots]
    if not _Completed(match):
        return scores
    winner = _Winner(match)
    if None not in scores and scores[winner] > scores[1 - winner]:
        return scores
    dq = match.get("dq") if isinstance(match.get("dq"), dict) else {}
    loserDq = bool(dq.get("both")) or (
        dq.get("participant_id") is not None
        and dq.get("participant_id") == _Pid(slots[1 - winner]))
    decided = [None, None]
    decided[winner] = 0 if loserDq else 1
    decided[1 - winner] = -1 if loserDq else 0
    return decided


class Entrant:
    """What is known of a participant from the entrants
    (events/{id}/entrants): `name` (the stream name when Hivee gave one --
    an API key's --, else the display name), `twitter`, `avatar`, their
    registered characters and their seed in each program."""

    def __init__(self, raw):
        self.id = raw.get("id")
        self.displayName = _Str(raw.get("display_name"))
        self.name = _Str(raw.get("stream_name")) or self.displayName
        self.isTeam = bool(raw.get("is_team"))
        self.twitter = _Str(raw.get("x_handle"))
        player = raw.get("player") if isinstance(raw.get("player"),
                                                 dict) else {}
        self.avatar = _Str(player.get("avatar_url"))
        self.characters = raw.get("characters") \
            if isinstance(raw.get("characters"), list) else []
        self.memberIds = [m for m in raw.get("member_ids") or []
                          if isinstance(m, str)]
        self.seeds = {}
        for program in raw.get("programs") or []:
            if isinstance(program, dict) and program.get("program_id"):
                seed = _Int(program.get("seed"))
                self.seeds[program["program_id"]] = seed \
                    if seed is not None and seed > 0 else None

    def Seed(self, programId):
        return self.seeds.get(programId)


def EntrantIndex(payload):
    """{participant id: Entrant} of an entrants payload."""
    if not isinstance(payload, list):
        return {}
    return {raw["id"]: Entrant(raw) for raw in payload
            if isinstance(raw, dict) and isinstance(raw.get("id"), str)}


def _SlotName(slot, entrants):
    """A slot's player's name: the entrant's stream name (an API key's),
    else the slot's display name, else the entrant's; "" when Hivee hides
    it (no key, out of the public list) or the seat is not decided."""
    entrant = entrants.get(_Pid(slot))
    if entrant is not None and entrant.name != entrant.displayName:
        return entrant.name
    return _Str(slot.get("display_name")) or (
        entrant.name if entrant is not None else "")


def _LosersSide(match, matches):
    """(a from the losers side, b from the losers side) of a grand final:
    its reset both, its first set the player the losers final sent (by
    where the losers side's matches send their winner)."""
    if match.get("bracket") != "grand_final":
        return False, False
    slots = _Slots(match)
    if _Round(match) >= 2:
        return tuple(_Pid(slot) is not None for slot in slots)
    fromLosers = None
    for other in matches:
        link = other.get("winner_to")
        if other.get("bracket") == "losers" and isinstance(link, dict) \
                and link.get("match_id") == match.get("id"):
            fromLosers = other.get("winner_id")
            break
    return tuple(fromLosers is not None and _Pid(slot) == fromLosers
                 for slot in slots)


def Phases(event, matches):
    """The programs as start.gg's phases: each program's matches in groups
    -- its pools by number, or the program whole -- with the program's
    bracket type. A program with no match yet has no group; the matches of
    no program (or of one the event does not list) come last."""
    programs = _ProgramsById(event)
    phases = []
    seen = set()
    for program in Programs(event):
        seen.add(program["id"])
        phases.append({"id": program["id"],
                       "name": _Str(program.get("title")), "groups": []})
    for match in matches:
        phaseId = _PhaseId(match)
        if phaseId not in seen:
            seen.add(phaseId)
            phases.append({"id": phaseId, "name": "", "groups": []})
    byPhase = {phase["id"]: phase for phase in phases}
    groups = {}
    for match in matches:
        groupId = GroupId(match, programs)
        if groupId in groups:
            continue
        program = programs.get(match.get("program_id"))
        pool = _Int(match.get("pool")) if _HasPools(program) else None
        groups[groupId] = {
            "id": groupId,
            "name": PoolName(pool) if pool is not None else "",
            "bracketType": BracketType(program),
            "_pool": pool}
        byPhase[_PhaseId(match)]["groups"].append(groups[groupId])
    for phase in phases:
        phase["groups"].sort(key=lambda g: (
            g["_pool"] is None, g["_pool"] if g["_pool"] is not None else 0))
        for group in phase["groups"]:
            del group["_pool"]
    return phases


def _GroupMatches(event, matches, groupIds=None):
    """The matches of the groups `groupIds` (None: all), in the order of
    their phases and groups, then each group's progress."""
    programs = _ProgramsById(event)
    phases = Phases(event, matches)
    place = {group["id"]: (i, j) for i, phase in enumerate(phases)
             for j, group in enumerate(phase["groups"])}
    wanted = None if groupIds is None else {str(g) for g in groupIds}
    chosen = [m for m in matches
              if wanted is None or GroupId(m, programs) in wanted]
    return sorted(chosen, key=lambda m: (
        place.get(GroupId(m, programs), (0, 0)), _Progress(m)))


def _PlayedMains(matches, participantId, codename):
    """The characters a participant played in `matches`, most played first,
    as mains (one-element rows: the DB keeps its skin); {} for none."""
    counts = Counter()
    for match in matches:
        for slot in _Slots(match):
            if _Pid(slot) == participantId:
                for name in Characters(slot.get("characters")):
                    counts[name] += 1
    if not counts:
        return {}
    return {codename: [[name] for name, _ in counts.most_common()]}


def _LatestMains(matches, participantId, codename, entrant=None):
    """The characters of a participant's latest match that has some (by
    progress), else the ones they registered, as mains with their skins."""
    for match in sorted(matches, key=_Progress, reverse=True):
        for slot in _Slots(match):
            if _Pid(slot) == participantId:
                found = Mains(slot.get("characters"), codename)
                if found:
                    return found
    if entrant is not None:
        return Mains(entrant.characters, codename)
    return {}


def AnalysisGroup(event, matches, entrants, groupId, codename=SSBU_CODENAME):
    """One group's matches as StartGGDataProvider.GetAnalysisPhaseGroup's
    {entrants, sets, progressionsOut} (core.Bracket's input): the rounds
    keyed as start.gg's (the winners side or a single bracket positive, the
    losers side negative, the grand final -- and its reset -- after the last
    winners round), each round's matches by number, the round's name
    Hivee's label. A set's sides are the players' entrant numbers (their
    seed in the program, then numbers past the seeds for the players with
    none), and each set is wired to where Hivee sends its winner and loser
    (winner_to / loser_to). An entrant's player carries their name and
    mains (their latest characters) for the Top 8."""
    chosen = _GroupMatches(event, matches, [groupId])
    if not chosen:
        return {"entrants": [], "sets": {}, "progressionsOut": []}
    programId = chosen[0].get("program_id")

    numbers = {}
    taken = set()
    pids = []
    for match in chosen:
        for slot in _Slots(match):
            pid = _Pid(slot)
            if pid is not None and pid not in pids:
                pids.append(pid)
    for pid in pids:
        entrant = entrants.get(pid)
        seed = entrant.Seed(programId) if entrant is not None else None
        if seed is not None and seed not in taken:
            numbers[pid] = seed
            taken.add(seed)
    following = max(taken, default=0)
    names = {}
    for match in chosen:
        for slot in _Slots(match):
            pid = _Pid(slot)
            if pid is None:
                continue
            if pid not in numbers:
                following += 1
                numbers[pid] = following
            if not names.get(pid):
                names[pid] = _SlotName(slot, entrants)
    entrantRows = [{} for _ in range(max(numbers.values(), default=0))]
    for pid, number in numbers.items():
        entrantRows[number - 1] = {"players": [{
            "gamerTag": names.get(pid, ""),
            "mains": _LatestMains(chosen, pid, codename, entrants.get(pid)),
        }]}

    upper = max((_Round(m) for m in chosen
                 if _STAGES.get(m.get("bracket"), 0) == 0), default=0)

    def roundKey(match):
        stage = _STAGES.get(match.get("bracket"), 0)
        number = _Round(match) or 1
        if stage == 1:
            return -number
        if stage == 2:
            return upper + number
        return number

    ids = {m["id"] for m in chosen}
    slots = {m["id"]: [
        {"prereqType": "seed", "prereqId": None, "prereqPlacement": None,
         "seedNum": numbers.get(_Pid(slot))}
        for slot in _Slots(m)] for m in chosen}
    for match in chosen:
        for key, placement in (("winner_to", 1), ("loser_to", 2)):
            link = match.get(key)
            if not isinstance(link, dict) or link.get("match_id") not in ids:
                continue
            seat = {"a": 0, "b": 1}.get(link.get("seat"))
            if seat is None:
                continue
            slot = slots[link["match_id"]][seat]
            slot["prereqType"] = "set"
            slot["prereqId"] = match["id"]
            slot["prereqPlacement"] = placement

    sets = {}
    for match in chosen:
        sets.setdefault(str(roundKey(match)), []).append({
            "id": match["id"],
            "identifier": None,
            "score": Scores(match),
            "finished": _Completed(match),
            "slots": slots[match["id"]],
            "fullRoundText": RoundName(match.get("round_label") or ""),
        })
    return {"entrants": entrantRows, "sets": sets, "progressionsOut": []}


def _ProgramRank(event):
    """{program id: its place in time}: the programs by started_at (one not
    started after those that did), the event page's order between equals."""
    programs = Programs(event)
    ordered = sorted(
        range(len(programs)),
        key=lambda i: (not isinstance(programs[i].get("started_at"), str),
                       programs[i].get("started_at") or "", i))
    return {programs[i]["id"]: rank for rank, i in enumerate(ordered)}


def LastSets(event, matches, entrants, participantId):
    """A participant's decided sets, the latest first (the programs by
    when they started, then each one's progress), in
    StartGGDataProvider.GetLastSets' rows: the participant is player 1."""
    programs = _ProgramsById(event)
    rank = _ProgramRank(event)
    played = []
    for match in matches:
        if not _Completed(match):
            continue
        pids = [_Pid(slot) for slot in _Slots(match)]
        if participantId not in pids:
            continue
        played.append((match, pids.index(participantId)))
    played.sort(key=lambda step: (
        rank.get(step[0].get("program_id"), len(rank)), _Progress(step[0])),
        reverse=True)
    rows = []
    for match, index in played[:LAST_SETS_KEPT]:
        slots = _Slots(match)
        scores = Scores(match)
        programId = match.get("program_id")
        program = programs.get(programId)
        pool = _Int(match.get("pool")) if _HasPools(program) else None
        row = {"phase_id": "" if pool is None else str(pool),
               "phase_name": _Str((program or {}).get("title")),
               "round_name": RoundName(match.get("round_label") or "")}
        for number, seat in (("1", index), ("2", 1 - index)):
            entrant = entrants.get(_Pid(slots[seat]))
            row[f"player{number}_score"] = scores[seat] \
                if scores[seat] is not None else "0"
            # 0 for none, as start.gg's (a None is no delta row).
            row[f"player{number}_seed"] = (
                entrant.Seed(programId) if entrant is not None else None) or 0
            row[f"player{number}_team"] = ""
            row[f"player{number}_name"] = _SlotName(slots[seat], entrants)
        rows.append(row)
    return rows


def EntrantPlayers(event, entrants, matches, codename):
    """The participants with a name, once each, for the player DB and the
    stream title: (players, top entrants). A player is {"gamerTag"} and,
    when Hivee has them, "seed" (their first program's that gives one, in
    the event page's order), "twitter", "avatar" and "mains" (the characters
    they registered, else the ones they played, most played first) -- never
    their participant id (it names them in this event only). A team is not
    a player (its members are)."""
    order = [p["id"] for p in Programs(event)]
    players, top = [], []
    for pid, entrant in entrants.items():
        if entrant.isTeam or not entrant.name:
            continue
        seed = next((entrant.Seed(program) for program in order
                     if entrant.Seed(program) is not None), None)
        if seed is None:
            seed = next((s for s in entrant.seeds.values() if s is not None),
                        None)
        player = {"gamerTag": entrant.name}
        # No key for none: the merge would put None (or "") over a value.
        if seed is not None:
            player["seed"] = seed
        if entrant.twitter:
            player["twitter"] = entrant.twitter
        if entrant.avatar:
            player["avatar"] = entrant.avatar
        names = Characters(entrant.characters)
        mains = {codename: [[name] for name in names]} if names \
            else _PlayedMains(matches, pid, codename)
        if mains:
            player["mains"] = mains
        players.append(player)
        top.append({"seed": seed or 999999, "gamerTag": entrant.name})
    top.sort(key=lambda e: e["seed"])
    return players, top


def MainProgram(event, matches=None, named=""):
    """The program the result is read from: `named` (the URL's ``?p=``)
    when the event has it with a format that ranks, else the last program
    (the event page's order) with such a format that is not fed from a
    lower rank (its feeder's ranks start at 1, or it has none) -- else the
    last one with such a format. None when there is none."""
    programs = [p for p in Programs(event) if p.get("format") in _RANKED]
    if named:
        for program in programs:
            if program["id"] == named:
                return program
    main = [p for p in programs
            if not isinstance(p.get("feeder"), dict)
            or _Int(p["feeder"].get("rank_from")) in (None, 1)]
    if main:
        return main[-1]
    return programs[-1] if programs else None


def Top8Program(event, matches, named=""):
    """The double elimination program the Top 8 is read from: `named` when
    it is one, else the last one that has matches. None when there is
    none."""
    withMatches = {m.get("program_id") for m in matches}
    programs = [p for p in Programs(event)
                if p.get("format") == "double_elim"]
    for program in programs:
        if program["id"] == named:
            return program
    played = [p for p in programs if p["id"] in withMatches]
    return played[-1] if played else None


# ── what is remembered of a match ───────────────────────────────────────

class _Memory:
    """What is remembered of one event's matches (see the module
    docstring): {match id: {player key: what was handed out of them:
    "picks", and "seed" / "twitter" / "avatar" / "id" once known}}, the
    newest _KEPT."""

    def __init__(self):
        self.lock = threading.Lock()
        self.matches = OrderedDict()

    def Record(self, matchId):
        """Match `matchId`'s record, made when there is none. The caller
        holds the lock."""
        key = str(matchId).lower()
        record = self.matches.get(key)
        if record is None:
            record = self.matches[key] = {}
            while len(self.matches) > _KEPT:
                self.matches.popitem(last=False)
        else:
            self.matches.move_to_end(key)
        return record


class _Flight:
    """One read of a resource asking Hivee: the reads that come meanwhile
    with the same key (`credential`, _Fingerprint) from a provider of its
    `generation` or an older one wait for its answer."""

    def __init__(self, generation=0, credential=None):
        self.done = threading.Event()
        self.payload = None
        self.generation = generation
        self.credential = credential


class _Entry:
    """A resource as last read: when (monotonic), whether that read
    answered, whether a failure was a transient one (a timeout, a
    connection error, a 5xx: the last payload answers through it), the last
    payload that came (kept through a failure: what a 304, a read past the
    budget and a transient failure answer), its ETag and the key both were
    read with (_Fingerprint; None: no key), and the generation of the
    provider that settled it last (_Store)."""

    def __init__(self):
        self.generation = 0
        self.at = None
        self.ok = False
        self.transient = False
        self.payload = None
        self.etag = None
        self.credential = None


class _Store:
    """One event's resources ({resource: _Entry}), the reads of them
    asking Hivee now ({resource: _Flight}) and the generation of the newest
    provider made for the event (each one's is one more)."""

    def __init__(self):
        self.generation = 0
        self.entries = {}
        self.flights = {}


class _Gate:
    """The requests to one origin with a key or without one: their times
    (the budget) and the end of a 429's wait."""

    def __init__(self):
        self.asked = collections.deque()
        self.blockedUntil = 0.0


def _Fingerprint(key):
    """What tells the keys a payload was read with apart: a short SHA-256
    of the key; None for none. Never logged."""
    if not key:
        return None
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


class HiveeDataProvider(TournamentDataProvider):
    _request_timeout_secs = 10.0
    # How long a read answers the reads after it (see the module docstring).
    LIVE_SECS = 4.0
    SLOW_SECS = 60.0
    STANDINGS_SECS = 10.0
    FAILURE_SECS = 5.0
    # The most requests asked in any minute: without a key and with one.
    BUDGET = 50
    KEYED_BUDGET = 250
    BUDGET_WINDOW_SECS = 60.0
    # How long a 429 without a usable Retry-After holds the requests, and
    # the longest Retry-After taken.
    DEFAULT_RETRY_AFTER_SECS = 60
    MAX_RETRY_AFTER_SECS = 600
    # A transient failure is asked again once, after this wait (tests set
    # it to 0). The statuses that count as transient:
    RETRY_WAIT_SECS = 1.0
    _RETRY_STATUSES = frozenset({500, 502, 503, 504})
    # How much longer than the leader's worst case a read waits for a read
    # of the same resource under way.
    FLIGHT_MARGIN_SECS = 5.0

    # Outside the instances, which a forced reload (再取得, an API key saved
    # or removed) replaces: {(origin, event id): _Memory} (see the module
    # docstring) under _memoriesLock; under _lock, {(origin, event id):
    # _Store} -- the payloads, their ETags and the reads under way -- and
    # {(origin, with a key): _Gate} -- the budget and a 429's wait. A new
    # provider so starts with the budget spent so far and a 429's wait still
    # running; its own first read of each resource asks again (with the
    # ETag kept: a 304 when nothing changed), so a reload shows what Hivee
    # has now.
    _memories = OrderedDict()
    _memoriesLock = threading.Lock()
    _stores = OrderedDict()
    _gates = {}
    _lock = threading.Lock()

    def __init__(self, url, tshTdp) -> None:
        super().__init__(url, tshTdp)
        self.name = "Hivee"
        self.target = HiveeUrl.Parse(url)
        # A read settled by an older provider (a lower generation) answers
        # this one's reads as fresh only when they take any read that
        # answered (maxAge None).
        self._store, self._generation = self._StoreOf(self.target)
        self._memory = self._MemoryOf(self.target)
        # Under _lock: the fingerprint of the key Hivee refused (401) to
        # this provider -- what the tournament's load reports (key_rejected);
        # while it is the saved key, this provider asks nothing more -- and
        # the resources whose failure was warned about, until one answers.
        self._rejected = None
        self._warned = set()

    @property
    def keyRejected(self):
        """Whether Hivee refused the API key saved for the origin (401) to
        this provider."""
        with self._lock:
            return self._rejected is not None

    @classmethod
    def _MemoryOf(cls, target):
        if target is None:
            return _Memory()
        key = (target.origin, target.eventId)
        with cls._memoriesLock:
            memory = cls._memories.get(key)
            if memory is None:
                memory = cls._memories[key] = _Memory()
                while len(cls._memories) > _EVENTS_KEPT:
                    cls._memories.popitem(last=False)
            else:
                cls._memories.move_to_end(key)
            return memory

    @classmethod
    def _StoreOf(cls, target):
        """(the event's _Store, the generation of a provider made now)."""
        if target is None:
            return _Store(), 1
        key = (target.origin, target.eventId)
        with cls._lock:
            store = cls._stores.get(key)
            if store is None:
                store = cls._stores[key] = _Store()
                while len(cls._stores) > _EVENTS_KEPT:
                    cls._stores.popitem(last=False)
            else:
                cls._stores.move_to_end(key)
            store.generation += 1
            return store, store.generation

    def _GateOf(self, keyed):
        """The requests' gate of this origin with a key or without one. The
        caller holds _lock."""
        key = (self.target.origin, bool(keyed))
        gate = self._gates.get(key)
        if gate is None:
            gate = self._gates[key] = _Gate()
        return gate

    @classmethod
    def ForgetMemories(cls):
        """Drop what is remembered of every event's matches (tests)."""
        with cls._memoriesLock:
            cls._memories.clear()

    @classmethod
    def ForgetReads(cls):
        """Drop every event's payloads and every origin's budget and 429
        wait (tests)."""
        with cls._lock:
            cls._stores.clear()
            cls._gates.clear()

    # ── reading Hivee ────────────────────────────────────────────────────

    def _Path(self, resource):
        event = self.target.eventId
        if isinstance(resource, tuple) and resource[0] == STANDINGS:
            return f"/programs/{resource[1]}/standings"
        if resource == EVENT:
            return f"/events/{event}"
        return f"/events/{event}/{resource}"

    @staticmethod
    def _Name(resource):
        """A resource as the log lines name it."""
        return resource if isinstance(resource, str) else resource[0]

    def _Credential(self):
        return _Fingerprint(TournamentService.HiveeKey(self.target.origin))

    def _Fresh(self, entry, maxAge, credential):
        """Whether `entry` answers a read within `maxAge` seconds (None: any
        read that answered, whenever) with the key `credential` -- a payload
        read with another key (or with none, or with one since removed)
        never answers. The caller holds _lock."""
        if entry is None or not entry.ok or entry.payload is None \
                or entry.credential != credential:
            return False
        if maxAge is None:
            return True
        return (entry.generation >= self._generation
                and time.monotonic() - entry.at < maxAge)

    def _Cached(self, resource, maxAge):
        """The payload of `resource` read within `maxAge` seconds (None:
        any read that answered), asking nothing; None when there is
        none."""
        credential = self._Credential()
        with self._lock:
            entry = self._store.entries.get(resource)
            return entry.payload if self._Fresh(entry, maxAge, credential) \
                else None

    def _FlightWaitSecs(self):
        """How long a read waits for a read of the same resource under way:
        longer than the leader's worst case -- two attempts, each a connect
        and a read that can each take the whole timeout, and the retry wait
        between them."""
        return (2 * 2 * self._request_timeout_secs + self.RETRY_WAIT_SECS
                + self.FLIGHT_MARGIN_SECS)

    def _Read(self, resource, maxAge, strict=False):
        """The payload of `resource` (the ``data`` of its answer), or None
        when it could not be read. A read within `maxAge` seconds answers
        (None: any read that answered), a failure within FAILURE_SECS too;
        otherwise Hivee is asked, by one read at a time per resource, with
        no lock held: a read that comes meanwhile waits for that read's
        answer -- one asking with the same key, started by this provider or a
        newer one (after a forced reload, a read the older provider started,
        perhaps with another key, is not taken: this one asks itself).
        Unless `strict`, a transient failure (_Through) answers the last
        payload."""
        if self.target is None:
            logger.error("Hivee: the tournament URL is not a Hivee event's")
            return None
        credential = self._Credential()
        with self._lock:
            entry = self._store.entries.get(resource)
            if self._Fresh(entry, maxAge, credential):
                return entry.payload
            if entry is not None and not entry.ok and entry.at is not None \
                    and entry.generation >= self._generation \
                    and time.monotonic() - entry.at < self.FAILURE_SECS:
                return self._Through(entry, strict, credential)
            flight = self._store.flights.get(resource)
            leading = flight is None or flight.credential != credential \
                or flight.generation < self._generation
            if leading:
                flight = self._store.flights[resource] = _Flight(
                    self._generation, credential)
        if not leading:
            if not flight.done.wait(self._FlightWaitSecs()):
                logger.warning(f"Hivee: the {self._Name(resource)} read "
                               "under way did not answer in time")
                return None if strict else self._Held(
                    resource, "a read under way did not answer in time")
            if flight.payload is not None:
                return flight.payload
            with self._lock:
                return self._Through(self._store.entries.get(resource),
                                     strict, credential)
        payload = None
        try:
            payload = self._Request(resource)
        finally:
            with self._lock:
                # A newer provider's read may have taken the slot meanwhile.
                if self._store.flights.get(resource) is flight:
                    del self._store.flights[resource]
            flight.payload = payload
            flight.done.set()
        if payload is not None:
            return payload
        with self._lock:
            return self._Through(self._store.entries.get(resource), strict,
                                 credential)

    @staticmethod
    def _Through(entry, strict, credential):
        """What a read that failed answers: the last payload -- read with
        the key `credential` -- when the failure was transient (a timeout, a
        connection error, a 5xx) and the read is not `strict` -- the
        follow's state does not flicker through a short outage --, else
        None. The caller holds _lock."""
        if strict or entry is None or entry.ok or not entry.transient \
                or entry.credential != credential:
            return None
        return entry.payload

    def _Need(self, resource, maxAge, strict):
        """_Read, raising LookupError for a failure when `strict`."""
        payload = self._Read(resource, maxAge, strict)
        if payload is None and strict:
            raise LookupError(
                f"Hivee: the {self._Name(resource)} could not be read") \
                from None
        return payload

    def _Settle(self, resource, ok, payload=None, etag=None,
                transient=False, credential=None):
        """Record how a read of `resource` went: the payload it answered
        with `credential` (ok), or a failure, `transient` or not (the last
        payload kept). What it answers. A provider older than the one that
        settled it last (a forced reload since) does not record it: what it
        read is its own callers' only."""
        with self._lock:
            entry = self._store.entries.get(resource)
            if entry is not None and entry.generation > self._generation:
                return payload if ok else None
            if entry is None:
                entry = self._store.entries[resource] = _Entry()
            entry.generation = self._generation
            entry.at = time.monotonic()
            entry.ok = ok
            entry.transient = bool(transient) and not ok
            if ok:
                entry.payload = payload
                entry.credential = credential
                entry.etag = etag
            return entry.payload if ok else None

    def _Spend(self, keyed):
        """Whether a request may be made now -- not within a 429's wait,
        nor past the budget of the origin with a key or without (`keyed`)
        -- taking its place in the budget when it may."""
        budget = self.KEYED_BUDGET if keyed else self.BUDGET
        now = time.monotonic()
        with self._lock:
            gate = self._GateOf(keyed)
            if now < gate.blockedUntil:
                return False
            while gate.asked and now - gate.asked[0] >= \
                    self.BUDGET_WINDOW_SECS:
                gate.asked.popleft()
            if len(gate.asked) >= budget:
                return False
            gate.asked.append(now)
            return True

    def _Held(self, resource, why):
        """A read that may not ask now (`why`): what it has, as the read
        before it left it."""
        logger.debug(f"Hivee: the {self._Name(resource)} is not asked for "
                     f"({why}); the last read answers")
        credential = self._Credential()
        with self._lock:
            entry = self._store.entries.get(resource)
            # Only what was read with this provider's key (or with none, by
            # a provider with none): a key removed takes its payloads along.
            return entry.payload if entry is not None \
                and entry.credential == credential else None

    def _Warn(self, resource, message):
        """A failed read's warning: a resource that keeps failing is warned
        about once (debug until it answers again)."""
        with self._lock:
            first = resource not in self._warned
            self._warned.add(resource)
        if first:
            logger.warning(message)
        else:
            logger.debug(message)

    def _Answered(self, resource):
        """`resource` answered: its next failure is warned about again."""
        with self._lock:
            self._warned.discard(resource)

    def _Request(self, resource):
        """Ask Hivee for `resource` and settle it (_Settle): its payload,
        or None. A transient failure is asked again once after
        RETRY_WAIT_SECS, unless the app is stopping (the wait ends early
        when it starts to)."""
        outcome = self._RequestOnce(resource)
        if outcome == "retry":
            executor = TaskExecutor.instance
            name = self._Name(resource)
            if executor is not None:
                if executor.stopping.is_set():
                    return self._Settle(resource, False, transient=True)
                logger.info(f"Hivee: the {name} retrying once")
                if executor.stopping.wait(self.RETRY_WAIT_SECS):
                    return self._Settle(resource, False, transient=True)
            else:
                logger.info(f"Hivee: the {name} retrying once")
                threading.Event().wait(self.RETRY_WAIT_SECS)
            outcome = self._RequestOnce(resource)
        if isinstance(outcome, tuple):
            return outcome[1]
        if outcome == "held":
            return self._Held(resource, "the request budget or a 429")
        return self._Settle(resource, False,
                            transient=outcome in ("retry", "transient"))

    def _RequestOnce(self, resource):
        """One request: ("ok", payload) once settled, "retry" (a transient
        failure asked again), "transient" (one that is not: a timeout),
        "held" (not asked: the budget, a 429's wait) or "failed"."""
        executor = TaskExecutor.instance
        if executor is not None and executor.stopping.is_set():
            return "failed"
        key = TournamentService.HiveeKey(self.target.origin)
        credential = _Fingerprint(key)
        with self._lock:
            refused = credential is not None and credential == self._rejected
        if refused:
            # The key Hivee refused to this provider: not sent again.
            logger.debug(f"Hivee: the {self._Name(resource)} is not asked "
                         "for with the API key Hivee refused")
            return "failed"
        if not self._Spend(key is not None):
            return "held"
        name = self._Name(resource)
        headers = {"Accept": "application/json"}
        with self._lock:
            entry = self._store.entries.get(resource)
            etag = entry.etag if entry is not None \
                and entry.credential == credential else None
        if etag:
            headers["If-None-Match"] = etag
        if key:
            # To the origin it was saved for only (this provider's), and
            # never after a redirect (not followed).
            headers["Authorization"] = f"Bearer {key}"
        try:
            response = requests.get(
                HiveeUrl.ApiBase(self.target) + self._Path(resource),
                headers=headers, timeout=self._request_timeout_secs,
                allow_redirects=False)
        except Exception as e:
            # By its kind: an exception's text may carry a request's URL.
            self._Warn(resource, f"Hivee: the {name} could not be read "
                                 f"({type(e).__name__})")
            # A timeout has already taken up to the whole timeout: not
            # asked again. Checked first: requests.ConnectTimeout is both a
            # Timeout and a ConnectionError.
            if isinstance(e, requests.Timeout):
                return "transient"
            return "retry" if isinstance(e, requests.ConnectionError) \
                else "failed"
        status = response.status_code
        if status == 304:
            with self._lock:
                entry = self._store.entries.get(resource)
                kept = entry.payload if entry is not None \
                    and entry.credential == credential else None
                if kept is None and entry is not None:
                    # A 304 for what is not kept: asked again with no ETag
                    # next time.
                    entry.etag = None
            if kept is None:
                return "failed"
            self._Answered(resource)
            return "ok", self._Settle(resource, True, kept, etag, False,
                                      credential)
        if status == 401:
            if key is None:
                # Not the key's answer: none was sent.
                self._Warn(resource, f"Hivee: the {name} answered 401")
                return "failed"
            with self._lock:
                first = self._rejected is None
                self._rejected = credential
            if first:
                logger.warning(
                    f"Hivee: {self.target.origin} refused the API key saved "
                    "for it (401): it was revoked, or it is not this "
                    "community's. Check it on the Event page, or remove it")
            return "failed"
        if 300 <= status < 400:
            self._Warn(resource, f"Hivee: the {name} answered a redirect "
                                 f"({status}), which is not followed: check "
                                 "the host of the tournament URL (the event "
                                 "page's own host)")
            return "failed"
        if status == 404:
            self._Warn(resource, f"Hivee: the {name} answered 404 -- no such "
                                 "event, or it is not readable without the "
                                 "community's API key")
            return "failed"
        if status == 429:
            wait = self._RetryAfter(response)
            with self._lock:
                gate = self._GateOf(key is not None)
                gate.blockedUntil = max(gate.blockedUntil,
                                        time.monotonic() + wait)
            logger.warning(f"Hivee: too many requests (429); none for "
                           f"{wait} s")
            return "held"
        if status != 200:
            self._Warn(resource, f"Hivee: the {name} answered {status}")
            return "retry" if status in self._RETRY_STATUSES else "failed"
        try:
            body = orjson.loads(response.content)
        except Exception as e:
            self._Warn(resource, f"Hivee: the {name} did not answer JSON "
                                 f"({type(e).__name__})")
            return "failed"
        if not isinstance(body, dict) or "data" not in body:
            self._Warn(resource, f"Hivee: the {name} did not answer its "
                                 "envelope")
            return "failed"
        self._Answered(resource)
        headerEtag = response.headers.get("ETag") \
            if getattr(response, "headers", None) is not None else None
        return "ok", self._Settle(resource, True, body["data"], headerEtag,
                                  False, credential)

    def _RetryAfter(self, response):
        """A 429's Retry-After in seconds (DEFAULT_RETRY_AFTER_SECS when it
        has none that is a number), at most MAX_RETRY_AFTER_SECS."""
        headers = getattr(response, "headers", None) or {}
        try:
            wait = int(str(headers.get("Retry-After", "")).strip())
        except ValueError:
            wait = self.DEFAULT_RETRY_AFTER_SECS
        return max(1, min(wait, self.MAX_RETRY_AFTER_SECS))

    # ── what the reads are made of ───────────────────────────────────────

    def _Event(self, maxAge=None, strict=False):
        payload = self._Need(EVENT, self.SLOW_SECS if maxAge is None
                             else maxAge, strict)
        return payload if isinstance(payload, dict) else None

    def _Entrants(self, strict=False):
        """{participant id: Entrant}; {} when they could not be read
        (LookupError when `strict`)."""
        return EntrantIndex(self._Need(ENTRANTS, self.SLOW_SECS, strict))

    def _Matches(self, strict=False):
        """The matches, read within LIVE_SECS -- the characters of the
        ones of a program that is not SSBU's left out (SsbuOnly) --; None
        when they could not be read (LookupError when `strict`)."""
        payload = self._Need(MATCHES, self.LIVE_SECS, strict)
        if payload is None:
            return None
        ssbu = self._SsbuPrograms()
        return [SsbuOnly(match, ssbu) for match in MatchList(payload)]

    def _SsbuPrograms(self):
        """_SsbuProgramIds of the event (none when it could not be
        read)."""
        return _SsbuProgramIds(self._Event())

    def _StationNames(self):
        """{station id: name} of any stations read (asked for once when
        none was: the names do not change during an event)."""
        payload = self._Cached(STATIONS, None)
        if payload is None:
            payload = self._Read(STATIONS, None)
        return {s.get("id"): _Str(s.get("name"))
                for s in (payload if isinstance(payload, list) else [])
                if isinstance(s, dict)}

    @staticmethod
    def _Codename():
        """The codename the characters go under: the loaded game's when it
        is SSBU, else the first scanned SSBU game's, else "ssbu"."""
        catalog = GameAssetCatalog.instance
        if catalog is None:
            return SSBU_CODENAME
        snapshot = catalog.Current()
        if snapshot.codename and _IsSsbu(snapshot.game):
            return snapshot.codename
        return catalog.GameFromStartGGId(SSBU_STARTGG_ID) or SSBU_CODENAME

    def _StreamName(self):
        """What the event's one stream is called on the station row: the
        event's title."""
        event = self._Event(maxAge=None)
        title = (event or {}).get("title")
        return title if isinstance(title, str) and title else "Hivee"

    # ── the tournament ───────────────────────────────────────────────────

    def GetTournamentData(self, progress_callback=None, cancel_event=None):
        event = self._Event(maxAge=self.SLOW_SECS)
        if event is None:
            if self.keyRejected:
                return {LOAD_ERROR_KEY: KEY_REJECTED}
            return {}
        entrants = list(self._Entrants().values())
        players = [e for e in entrants if not e.isTeam]
        data = {
            "tournamentName": _Str(event.get("title")),
            "eventName": "",
            "address": _Str(event.get("venue_address"))
            or _Str(event.get("venue")),
            # The venue's place in short (tournamentInfo.location): the
            # prefecture's name, Hivee's only short one; "Online" for an
            # online event, as start.gg's.
            "location": "Online" if event.get("venue_type") == "online"
            else _Str(event.get("prefecture_name")),
            "numEntrants": len(players) or len(entrants),
        }
        for key, field in (("startAt", "starts_at"), ("endAt", "ends_at")):
            moment = _Epoch(event.get(field))
            if moment is not None:
                data[key] = moment
        if any(p.get("content") == SSBU_CONTENT for p in Programs(event)):
            self.videogame = SSBU_STARTGG_ID
            data["_videogame"] = SSBU_STARTGG_ID
        return data

    def _Image(self, strict, pick):
        event = self._Event(maxAge=self.SLOW_SECS, strict=strict)
        if event is None:
            return None
        url = pick(event)
        return url if isinstance(url, str) and url else None

    def GetIconURL(self, strict=False):
        """The community's icon; None when it has none. A read that failed:
        None, or LookupError when `strict` (TournamentMediaService tells the
        two apart)."""
        return self._Image(strict, lambda event: (
            event.get("community") or {}).get("icon_url")
            if isinstance(event.get("community"), dict) else None)

    def GetBannerURL(self, strict=False):
        """The event's cover image; as GetIconURL."""
        return self._Image(strict, lambda event: event.get("cover_image_url"))

    def GetEntrants(self, cancel_event=None):
        """The event's participants as the name candidates, as start.gg's
        entrants are (StartGGDataProvider.GetEntrantsWorker): the tournament
        filter a tournament loaded before set is dropped at once (queued to
        the GUI thread, ahead of any later tournament's) -- the whole player
        DB is the candidates until the entrants are read, and stays them
        when they cannot be -- then a job reads them (_EntrantsJob)."""
        if cancel_event is not None and cancel_event.is_set():
            return
        AutonaPlayerDB.ClearTournamentPlayers()
        executor = TaskExecutor.instance
        if executor is None:
            return
        executor.submit(self._EntrantsJob, cancel_event=cancel_event,
                        task_name="Hivee entrants")

    def _EntrantsJob(self, cancel_event=None):
        """The participants (EntrantPlayers) into the player DB -- their
        mains merged as start.gg's are, the DB's own mains of the game
        kept -- saved, made the name candidates, and handed to the stream
        title. Nothing once another tournament is loaded (`cancel_event`)
        or the app is stopping. A job of the task executor."""
        def stopped():
            executor = TaskExecutor.instance
            return (cancel_event is not None and cancel_event.is_set()) or (
                executor is not None and executor.stopping.is_set())

        if stopped():
            return
        payload = self._Read(ENTRANTS, self.SLOW_SECS)
        if payload is None or stopped():
            return
        entrants = EntrantIndex(payload)
        event = self._Event()
        codename = self._Codename()
        # The characters played, for the players who registered none: the
        # matches as they are (no request of their own when none was read).
        ssbu = _SsbuProgramIds(event)
        matches = [SsbuOnly(match, ssbu)
                   for match in MatchList(self._Cached(MATCHES, None))]
        players, top = EntrantPlayers(event, entrants, matches, codename)
        db = PlayerDB.instance
        if db is None:
            return
        tags = {PlayerDB.PlayerTag(player) for player in players}
        with db.lock:
            for player, tag in zip(players, map(PlayerDB.PlayerTag, players)):
                if not db.Contains(tag):
                    continue
                # The merge cannot take a stored string's mains apart.
                db.KeepStoredMains(tag)
                record = db.Get(tag)
                stored = PlayerDB.ParseMains(
                    record.get("mains") if isinstance(record, dict) else None)
                if stored.get(codename):
                    # The DB's own mains of the game stay: this event's
                    # characters only fill in a player with none.
                    player.pop("mains", None)
            db.AddPlayers(players, deferRefresh=True)
        db.SaveDB()
        AutonaPlayerDB.SetTournamentPlayers(tags, cancel_event=cancel_event)
        if StreamService.instance is not None:
            StreamService.instance.SetTopEntrants(top,
                                                  cancelled=cancel_event)
        db.NotifyChanged()
        logger.info(f"Hivee: {len(players)} entrants")

    # ── the stream follow ────────────────────────────────────────────────

    def GetStations(self, progress_callback=None, cancel_event=None,
                    strict=False):
        """Every station, and the event's stream (its stream queue) as one
        stream row: the station dialog's rows. A read that failed: []
        (LookupError when `strict`)."""
        payload = self._Need(STATIONS, self.LIVE_SECS, strict)
        if payload is None:
            return []
        stream = self._StreamName()
        rows = []
        for station in payload if isinstance(payload, list) else []:
            if not isinstance(station, dict) or not station.get("id"):
                continue
            rows.append({
                "type": "station", "id": station["id"],
                "identifier": _Str(station.get("name")),
                "stream": stream if station.get("type") == "stream" else ""})
        rows.append({"type": "stream", "id": None, "identifier": stream,
                     "stream": stream})
        return rows

    def GetStreamMatchId(self, streamName):
        """The match on stream -- else the first one queued -- as a set node
        ({"id"}), whatever `streamName` is: the event has one stream queue.
        None when there is none (or it could not be read)."""
        match = self._StreamMatches()
        return {"id": match[0]["id"]} if match else None

    def _StreamMatches(self):
        """The match on stream, then the ones queued, as they come."""
        payload = self._Read(STREAM_QUEUE, self.LIVE_SECS)
        return self._QueueMatches(payload)

    @staticmethod
    def _QueueMatches(payload):
        if not isinstance(payload, dict):
            return []
        matches = []
        current = payload.get("current_match")
        if isinstance(current, dict) and current.get("id"):
            matches.append(current)
        for item in payload.get("queue") or []:
            match = item.get("match") if isinstance(item, dict) else None
            if isinstance(match, dict) and match.get("id"):
                matches.append(match)
        return matches

    def GetStationMatchsId(self, stationId):
        """The match on station `stationId`, as [set node ({"id"})]; [] when
        none is on it, or the stations could not be read."""
        payload = self._Read(STATIONS, self.LIVE_SECS)
        for station in payload if isinstance(payload, list) else []:
            if isinstance(station, dict) and station.get("id") == stationId:
                current = station.get("current_match")
                if isinstance(current, dict) and current.get("id"):
                    return [{"id": current["id"]}]
                return []
        return []

    def GetMatch(self, setId, progress_callback=None, cancel_event=None):
        """The set of match `setId`, in StartGGDataProvider.GetMatch's
        shape: as the stream queue has it (the follow's tick reads it
        anyway), else the stations when read within LIVE_SECS, else the
        matches. {} when none of them could be read, or none has it."""
        wanted = str(setId).lower()

        def find(matches):
            for match in matches:
                if str(match.get("id")).lower() == wanted:
                    return match
            return None

        found = find(self._StreamMatches())
        if found is None:
            stations = self._Cached(STATIONS, self.LIVE_SECS)
            found = find([s.get("current_match") for s in (
                stations if isinstance(stations, list) else [])
                if isinstance(s, dict)
                and isinstance(s.get("current_match"), dict)])
        if found is None:
            matches = self._Matches()
            if matches is None:
                return {}
            found = find(matches)
        if found is None:
            logger.info(f"Hivee: match {setId} is not in the event")
            return {}
        return self.SetData(found)

    def SetData(self, match):
        """A Hivee match as a set (StartGGDataProvider.GetMatch's keys that
        the board reads), each player with what changed since the last read
        (see the module docstring); the characters only when its program is
        SSBU's (SsbuOnly). A grand final's sides (who came from the losers
        side, _LosersSide) are read from the matches as any read left them
        -- asked for once when none did: where its two players came from no
        longer changes once they are in it."""
        entrants = self._Entrants()
        event = self._Event()
        programs = _ProgramsById(event)
        match = SsbuOnly(match, _SsbuProgramIds(event))
        losers = (False, False)
        if match.get("bracket") == "grand_final":
            payload = self._Cached(MATCHES, None)
            if payload is None:
                payload = self._Read(MATCHES, None)
            losers = _LosersSide(match, MatchList(payload))
        slots = _Slots(match)
        with self._memory.lock:
            record = self._memory.Record(match.get("id"))
            handed = [self._Handed(record, slot, entrants,
                                   match.get("program_id"))
                      for slot in slots]
        return self._Set(match, slots, handed, entrants, programs, losers,
                         self._StationNames(), self._Codename())

    @staticmethod
    def _Given(slot, entrants, programId):
        """What a seat's player is handed out as: their seed in the program,
        X handle, avatar and id (PlayerId)."""
        pid = _Pid(slot)
        entrant = entrants.get(pid)
        return {
            "seed": entrant.Seed(programId) if entrant is not None else None,
            "twitter": entrant.twitter if entrant is not None else "",
            "avatar": _Str(slot.get("avatar_url")) or (
                entrant.avatar if entrant is not None else ""),
            "id": PlayerId(pid),
        }

    @classmethod
    def _Handed(cls, record, slot, entrants, programId):
        """(what a seat's player is handed out as -- the values known since
        when Hivee no longer gives one --, whether their characters changed
        since the last read, the fields filled in since). The memory's lock
        is held."""
        given = cls._Given(slot, entrants, programId)
        picks = _PickKey(slot.get("characters"))
        who = _Pid(slot) or _SlotName(slot, entrants)
        if not who:
            # No one to remember it of.
            return given, bool(picks), {}
        known = record.get(who)
        changed = bool(picks) if known is None else picks != known["picks"]
        if known is None:
            known = record[who] = {}
        known["picks"] = picks
        filled = {}
        for key, value in given.items():
            if value in (None, ""):
                continue
            if known.get(key) != value:
                filled[key] = value
                known[key] = value
        handed = {key: known.get(key, value) for key, value in given.items()}
        return handed, changed, filled

    @staticmethod
    def _Set(match, slots, handed, entrants, programs, losers, stations,
             codename):
        """The set of `match`, its two seats handed out as `handed`
        (_Handed's (given, characters changed, filled in) each)."""
        label = match.get("round_label") or ""
        program = programs.get(match.get("program_id"))
        pools = _HasPools(program)

        def entrant(slot, read):
            given, changed, filled = read
            player = {
                "gamerTag": _SlotName(slot, entrants),
                "prefix": "",
                "twitter": given["twitter"],
                "avatar": given["avatar"],
                "seed": given["seed"],
                # What an update writes (SetFollowService._PlayerUpdate).
                "selection_changed": changed,
            }
            if given.get("id"):
                # The board slot's id: the event's last sets of this
                # player (GetLastSets).
                player["id"] = given["id"]
            mains = Mains(slot.get("characters"), codename)
            if mains:
                player["mains"] = mains
            if filled:
                player["filled_in"] = filled
            return player

        return {
            "id": match.get("id"),
            "team1score": _Int(slots[0].get("score")),
            "team2score": _Int(slots[1].get("score")),
            "round_name": RoundName(label),
            "round_name_en": RoundNameEn(label),
            "tournament_phase": _Str((program or {}).get("title")),
            "tournament_pool": PoolName(match.get("pool"))
            if pools and _Int(match.get("pool")) is not None else "",
            "bracket_type": BracketType(program),
            "p1_name": _SlotName(slots[0], entrants),
            "p2_name": _SlotName(slots[1], entrants),
            "p1_seed": handed[0][0]["seed"],
            "p2_seed": handed[1][0]["seed"],
            "stream": "",
            "station": stations.get(match.get("station_id"), ""),
            "isOnline": False,
            "isPools": pools,
            "round": match.get("round"),
            "team1losers": bool(losers[0]),
            "team2losers": bool(losers[1]),
            "bestOf": None,
            "entrants": [[entrant(slots[0], handed[0])],
                         [entrant(slots[1], handed[1])]],
            # An update writes characters only when a player's changed.
            "has_selection_data": handed[0][1] or handed[1][1],
        }

    def GetStreamQueue(self, streamName=None, progress_callback=None,
                       cancel_event=None):
        """The match on stream and the ones queued, as the stream queue
        (StartGGDataProvider.GetStreamQueue's shape) of STREAM_NAME; {}
        when it could not be read."""
        payload = self._Read(STREAM_QUEUE, self.LIVE_SECS)
        if not isinstance(payload, dict):
            return {}
        entrants = self._Entrants()
        programs = _ProgramsById(self._Event())
        stations = self._StationNames()
        cached = MatchList(self._Cached(MATCHES, None))
        queue = {}
        for index, match in enumerate(self._QueueMatches(payload)):
            queue[str(index + 1)] = self._FutureSet(
                match, entrants, programs, stations, cached)
        return {STREAM_NAME: queue}

    @staticmethod
    def _FutureSet(match, entrants, programs, stations, matches):
        """A queued match as StartGGDataProvider.ProcessFutureSet's set."""
        program = programs.get(match.get("program_id"))
        losers = _LosersSide(match, matches)
        teams = {}
        for index, slot in enumerate(_Slots(match)):
            entrant = entrants.get(_Pid(slot))
            name = _SlotName(slot, entrants)
            teams[str(index + 1)] = {
                "teamName": "",
                "losers": bool(losers[index]),
                "seed": entrant.Seed(match.get("program_id"))
                if entrant is not None else None,
                "player": {"1": {
                    "country": {},
                    "state": {},
                    "name": name,
                    "team": "",
                    "mergedName": name,
                    "real_name": "",
                    "online_avatar": _Str(slot.get("avatar_url")) or (
                        entrant.avatar if entrant is not None else ""),
                    "twitter": entrant.twitter if entrant is not None
                    else "",
                }},
            }
        return {
            "id": match.get("id"),
            "match": RoundName(match.get("round_label") or ""),
            "phase": _Str((program or {}).get("title")),
            "pool": PoolName(match.get("pool"))
            if _HasPools(program) and _Int(match.get("pool")) is not None
            else "",
            "best_of": 0,
            "best_of_text": "",
            "state": None,
            "team": teams,
            "station": stations.get(match.get("station_id"), ""),
            "event": "",
            "isCurrentEvent": True,
        }

    # ── the Top 8 ────────────────────────────────────────────────────────

    def GetTop8(self, strict=False):
        """The Top 8 of the double elimination program (Top8Program) as
        Top8Model.FromBracket answers it -- (players, matches) -- or None
        when there is none to import (no such program, or its bracket is
        not a Top 8's shape). The event or the matches not read: None, or
        LookupError when `strict` (Top8Service tells a failure from no Top
        8)."""
        event = self._Event(strict=strict)
        matches = self._Matches(strict=strict)
        if event is None or matches is None:
            return None
        program = Top8Program(event, matches, self.target.program)
        if program is None:
            logger.info("Hivee: no double elimination program to read the "
                        "Top 8 from")
            return None
        groups = [g for phase in Phases(event, matches)
                  if phase["id"] == program["id"] for g in phase["groups"]]
        if not groups:
            return None
        group = AnalysisGroup(event, matches, self._Entrants(),
                              groups[0]["id"], self._Codename())
        return top8.FromBracket(Bracket(group), group["entrants"])

    # ── the phases, the sets, the match list, the last sets ──────────────

    def GetTournamentPhases(self, progress_callback=None, cancel_event=None,
                            strict=False):
        """The programs as phases, their pools as groups (Phases). A read
        that failed: [] (LookupError when `strict`)."""
        event = self._Event(strict=strict)
        matches = self._Matches(strict=strict)
        if event is None or matches is None:
            return []
        return Phases(event, matches)

    def GetMatches(self, getFinished=False, phaseGroupIds=None,
                   progress_callback=None, cancel_event=None, strict=False,
                   failed_pages=None):
        """The matches of the groups `phaseGroupIds` (None: every one; a
        group the event does not have: none) as sets, the ones decided only
        when `getFinished`, the ones with neither seat filled never
        (start.gg's hideEmpty). A set is SetData's shape, read as it is --
        nothing remembered of it (the set selection lists them; choosing
        one is GetMatch). One read, no pages. A read that failed: []
        (LookupError when `strict`)."""
        event = self._Event(strict=strict)
        matches = self._Matches(strict=strict)
        if event is None or matches is None:
            return []
        entrants = self._Entrants()
        programs = _ProgramsById(event)
        stations = self._StationNames()
        codename = self._Codename()
        sets = []
        for match in _GroupMatches(event, matches, phaseGroupIds):
            if match.get("state") == "completed" and not getFinished:
                continue
            slots = _Slots(match)
            if _Pid(slots[0]) is None and _Pid(slots[1]) is None:
                continue
            handed = [(self._Given(slot, entrants, match.get("program_id")),
                       False, {}) for slot in slots]
            sets.append(self._Set(match, slots, handed, entrants, programs,
                                  _LosersSide(match, matches), stations,
                                  codename))
        if progress_callback is not None:
            progress_callback(1, 1)
        return sets

    def GetAnalysisPhaseGroup(self, id, progress_callback=None,
                              cancel_event=None, strict=False):
        """One group's matches as the match list reads a start.gg phase
        group (AnalysisGroup). A read that failed: that shape, empty
        (LookupError when `strict`)."""
        event = self._Event(strict=strict)
        matches = self._Matches(strict=strict)
        if event is None or matches is None:
            return {"entrants": [], "sets": {}, "progressionsOut": []}
        return AnalysisGroup(event, matches, self._Entrants(), id,
                             self._Codename())

    def GetLastSets(self, playerID=None, playerNumber=None, callback=None,
                    progress_callback=None, cancel_event=None):
        """The event's last sets of the player whose slot holds `playerID`
        (a PlayerId: a Hivee player loaded with a set), from the decided
        matches (LastSets). None -- with no request for an id that is no
        Hivee player's -- when the matches could not be read, so the
        board's are emptied as for a start.gg player with none."""
        rows = []
        participant = ParticipantOf(playerID)
        if participant is not None:
            matches = self._Matches()
            if matches is not None:
                rows = LastSets(self._Event(), matches, self._Entrants(),
                                participant)
        if callback is not None:
            callback.emit({"playerNumber": playerNumber, "last_sets": rows})

    # ── the standings ────────────────────────────────────────────────────

    def GetStandings(self, playerNumber, progress_callback=None,
                     cancel_event=None):
        """The first `playerNumber` placements of the result's program
        (MainProgram), in StartGGDataProvider.GetStandings' shape: [{
        "placement", "players": [{"gamerTag", "prefix", "twitter", "avatar",
        "mains"}]}] (a team with its "name" and members). A read that
        failed raises LookupError -- how the result's import tells it from
        an event with no standings yet, which is []."""
        event = self._Event(strict=True)
        program = MainProgram(event, named=self.target.program)
        if program is None:
            return []
        payload = self._Need((STANDINGS, program["id"]), self.STANDINGS_SECS,
                             True)
        rows = payload.get("rows") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return []
        entrants = self._Entrants()
        matches = self._Matches() or []
        codename = self._Codename()

        def player(pid, fallback=""):
            entrant = entrants.get(pid)
            return {
                "gamerTag": (entrant.name if entrant is not None else "")
                or fallback,
                "prefix": "",
                "twitter": entrant.twitter if entrant is not None else "",
                "avatar": entrant.avatar if entrant is not None else "",
                "mains": _LatestMains(matches, pid, codename, entrant),
            }

        standings = []
        for row in rows:
            if not isinstance(row, dict) or _Int(row.get("placement")) is None:
                continue
            pid = row.get("participant_id")
            entrant = entrants.get(pid)
            name = _Str(row.get("display_name"))
            if entrant is not None and entrant.isTeam:
                standing = {"placement": row["placement"],
                            "name": entrant.name or name,
                            "players": [player(member)
                                        for member in entrant.memberIds]}
            else:
                standing = {"placement": row["placement"],
                            "players": [player(pid, name)]}
            standings.append(standing)
            if len(standings) >= playerNumber:
                break
        return standings

    # ── what Hivee does not carry ────────────────────────────────────────

    def GetTournamentPhaseGroup(self, id, progress_callback=None,
                                cancel_event=None, strict=False):
        """Nothing to read (start.gg's phase group shape is answered by
        GetAnalysisPhaseGroup): {}, strict or not."""
        return {}
