"""What a save cycle changed in the published state, and the rows it goes out as.

`Compare` finds the changes, `Rows` writes them as the delta rows a client
applies one by one (Design.md R-Sync-6a), `Paths` keeps only where they are,
for the export writer. Pure functions: StateManager.SaveState calls them with
its lock held.

The rows are an external contract, and they are the ones deepdiff 8.1.1 made
(`DeepDiff(include_paths=..., zip_ordered_iterables=True)` -> `Delta(
always_include_values=True)`), which compared the state until 2026-12. A
general object diff took most of a save cycle -- 110 ms of 124 for a player
load -- with StateManager.lock and the GIL held. So what looks arbitrary here
(the order of the actions, _REPLACED_BELOW, the one-element values in `Rows`)
is kept on purpose: tests/test_state_diff.py compares with deepdiff row by
row, web/src/stateDelta.cases.json pins the rows for both sides.

The differences are deliberate: the root is never reported as replaced (see
_REPLACED_BELOW), and no key is left out for its name -- deepdiff had no row
for a key starting with "__", nor for a queued path with a ' in it. (The
state has no such key as of 2026-12.)
"""
import copy

TYPE_CHANGED = "type_changes"
ADDED = "dictionary_item_added"
REMOVED = "dictionary_item_removed"
CHANGED = "values_changed"
ITEM_ADDED = "iterable_item_added"
ITEM_REMOVED = "iterable_item_removed"

# The order the rows go out in, whatever order the changes were found in.
_ACTIONS = (TYPE_CHANGED, ADDED, REMOVED, CHANGED, ITEM_ADDED, ITEM_REMOVED)

# A dict that keeps less than this share of its keys is one `values_changed`
# row for the whole of it, not a row per key. Above a queued path only the
# keys the paths lead through count. Not for the root: a cycle that only
# added two top-level keys (streamQueue and currentStream, the first set load
# of a tournament) went out as one row with an empty path and the whole state
# in it, which no client can apply and the export refused to write.
_REPLACED_BELOW = 0.33

# What a row says in a field that has no value for its action.
_NO_VALUE = "unknown___"


def Compare(old, new, paths):
    """The changes from `old` to `new` at or below `paths`:
    `{action: [(path, old value, new value)]}`, without the actions nothing
    was found for -- so {} (falsy) when nothing differs. A path is a tuple of
    keys; a path below another one adds nothing.

    Lists are compared place by place, so their rows are about the tail and
    can be applied one by one. The order of a dict's keys is not a change;
    1, 1.0 and True are different types, hence changes. The values are the
    ones in `old` and `new`, not copies.
    """
    changes = {action: [] for action in _ACTIONS}
    _CompareDicts((), old, new, _Tree(paths), changes)
    return {action: found for action, found in changes.items() if found}


def Count(changes):
    """How many rows `Rows` makes of them."""
    return sum(len(found) for found in changes.values())


def Rows(changes):
    """The delta rows, with copies of the values: they are read (serialised,
    handed to the Qt bridge) after the lock is gone."""
    rows = []
    for action in _ACTIONS:
        # A name of its own: see the one-element list below.
        rowAction = action
        for path, old, new in changes.get(action, ()):
            value = old if action in (REMOVED, ITEM_REMOVED) else new
            if action == ADDED:
                # A value with a single element is told by that element. A
                # list also turns every later row of the added keys into an
                # `iterable_item_added`; clients go by the last key's type.
                if isinstance(value, dict) and len(value) == 1:
                    (key, value), = value.items()
                    path += (key,)
                elif isinstance(value, (list, tuple)) and len(value) == 1:
                    value, = value
                    path += (0,)
                    rowAction = ITEM_ADDED
            rows.append({
                "path": list(path),
                "action": rowAction,
                "value": _Copy(value),
                "old_value": _NO_VALUE,
                "type": type(value),
                "old_type": type(old) if action == TYPE_CHANGED
                else _NO_VALUE,
                "new_path": None,
                "t1_from_index": None,
                "t1_to_index": None,
                "t2_from_index": None,
                "t2_to_index": None,
            })
    return rows


def Paths(changes):
    """`{action: [path]}`: where the changes are, without a reference into
    either state."""
    return {action: [path for path, _old, _new in found]
            for action, found in changes.items()}


def ValueAt(state, path):
    """The value at a path of `Compare`'s; KeyError / IndexError / TypeError
    if there is none."""
    for key in path:
        state = state[key]
    return state


def _Tree(paths):
    """The paths as nested dicts; None stands for "everything from here"."""
    tree = {}
    for path in paths:
        node = tree
        *parents, last = path
        for key in parents:
            node = node.setdefault(key, {})
            if node is None:
                break  # below a path that is in already
        else:
            node[last] = None
    return tree


def _CompareDicts(path, old, new, tree, changes):
    if tree is None:
        oldKeys, newKeys = old, new
    else:
        oldKeys = [key for key in old if key in tree]
        newKeys = [key for key in new if key in tree]
    added = [key for key in newKeys if key not in old]
    removed = [key for key in oldKeys if key not in new]
    kept = len(newKeys) - len(added)
    total = kept + len(added) + len(removed)
    if path and total > 1 and kept / total < _REPLACED_BELOW:
        changes[CHANGED].append((path, old, new))
        return
    for key in added:
        changes[ADDED].append((path + (key,), None, new[key]))
    for key in removed:
        changes[REMOVED].append((path + (key,), old[key], None))
    for key in newKeys:
        if key in old:
            _CompareValues(path, key, old[key], new[key],
                           None if tree is None else tree[key], changes)


def _CompareValues(path, key, old, new, tree, changes):
    if old is new:
        return
    if type(old) is not type(new):
        changes[TYPE_CHANGED].append((path + (key,), old, new))
    elif isinstance(new, dict):
        _CompareDicts(path + (key,), old, new, tree, changes)
    elif isinstance(new, (list, tuple)):
        path += (key,)
        for index, (oldItem, newItem) in enumerate(zip(old, new)):
            _CompareValues(path, index, oldItem, newItem, None, changes)
        for index in range(len(old), len(new)):
            changes[ITEM_ADDED].append((path + (index,), None, new[index]))
        for index in range(len(new), len(old)):
            changes[ITEM_REMOVED].append((path + (index,), old[index], None))
    elif old != new:
        changes[CHANGED].append((path + (key,), old, new))


def _Copy(value):
    kind = type(value)
    if kind is dict:
        return {key: _Copy(item) for key, item in value.items()}
    if kind is list:
        return [_Copy(item) for item in value]
    if kind in (str, int, bool, float, type(None)):
        return value
    return copy.deepcopy(value)
