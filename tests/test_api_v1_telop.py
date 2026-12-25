"""The telop: core/TelopService and its /api/v1 routes.

Through Flask's test client against the real route tables, on the harness's
real state, with the saved file in a tmp folder: the saved texts and the
look (nothing written on a refusal, an unreadable file never replaced), what
goes on air and when it counts as over, the launch's seed, and the access
rules (the token from another computer, the reads too).
"""
import copy
import json

import pytest

from src.core import StateSchema as schema
from src.core import TelopService, WebAccess
from src.core.StateManager import StateManager
from tests.test_api_v1 import _assertRejected, client, webApp  # noqa: F401
from tests.test_web_access import LAN_PEER, settings  # noqa: F401

TELOP = "/api/v1/telop"
ITEMS = TELOP + "/items"
STYLE = TELOP + "/style"
SHOW = TELOP + ":show"
HIDE = TELOP + ":hide"
START = 1_800_000_000_000


def _ok(response):
    assert response.status_code == 200, response.get_data(as_text=True)
    body = response.get_json()
    assert body["ok"] is True
    assert body["revision"] == StateManager.revision
    return body["data"]


@pytest.fixture
def saved(autonaApp, tmp_path, monkeypatch):
    """The file (none yet), a launch's telop in the state; put back after."""
    path = tmp_path / "user_data" / "telops.json"
    monkeypatch.setattr(TelopService, "PATH", path)
    previous = copy.deepcopy(StateManager.Get(schema.TELOP_ROOT, None))
    StateManager.Set(schema.TELOP_ROOT, schema.DefaultTelop())
    yield path
    if previous is None:
        StateManager.Unset(schema.TELOP_ROOT)
    else:
        StateManager.Set(schema.TELOP_ROOT, previous)
    autonaApp.settle()


@pytest.fixture
def clock(monkeypatch):
    now = [START]
    monkeypatch.setattr(TelopService, "Now", lambda: now[0])
    return now


def _state():
    """The published telop, as the overlay gets it."""
    return StateManager.GetFullState()["state"][schema.TELOP_ROOT]


def _add(client, *texts):
    for text in texts:
        items = _ok(client.put(ITEMS, json={"text": text}))
    return items


# ── the saved texts ──────────────────────────────────────────────────────

def test_with_no_file_there_is_the_default_look_and_nothing(
        client, saved, clock):
    assert _ok(client.get(TELOP)) == {
        "items": [], "style": schema.TELOP_STYLE_DEFAULTS,
        "current": schema.DefaultTelop(), "onAir": False, "now": START}
    assert not saved.exists()


def test_items_are_added_edited_reordered_and_deleted(client, saved):
    first, = _ok(client.put(ITEMS, json={
        "text": " まもなく開始 ", "subText": " 配信台 ", "seconds": 600}))
    assert first == {"id": first["id"], "text": "まもなく開始",
                     "subText": "配信台", "seconds": 600}
    # The same text twice is two items.
    second = _add(client, "まもなく開始")[1]
    assert second["id"] != first["id"]
    assert (second["subText"], second["seconds"]) == ("", 0)

    edited = _ok(client.put(ITEMS, json={"id": first["id"], "text": "休憩"}))
    assert edited == [
        {"id": first["id"], "text": "休憩", "subText": "", "seconds": 0},
        second]

    order = [second["id"], first["id"]]
    items = _ok(client.post(ITEMS + ":reorder", json={"order": order}))
    assert items == edited[::-1]
    assert json.loads(saved.read_text(encoding="utf-8")) == {
        "style": schema.TELOP_STYLE_DEFAULTS, "items": items}
    assert _ok(client.get(TELOP))["items"] == items

    body = {"id": second["id"]}
    _assertRejected(client.post(ITEMS + ":delete", json=body),
                    "CONFIRMATION_REQUIRED", 409)
    assert _ok(client.get(TELOP))["items"] == items
    body["confirm"] = True
    assert _ok(client.post(ITEMS + ":delete", json=body)) == items[1:]
    _assertRejected(client.post(ITEMS + ":delete", json=body),
                    "NOT_FOUND", 404)
    _assertRejected(client.put(ITEMS, json=second), "NOT_FOUND", 404)
    assert _ok(client.get(TELOP))["items"] == items[1:]


@pytest.mark.parametrize("bad", [
    {}, {"text": " "}, {"text": None}, {"text": 1}, {"text": "A" * 201},
    {"text": "A\nB"}, {"text": "A\n"}, {"text": "A\u2028B"},
    {"text": "A\x00"}, {"text": "\ud800"},
    {"text": "A", "subText": "B" * 201}, {"text": "A", "subText": "B\r\nC"},
    {"text": "A", "subText": None}, {"text": "A", "seconds": -1},
    {"text": "A", "seconds": 601}, {"text": "A", "seconds": True},
    {"text": "A", "seconds": 1.0}, {"text": "A", "seconds": "5"},
    {"text": "A", "id": None}, {"text": "A", "id": ""}, {"text": "A", "id": 1},
    {"text": "A", "visible": True},
])
def test_an_invalid_item_writes_nothing(client, saved, bad):
    _assertRejected(client.put(ITEMS, json=bad))
    assert not saved.exists()


def test_the_longest_texts_are_taken(client, saved):
    item, = _ok(client.put(ITEMS, json={
        "text": "あ" * 200, "subText": "い" * 200, "seconds": 600}))
    assert len(item["text"]) == len(item["subText"]) == 200


def test_a_hundred_items_at_most(client, saved):
    for number in range(TelopService.MAX_ITEMS - 1):
        TelopService.Save({"text": str(number)})
    items = _add(client, "last")
    assert len(items) == 100
    before = saved.read_bytes()

    _assertRejected(client.put(ITEMS, json={"text": "over"}), "CONFLICT", 409)
    assert saved.read_bytes() == before
    # Editing one is not adding one.
    edited = _ok(client.put(ITEMS, json={"id": items[0]["id"], "text": "E"}))
    assert len(edited) == 100 and edited[0]["text"] == "E"


def test_a_reorder_names_every_item_once(client, saved):
    a, b = (item["id"] for item in _add(client, "A", "B"))
    before = saved.read_bytes()
    for order in (None, "ab", [], [a], [a, a], [a, b, b], [a, "x"], [a, 1],
                  [a, [b]]):
        _assertRejected(client.post(ITEMS + ":reorder", json={"order": order}))
    _assertRejected(client.post(ITEMS + ":reorder"))
    assert saved.read_bytes() == before


@pytest.mark.parametrize("bad", [
    b"", b"[]", b"{", b"\xff", b'{"items": {}}', b'{"items": [{"text": "A"}]}',
    b'{"items": [{"id": "a", "text": ""}]}',
    b'{"items": [{"id": "a", "text": "A"}, {"id": "a", "text": "B"}]}',
    b'{"style": {"size": "huge"}}', b'{"other": 1}',
])
def test_an_unreadable_file_is_never_replaced(client, saved, bad):
    saved.parent.mkdir()
    saved.write_bytes(bad)
    for response in (
            client.get(TELOP), client.put(ITEMS, json={"text": "A"}),
            client.post(ITEMS + ":delete", json={"id": "a", "confirm": True}),
            client.post(ITEMS + ":reorder", json={"order": []}),
            client.patch(STYLE, json={"size": "large"}),
            client.post(SHOW, json={"id": "a"})):
        _assertRejected(response, "INTERNAL", 500)
    assert saved.read_bytes() == bad
    assert _state() == schema.DefaultTelop()

    # A typed text needs no file, nor does a launch.
    assert _ok(client.post(SHOW, json={"text": "A"}))["visible"] is True
    TelopService.Seed()
    assert _state() == {**schema.DefaultTelop(),
                        "listRevision": _state()["listRevision"]}
    assert saved.read_bytes() == bad


def test_a_failed_replace_leaves_the_previous_file(saved, monkeypatch):
    items = TelopService.Save({"text": "A"})

    def refuse(source, target):
        raise OSError("cannot replace")

    monkeypatch.setattr(TelopService.os, "replace", refuse)
    with pytest.raises(OSError):
        TelopService.Save({"text": "B"})
    with pytest.raises(OSError):
        TelopService.UpdateStyle({"size": "large"})
    assert TelopService.Load()["items"] == items
    assert _state() == {**schema.DefaultTelop(), "listRevision": 1}
    assert [path.name for path in saved.parent.iterdir()] == ["telops.json"]


def test_every_change_to_the_list_moves_its_revision(client, saved):
    # The texts are not in the state: a page showing them (another window or
    # computer) reads them again when this moves.
    def revision():
        data = _ok(client.get(TELOP))
        assert data["current"]["listRevision"] == _state()["listRevision"]
        return data["current"]["listRevision"]

    assert revision() == 0
    a, b = (item["id"] for item in _add(client, "A", "B"))
    assert revision() == 2
    _ok(client.put(ITEMS, json={"id": a, "text": "C"}))
    assert revision() == 3
    _ok(client.post(ITEMS + ":reorder", json={"order": [b, a]}))
    assert revision() == 4
    _ok(client.post(ITEMS + ":delete", json={"id": a, "confirm": True}))
    assert revision() == 5

    # Neither a refusal, nor the look, nor what is on air.
    _assertRejected(client.put(ITEMS, json={"text": ""}))
    _assertRejected(client.put(ITEMS, json={"id": a, "text": "A"}),
                    "NOT_FOUND", 404)
    _assertRejected(client.post(ITEMS + ":delete",
                                json={"id": a, "confirm": True}),
                    "NOT_FOUND", 404)
    _ok(client.patch(STYLE, json={"size": "large"}))
    _ok(client.post(SHOW, json={"id": b}))
    _ok(client.post(HIDE))
    assert revision() == 5


def test_the_revision_moves_once_the_file_is_written(saved, monkeypatch):
    # Whoever reads on the new revision gets the new texts.
    seen = []
    realSet = StateManager.Set

    def recording(key, value, *args, **kwargs):
        seen.append((key, value, [
            item["text"] for item in TelopService.Load()["items"]]))
        return realSet(key, value, *args, **kwargs)

    monkeypatch.setattr(StateManager, "Set", recording)
    TelopService.Save({"text": "A"})
    assert seen == [("telop.listRevision", 1, ["A"])]


# ── on air ───────────────────────────────────────────────────────────────

def test_a_saved_telop_is_shown_shown_again_and_hidden(client, saved, clock):
    item, = _ok(client.put(ITEMS, json={
        "text": "A", "subText": "B", "seconds": 5}))
    before = StateManager.revision
    shown = _ok(client.post(SHOW, json={"id": item["id"]}))
    assert shown == {**schema.DefaultTelop(), **item, "visible": True,
                     "shownAt": START, "listRevision": 1}
    assert _state() == shown
    assert StateManager.revision == before + 1

    # Again, even within the same millisecond, is another showing.
    again = _ok(client.post(SHOW, json={"id": item["id"]}))
    assert again == {**shown, "shownAt": START + 1}
    clock[0] = START + 3000
    again = _ok(client.post(SHOW, json={"id": item["id"]}))
    assert _state() == again == {**shown, "shownAt": START + 3000}

    hidden = _ok(client.post(HIDE))
    assert _state() == hidden == {**shown, "visible": False, "shownAt": 0}
    before = StateManager.revision
    assert _ok(client.post(HIDE)) == hidden
    assert StateManager.revision == before


def test_a_typed_telop_is_shown_and_not_saved(client, saved, clock):
    shown = _ok(client.post(SHOW, json={"text": " Typed ", "seconds": 3}))
    assert _state() == shown == {
        "visible": True, "id": "", "text": "Typed", "subText": "",
        "seconds": 3, "shownAt": START, "listRevision": 0, "source": "",
        "style": schema.TELOP_STYLE_DEFAULTS,
        "commentStyle": schema.TELOP_STYLE_DEFAULTS}
    assert not saved.exists()


def test_a_refused_show_changes_nothing(client, saved):
    key = _add(client, "A")[0]["id"]
    before = StateManager.revision
    for bad in ({}, {"id": key, "text": "A"}, {"id": key, "seconds": 3},
                {"id": None}, {"id": ""}, {"text": ""}, {"subText": "A"},
                {"text": "A", "seconds": 601}, {"text": "A", "style": {}}):
        _assertRejected(client.post(SHOW, json=bad))
    _assertRejected(client.post(SHOW, json={"id": "missing"}),
                    "NOT_FOUND", 404)
    assert StateManager.revision == before
    assert _state() == {**schema.DefaultTelop(), "listRevision": 1}


def test_editing_and_deleting_leave_what_is_on_air(client, saved):
    key = _add(client, "A")[0]["id"]
    shown = _ok(client.post(SHOW, json={"id": key}))
    _ok(client.put(ITEMS, json={"id": key, "text": "Edited"}))
    assert _state() == {**shown, "listRevision": 2}
    _ok(client.post(ITEMS + ":delete", json={"id": key, "confirm": True}))
    assert _state() == {**shown, "listRevision": 3}


def test_on_air_ends_when_the_seconds_are_over(client, saved, clock):
    def onAir():
        data = _ok(client.get(TELOP))
        assert data["now"] == clock[0]
        assert data["current"] == _state()
        return data["onAir"]

    assert onAir() is False
    _ok(client.post(SHOW, json={"text": "A", "seconds": 5}))
    clock[0] = START + 4999
    assert onAir() is True
    clock[0] = START + 5000
    assert onAir() is False
    # Nothing is written for it: the readers count.
    assert _state()["visible"] is True

    _ok(client.post(SHOW, json={"text": "A"}))
    clock[0] += 10 ** 9
    assert onAir() is True
    _ok(client.post(HIDE))
    assert onAir() is False


# ── the look ─────────────────────────────────────────────────────────────

def test_the_look_is_saved_and_reaches_what_is_on_air(client, saved):
    items = _add(client, "A")
    shown = _ok(client.post(SHOW, json={"id": items[0]["id"]}))
    style = _ok(client.patch(STYLE, json={
        "position": "top-left", "textColor": "#ABCDEF"}))
    assert style == {**schema.TELOP_STYLE_DEFAULTS, "position": "top-left",
                     "textColor": "#abcdef"}
    # The rest untouched: not shown anew.
    assert _state() == {**shown, "style": style, "commentStyle": style}
    data = _ok(client.get(TELOP))
    assert data["style"] == style and data["items"] == items

    # The next one is shown in it, one shown while hidden too.
    _ok(client.post(HIDE))
    assert _state()["style"] == style
    assert _ok(client.post(SHOW, json={"text": "B"}))["style"] == style


@pytest.mark.parametrize("bad", [
    {}, {"size": "huge"}, {"position": "center"}, {"animation": None},
    {"size": ["large"]}, {"textColor": "#fff"}, {"textColor": "red"},
    {"textColor": "#ffffff\n"}, {"font": "x"},
    {"size": "large", "accentColor": "#12345g"},
])
def test_an_invalid_look_writes_nothing(client, saved, bad):
    _assertRejected(client.patch(STYLE, json=bad))
    assert not saved.exists()
    assert _state() == schema.DefaultTelop()


# ── the launch ───────────────────────────────────────────────────────────

def test_a_launch_starts_hidden_in_the_saved_look(client, saved, clock):
    style = _ok(client.patch(STYLE, json={"size": "large"}))
    _add(client, "A")
    _ok(client.post(SHOW, json={"text": "A"}))
    TelopService.Seed()
    # A number no page kept open over the restart can hold already.
    assert _state() == {**schema.DefaultTelop(style), "listRevision": START}


def test_the_catalog_names_every_key():
    default = schema.DefaultTelop()
    assert schema.KEY_CATALOG[schema.TELOP_ROOT] == tuple(
        key for key in default if key not in ("style", "commentStyle")
    ) + tuple(f"{look}.{key}" for look in ("style", "commentStyle")
              for key in default["style"])


# ── who may ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("method, path, body", [
    ("get", TELOP, None),
    ("put", ITEMS, {"text": "A"}),
    ("post", ITEMS + ":delete", {"id": "a", "confirm": True}),
    ("post", ITEMS + ":reorder", {"order": []}),
    ("patch", STYLE, {"size": "large"}),
    ("post", SHOW, {"text": "A"}),
    ("post", HIDE, None),
])
def test_another_computer_needs_the_token(
        webApp, settings, saved, method, path, body):
    peer = webApp.test_client()
    peer.environ_base["REMOTE_ADDR"] = LAN_PEER
    send = getattr(peer, method)

    _assertRejected(send(path, json=body), "UNAUTHENTICATED", 401)
    assert not saved.exists()
    assert _state() == schema.DefaultTelop()

    token = WebAccess.RegenerateToken()
    assert send(path, json=body, headers={WebAccess.TOKEN_HEADER: token}
                ).status_code in (200, 404)


def test_the_texts_are_not_logged(client, saved):
    from loguru import logger

    lines = []
    sink = logger.add(lambda message: lines.append(str(message)))
    try:
        key = _ok(client.put(ITEMS, json={"text": "SECRET"}))[0]["id"]
        _ok(client.post(SHOW, json={"text": "SECRET"}))
        _ok(client.post(HIDE, json={"text": "SECRET"}))
        _assertRejected(client.post(
            SHOW, json={"id": key, "text": "SECRET"}))
        saved.write_text('{"items": [{"text": "SECRET"}]}', encoding="utf-8")
        _assertRejected(client.get(TELOP), "INTERNAL", 500)
    finally:
        logger.remove(sink)
    assert any("op=telop.show" in line for line in lines)
    assert "SECRET" not in "".join(lines)


# ── the built-in plugin (ADR-009 D9) ─────────────────────────────────────

def test_the_plugins_page_reads_the_telop_as_a_built_in(client, monkeypatch):
    from src.core import TelopPlugin

    monkeypatch.setattr(WebAccess, "_shellSecret", None)
    headers = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors",
               "Sec-Fetch-Dest": "empty",
               WebAccess.SHELL_HEADER: WebAccess.IssueShellSecret()}
    url = f"/api/v1/plugins/{TelopPlugin.PLUGIN_ID}"
    response = client.get(url, headers=headers)
    assert response.status_code == 200, response.get_data(as_text=True)
    detail = response.get_json()["data"]
    assert (detail["badge"], detail["state"]) == ("builtin", "ready")
    assert detail["jobs"] == detail["settings"] == []
    assert detail["permissions"]["network"] == ["www.googleapis.com"]
