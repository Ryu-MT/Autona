"""src/core/StateDiff.py against what it replaced.

The delta rows are an external contract (OBS layouts, the Web UI and tools
other people wrote read them), and deepdiff made them until 2026-12. Here it
is the reference: for every case the rows -- their order, path, action, value
and types -- and the places the export writes must be deepdiff's. deepdiff is
a development dependency only; src/ does not import it.

The differences on purpose have tests of their own: a cycle that only adds
top-level keys is a row per key, not one row holding the whole state, and no
key is left out for its name.

web/src/stateDelta.cases.json (tests/test_state_delta_cases.py) pins rows
written out by hand, for the client's side as well.
"""
import copy
import os
import random

import orjson
import pytest
from deepdiff import DeepDiff, Delta

from src.core import StateDiff
from src.core.DictHelper import deep_set, deep_unset
from src.core.StateManager import StateManager as SM

ROW_FIELDS = ["path", "action", "value", "old_value", "type", "old_type",
              "new_path", "t1_from_index", "t1_to_index", "t2_from_index",
              "t2_to_index"]
EXPORTED = (StateDiff.CHANGED, StateDiff.TYPE_CHANGED, StateDiff.REMOVED,
            StateDiff.ADDED)


# ── the two sides ───────────────────────────────────────────────────────

def _paths(dotted):
    return [tuple(key.split(".")) for key in dotted]


def _rows(old, new, dotted):
    return StateDiff.Rows(StateDiff.Compare(old, new, _paths(dotted)))


def _reference(old, new, dotted):
    """(rows, {action: [path]}) as StateManager.SaveState had them made."""
    diff = DeepDiff(old, new, exclude_types=[type(None)],
                    include_paths=[SM._bracketPath(key) for key in dotted],
                    verbose_level=2, zip_ordered_iterables=True)
    rows = Delta(diff, always_include_values=True).to_flat_dicts()
    tree = DeepDiff(old, new, exclude_types=[type(None)],
                    include_paths=[SM._bracketPath(key) for key in dotted],
                    view="tree", zip_ordered_iterables=True)
    places = {action: [tuple(level.path(output_format="list"))
                       for level in tree.get(action, ())]
              for action in EXPORTED}
    return rows, places


def _assertSameAsReference(old, new, dotted):
    changes = StateDiff.Compare(old, new, _paths(dotted))
    rows = StateDiff.Rows(changes)
    expectedRows, expectedPlaces = _reference(old, new, dotted)
    # repr: 1 == 1.0 == True, and the order of a dict's keys goes out too.
    assert [repr(row) for row in rows] == [repr(row) for row in expectedRows]
    assert StateDiff.Count(changes) == len(rows)
    places = StateDiff.Paths(changes)
    assert {action: places.get(action, []) for action in EXPORTED} \
        == expectedPlaces


def _apply(state, rows):
    """web/src/stateDelta.js, row by row."""
    for row in rows:
        *parents, last = row["path"]
        node = state
        for i, key in enumerate(parents):
            if isinstance(node, dict) and key not in node:
                node[key] = [] if (row["action"] == "iterable_item_added"
                                   and isinstance(last, int)
                                   and i == len(parents) - 1) else {}
            node = node[key]
        if row["action"] == "dictionary_item_removed":
            del node[last]
        elif row["action"] == "iterable_item_removed":
            del node[last:]
        elif isinstance(node, list) and last == len(node):
            node.append(row["value"])
        else:
            node[last] = row["value"]
    return state


def _json(value):
    return orjson.dumps(
        value, option=orjson.OPT_SORT_KEYS | orjson.OPT_NON_STR_KEYS)


# ── cases ───────────────────────────────────────────────────────────────

def _board(**player):
    slot = {"name": "A", "score": 1, "flag": True, "note": "n",
            "list": [1, 2], "chars": {"1": {"n": "x", "s": 0}}}
    slot.update(player)
    return {"b": {"p": slot, "q": {"name": "B", "score": 2}},
            "other": {"v": 1}}


_SLOT = ("b.p", "b.q", "other")

_CASES = {
    "int -> float": (_board(), _board(score=1.0), _SLOT),
    "bool -> int": (_board(), _board(flag=1), _SLOT),
    "nested int -> float": (
        _board(), _board(chars={"1": {"n": "x", "s": 0.0}}), ("b",)),
    "value -> None": (_board(), _board(note=None), _SLOT),
    "None -> value": (_board(note=None), _board(), _SLOT),
    "None added": (_board(), _board(extra=None), _SLOT),
    "key added": (_board(), _board(extra="e"), _SLOT),
    "key removed": (_board(extra="e"), _board(), _SLOT),
    "key order only": (
        _board(),
        {"b": {"p": dict(reversed(list(_board()["b"]["p"].items()))),
               "q": {"name": "B", "score": 2}}, "other": {"v": 1}},
        _SLOT),
    "list grows": (_board(), _board(list=[1, 2, 3]), _SLOT),
    "list shrinks": (_board(), _board(list=[1]), _SLOT),
    "list replaced": (_board(), _board(list=[3, 4]), _SLOT),
    "list -> tuple": (_board(), _board(list=(1, 2)), _SLOT),
    "tuple -> tuple": (_board(list=(1, 2)), _board(list=(1, 3, 4)), _SLOT),
    "a dict in a list is replaced": (
        _board(list=[{"a": 1, "b": 2}]), _board(list=[{"c": 1, "d": 2}]),
        _SLOT),
    "dict -> list": (_board(), _board(chars=[{"n": "x", "s": 0}]), _SLOT),
    "int keys": (_board(ik={1: "a", "2": "b"}),
                 _board(ik={1: "c", "2": "b"}), ("b",)),
    "int key vs str key": (_board(ik={1: "a"}), _board(ik={"1": "a"}),
                           ("b",)),
    "a key with a quote below a queued path": (
        _board(**{"it's": 1}), _board(**{"it's": 2}), ("b",)),
    "a path on neither side": (_board(), _board(name="Z"),
                               ("b.p", "b.zzz.y", "nowhere")),
    "a path through a value": (_board(), _board(name="Z"),
                               ("b.p.name.deeper", "other.v.x")),
    "a path below another one": (
        _board(), _board(name="Z", score=5), ("b.p", "b.p.name", "b")),
    "the longer path first": (
        _board(), _board(name="Z", score=5), ("b.p.name", "b.p")),
    "a whole board, one leaf changed": (
        _board(), _board(name="Z"), ("b", "other")),
    "a change nothing was queued for": (
        _board(), _board(name="Z"), ("b.q",)),
    "everything equal": (_board(), _board(), _SLOT),
    "not a number": (_board(score=float("nan")), _board(score=float("nan")),
                     _SLOT),
    # A dict is one values_changed row when it keeps less than a third of its
    # keys. Above a queued path, of the keys the paths lead through: unchanged
    # siblings that were queued keep the rows apart, ones that were not do not.
    "a dict keeps one key of three": (
        {"A": {"x": {"a": 1, "b": 1}}}, {"A": {"x": {"a": 2, "c": 1}}},
        ("A.x",)),
    "a dict keeps one key of four": (
        {"A": {"x": {"a": 1, "b": 1}}},
        {"A": {"x": {"a": 2, "c": 1, "d": 1}}}, ("A.x",)),
    # 4 of 13 and 1 of 3: either side of 0.33, as close as small dicts get.
    "a dict keeps four keys of thirteen": (
        {"A": {"x": {str(i): 0 for i in range(4)}}},
        {"A": {"x": {str(i): 0 for i in range(13)}}}, ("A.x",)),
    "a dict is filled": (
        {"A": {"x": {}}}, {"A": {"x": {"a": 1, "b": 2}}}, ("A.x",)),
    "a dict is filled with one key": (
        {"A": {"x": {}}}, {"A": {"x": {"a": 1}}}, ("A.x",)),
    "a dict is emptied": (
        {"A": {"x": {"a": 1, "b": 2}}}, {"A": {"x": {}}}, ("A.x",)),
    "added keys beside an unchanged queued one": (
        {"A": {"x": {"p": 1, "q": 2}}},
        {"A": {"x": {"p": 1, "q": 2}, "y": 1, "z": 2}},
        ("A.x", "A.y", "A.z")),
    "added keys beside an unchanged one not queued": (
        {"A": {"x": {"p": 1, "q": 2}}},
        {"A": {"x": {"p": 1, "q": 2}, "y": 1, "z": 2}},
        ("A.y", "A.z")),
    "added key beside two unchanged ones": (
        {"A": {"x": 1, "w": 2, "v": {"k": 1}}},
        {"A": {"x": 1, "w": 2, "v": {"k": 2}, "y": 1}},
        ("A.x", "A.w", "A.v", "A.y")),
    "type change beside an unchanged sibling": (
        {"A": {"x": 1, "t": {"a": 1}}}, {"A": {"x": 1, "t": [1]}},
        ("A.x", "A.t")),
    "removed key at the root beside an unchanged one": (
        {"gone": 1, "kept": {"a": 1}}, {"kept": {"a": 1}}, ("gone", "kept")),
    "one key added at the root": (
        {"kept": 1}, {"kept": 1, "a": {"x": 1, "y": 2}}, ("a",)),
    # The one-element values of an added key.
    "added: a list of one, then others": (
        _board(), _board(one=[5], text="t", many=[1, 2], dic={"k": {}}),
        _SLOT),
    "added: a dict of one holding a list of one": (
        _board(), _board(one={"k": [5]}), _SLOT),
    "added: a tuple of one": (_board(), _board(one=(5,)), _SLOT),
    "added: empty ones": (_board(), _board(one={}, two=[]), _SLOT),
}


@pytest.mark.parametrize("name", sorted(_CASES))
def test_the_rows_are_the_ones_deepdiff_made(name):
    _assertSameAsReference(*_CASES[name])


def test_a_row_has_the_fields_it_always_had():
    rows = _rows(_board(), _board(name="Z", extra=1, score="1"), _SLOT)
    assert [list(row) for row in rows] == [ROW_FIELDS] * 3
    assert [row["action"] for row in rows] == [
        "type_changes", "dictionary_item_added", "values_changed"]


# ── anything else a state can hold ──────────────────────────────────────

_KEYS = ["a", "b", "c", "1", "2", "10", "name", "日本"]
_LEAVES = [0, 1, 2, 1.0, 0.0, True, False, None, "", "0", "x", "y", "名前"]


def _value(rng, depth):
    kind = rng.random()
    if depth <= 0 or kind < 0.45:
        return rng.choice(_LEAVES)
    if kind < 0.6:
        return [_value(rng, depth - 1) for _ in range(rng.randrange(4))]
    return {key: _value(rng, depth - 1)
            for key in rng.sample(_KEYS, rng.randrange(6))}


def _dictPath(rng, state):
    """A dotted path whose parents are dicts (or not there yet), as every key
    StateManager.Set takes."""
    node, keys = state, []
    for _ in range(rng.randrange(1, 5)):
        key = rng.choice(list(node) if isinstance(node, dict) and node
                         and rng.random() < 0.8 else _KEYS)
        keys.append(key)
        node = node.get(key, {}) if isinstance(node, dict) else None
        if not isinstance(node, dict):
            break
    return ".".join(keys)


def _cycle(rng):
    """A state, the same after a save cycle's writes, and what they queued."""
    old = {key: _value(rng, 4) for key in rng.sample(_KEYS, 5)}
    new, queued = copy.deepcopy(old), []
    for _ in range(rng.choice([1, 1, 2, 3, 6, 12])):
        path = _dictPath(rng, new)
        queued.append(path)
        kind = rng.random()
        if kind < 0.2:
            deep_unset(new, path)
        elif kind < 0.35:
            deep_set(new, path, copy.deepcopy(_at(new, path)))
        else:
            deep_set(new, path, _value(rng, 3))
    return old, new, queued


def _at(state, dotted):
    for key in dotted.split("."):
        state = state.get(key) if isinstance(state, dict) else None
    return state


@pytest.mark.parametrize("seed", range(20))
def test_random_cycles_publish_the_rows_deepdiff_made(seed):
    rng = random.Random(seed)
    wholeState = 0
    for _ in range(150):
        old, new, queued = _cycle(rng)
        before = copy.deepcopy((old, new))
        rows = _rows(old, new, queued)
        assert repr((old, new)) == repr(before), "compared, not written to"

        expected, _places = _reference(old, new, queued)
        if [row["path"] for row in expected] == [[]]:
            wholeState += 1
            assert all(row["path"] for row in rows)
        else:
            _assertSameAsReference(old, new, queued)
        assert _json(_apply(copy.deepcopy(old), rows)) == _json(new), queued
    assert wholeState <= 10, "too few cycles were held to the reference"


# ── the root is never replaced ──────────────────────────────────────────

def test_top_level_keys_added_together_are_a_row_each():
    """The first set load of a tournament: streamQueue and currentStream come
    in one cycle. It went out as one row with an empty path and the whole
    state in it; a client wrote that to data["undefined"]."""
    old = {"score": {"1": {"match": "A"}}}
    new = {**old, "streamQueue": {"s": {"1": {"id": 1}, "2": {"id": 2}}},
           "currentStream": ""}
    queued = ("streamQueue", "currentStream")

    reference, _places = _reference(old, new, queued)
    assert [(row["path"], row["action"]) for row in reference] == [
        ([], "values_changed")], "deepdiff changed: is the exception needed?"

    rows = _rows(old, new, queued)
    assert [(row["path"], row["action"]) for row in rows] == [
        (["streamQueue", "s"], "dictionary_item_added"),
        (["currentStream"], "dictionary_item_added")]
    assert _apply(copy.deepcopy(old), rows) == new


def test_top_level_keys_that_replace_others_are_rows_of_their_own():
    old = {"a": 1, "b": 2, "kept": 0}
    new = {"c": 1, "d": 2, "kept": 0}
    rows = _rows(old, new, ("a", "b", "c", "d"))
    assert [(row["path"], row["action"]) for row in rows] == [
        (["c"], "dictionary_item_added"), (["d"], "dictionary_item_added"),
        (["a"], "dictionary_item_removed"), (["b"], "dictionary_item_removed")]
    assert _apply(copy.deepcopy(old), rows) == new


# ── no key is left out for its name ─────────────────────────────────────

@pytest.mark.parametrize("key, queued", [
    ("__n", "a"), ("__n", "a.__n"), ("it's", "a.it's")])
def test_a_change_is_a_row_whatever_the_key_is_called(key, queued):
    old, new = {"a": {key: 1, "b": 1}}, {"a": {key: 2, "b": 1}}
    reference, _places = _reference(old, new, (queued,))
    assert reference == [], "deepdiff changed: is the exception needed?"

    row, = _rows(old, new, (queued,))
    assert (row["path"], row["action"], row["value"]) == (
        ["a", key], "values_changed", 2)


# ── what a cycle hands on is its own ────────────────────────────────────

def test_the_rows_hold_copies():
    old = {"a": {"x": 1}}
    new = {"a": {"x": {"deep": [1, {"k": (1, [2])}], "more": 1}}}
    row, = _rows(old, new, ("a",))
    assert row["value"] == new["a"]["x"]
    new["a"]["x"]["deep"][1]["k"][1].append(3)
    new["a"]["x"]["deep"].append(2)
    assert row["value"] == {"deep": [1, {"k": (1, [2])}], "more": 1}


def test_the_same_object_is_no_change():
    """As for deepdiff; it matters for NaN, which is not equal to itself."""
    nan = float("nan")
    assert not StateDiff.Compare({"a": {"x": nan}}, {"a": {"x": nan}},
                                 [("a",)])


def test_nothing_queued_or_changed_is_no_change():
    assert not StateDiff.Compare(_board(), _board(name="Z"), [])
    assert not StateDiff.Compare(_board(), _board(), _paths(_SLOT))
    assert StateDiff.Rows({}) == []
    assert StateDiff.Count({}) == 0


# ── through StateManager ────────────────────────────────────────────────

NEW_KEYS = ("state_diff_one", "state_diff_two")


@pytest.fixture
def workDir(tmp_path):
    cwd = os.getcwd()
    (tmp_path / "out").mkdir()
    (tmp_path / "user_data").mkdir()
    os.chdir(tmp_path)
    # Initialize() is a no-op after its first call anywhere in the process.
    SM.Initialize()
    assert SM.JoinExports(30)
    yield tmp_path
    with SM.SaveBlock():
        for key in NEW_KEYS:
            SM.Unset(key)
    assert SM.JoinExports(30)
    os.chdir(cwd)


def test_two_new_top_level_keys_reach_the_clients_and_the_files(workDir):
    payloads = []
    subscription = SM.observers.state_updated.subscribe(payloads.append)
    try:
        with SM.SaveBlock():
            SM.Set("state_diff_one", {"a": "1", "b": {"c": "2"}})
            SM.Set("state_diff_two", "3")
    finally:
        SM.observers.state_updated.unsubscribe(subscription)
    assert SM.JoinExports(30)

    (payload,) = payloads
    assert [row["path"] for row in payload["delta"]] == [
        ["state_diff_one"], ["state_diff_two"]]
    out = workDir / "out"
    assert (out / "state_diff_one" / "a.txt").read_text("utf-8") == "1"
    assert (out / "state_diff_one" / "b" / "c.txt").read_text("utf-8") == "2"
    assert (out / "state_diff_two.txt").read_text("utf-8") == "3"


def test_a_new_top_level_key_without_a_value_gets_no_file(workDir):
    """streamQueue and currentStream with no channel set: the cycle had no
    file at all while it was one row for the whole state, and "None" is
    nothing to show in a text source."""
    with SM.SaveBlock():
        SM.Set("state_diff_one", {"s": "1"})
        SM.Set("state_diff_two", None)
    assert SM.JoinExports(30)
    out = workDir / "out"
    assert (out / "state_diff_one" / "s.txt").exists()
    assert not (out / "state_diff_two.txt").exists()
    exported = orjson.loads((out / "program_state.json").read_bytes())
    assert exported["state_diff_two"] is None

    SM.Set("state_diff_two", "chan")
    assert SM.JoinExports(30)
    assert (out / "state_diff_two.txt").read_text("utf-8") == "chan"


def test_rows_that_cannot_be_made_leave_the_cycle_for_the_next_one(
        workDir, monkeypatch):
    def boom(_changes):
        raise RuntimeError("the rows failed")

    revision, saved = SM.revision, SM.lastSavedState
    with monkeypatch.context() as patched:
        patched.setattr(StateDiff, "Rows", boom)
        with pytest.raises(RuntimeError):
            SM.Set("state_diff_one", "1")
    assert (SM.revision, SM.lastSavedState) == (revision, saved)
    assert SM.lastSavedState is saved

    SM.SaveState()
    assert SM.revision == revision + 1
    assert SM.lastSavedState["state_diff_one"] == "1"


def test_the_files_go_by_the_keys_as_they_are(workDir):
    """A key keeps its name whether the export writes it with what is above
    it or on its own. A change of "it's" alone used to be dropped by the diff
    when queued by itself, and went to another file name otherwise."""
    SM.Set("state_diff_one", {"it's": "1", "a/b": "1", "list": [{"n": 1}]})
    assert SM.JoinExports(30)
    out = workDir / "out" / "state_diff_one"
    assert (out / "it's.txt").read_text("utf-8") == "1"

    SM.Set("state_diff_one.it's", "2")
    SM.Set("state_diff_one.a/b", "2")
    assert SM.JoinExports(30)
    assert (out / "it's.txt").read_text("utf-8") == "2"
    assert (out / "a_b.txt").read_text("utf-8") == "2"

    SM.Set("state_diff_one.it's", None)
    SM.Unset("state_diff_one.a/b")
    assert SM.JoinExports(30)
    assert not (out / "it's.txt").exists()
    assert not (out / "a_b.txt").exists()
