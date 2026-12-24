import React from "react";
import {act, cleanup, fireEvent, render, screen, within} from "@testing-library/react";
import {Provider} from "react-redux";
import i18n from "../i18n/config";
import {autonaStore} from "../redux/store";
import {autonaStateSlice} from "../redux/autonaState";
import {PanelShellContext} from "../PanelShell/context";
import TelopPage from "./index";

// The Telop panel: show / hide, the text typed on the spot, the saved ones
// (add, edit, delete after a confirmation, move), the look, the time running
// out, failures shown on the page, the page's own window, and the list read
// again when it changed elsewhere.

jest.setTimeout(20000);

const STYLE = {position: "bottom-center", size: "medium", animation: "slide",
               backgroundColor: "#1a2440", accentColor: "#e8b923", textColor: "#ffffff"};
const HIDDEN = {visible: false, id: "", text: "", subText: "", seconds: 0,
                shownAt: 0, listRevision: 0, style: STYLE};

let items;
let writes;
let listRevision;
let reads;   // how many times the list was read
let hold;    // while set, an answer waits for it: {"METHOD /path": promise}
let refuse;  // {"METHOD /path": status}
let revision = 0;

function answer(status, data) {
    const body = JSON.stringify(status < 300 ? {ok: true, data}
        : {ok: false, error: {code: "X", message: "no"}});
    return {ok: status < 300, status, json: async () => JSON.parse(body),
            text: async () => body};
}

async function settle(ms = 0) {
    await act(async () => {
        jest.advanceTimersByTime(ms);
        for (let i = 0; i < 20; i++) {
            await Promise.resolve();
        }
    });
}

function setTelop(telop) {
    revision += 1;
    act(() => {
        autonaStore.dispatch(autonaStateSlice.actions.overwrite({
            state: {telop: {...HIDDEN, ...telop}}, revision}));
    });
}

async function renderPage({desktop = false} = {}) {
    render(
        <Provider store={autonaStore}>
            <PanelShellContext.Provider
                value={{panel: "telop", desktop, language: "en"}}>
                <TelopPage/>
            </PanelShellContext.Provider>
        </Provider>,
    );
    await settle();
}

const card = (title) => within(screen.getByRole("region", {name: i18n.t(title)}));
const onAirCard = () => card("telop_on_air_title");
const compose = () => card("telop_compose_title");
const list = () => card("telop_list_title");
const named = (key, text) => list().getByRole("button", {name: `${i18n.t(key)}: ${text}`});
const button = (scope, key) => scope.getByRole("button", {name: i18n.t(key)});
const field = (scope, key) => scope.getByLabelText(i18n.t(key));
const type = (scope, key, value) =>
    fireEvent.change(field(scope, key), {target: {value}});
const press = async (element) => {
    fireEvent.click(element);
    await settle();
};

beforeEach(() => {
    jest.useFakeTimers();
    items = [{id: "a", text: "First", subText: "Sub", seconds: 0},
             {id: "b", text: "Second", subText: "", seconds: 30}];
    writes = [];
    listRevision = 0;
    reads = 0;
    hold = {};
    refuse = {};
    if (typeof AbortSignal.timeout !== "function") {
        AbortSignal.timeout = () => undefined;
    }
    global.fetch = jest.fn(async (url, init) => {
        const method = init?.method ?? "GET";
        const {pathname} = new URL(url);
        const path = pathname.replace("/api/v1/", "");
        const body = init?.body ? JSON.parse(init.body) : undefined;
        if (method !== "GET") {
            writes.push([method, path, body]);
        }
        const refused = refuse[`${method} ${path}`];
        if (refused) {
            reads += method === "GET" ? 1 : 0;
            return answer(refused);
        }
        if (method === "GET") {
            reads += 1;
            const read = answer(200, {items, style: STYLE,
                                      current: {...HIDDEN, listRevision},
                                      onAir: false, now: Date.now()});
            await hold["GET telop"];
            return read;
        }
        if (path === "telop/items") {
            items = body.id ? items.map((item) => (item.id === body.id ? body : item))
                : [...items, {...body, id: "c"}];
            return answer(200, items);
        }
        if (path === "telop/items:delete") {
            items = items.filter((item) => item.id !== body.id);
            return answer(200, items);
        }
        if (path === "telop/items:reorder") {
            items = body.order.map((id) => items.find((item) => item.id === id));
            return answer(200, items);
        }
        if (path === "telop/style") {
            return answer(200, {...STYLE, ...body});
        }
        return answer(200, HIDDEN);
    });
    setTelop(HIDDEN);
});

afterEach(() => {
    cleanup();
    window.history.replaceState(null, "", "/");
    jest.useRealTimers();
    delete global.fetch;
});

test("a saved telop is shown in one click and taken off", async () => {
    await renderPage();

    await press(named("telop_show", "Second"));
    await press(button(onAirCard(), "telop_hide"));

    expect(writes).toEqual([["POST", "telop:show", {id: "b"}],
                            ["POST", "telop:hide", {}]]);
});

test("the telop typed on the spot is shown and registered", async () => {
    await renderPage();
    expect(button(compose(), "telop_show")).toBeDisabled();

    type(compose(), "telop_text", "Break");
    type(compose(), "telop_sub_text", "5 min");
    type(compose(), "telop_seconds", "601");
    expect(button(compose(), "telop_show")).toBeDisabled();
    type(compose(), "telop_seconds", "20");
    await press(button(compose(), "telop_show"));
    await press(button(compose(), "telop_register"));

    const body = {text: "Break", subText: "5 min", seconds: 20};
    expect(writes).toEqual([["POST", "telop:show", body], ["PUT", "telop/items", body]]);
    expect(named("telop_show", "Break")).toBeInTheDocument();
});

test("what is on air follows the state and goes off when the time is up", async () => {
    await renderPage();
    setTelop({visible: true, id: "b", text: "Second", seconds: 3, shownAt: Date.now()});
    await settle();

    expect(onAirCard().getByText("Second")).toBeInTheDocument();
    expect(onAirCard().getByText(i18n.t("telop_remaining", {seconds: 3}))).toBeInTheDocument();
    expect(list().getByText(i18n.t("telop_live"))).toBeInTheDocument();

    await settle(1000);
    expect(onAirCard().getByText(i18n.t("telop_remaining", {seconds: 2}))).toBeInTheDocument();

    await settle(2100);
    expect(onAirCard().getByText(i18n.t("telop_off_air"))).toBeInTheDocument();
    expect(list().queryByText(i18n.t("telop_live"))).toBeNull();
});

test("adding and editing: a state update keeps what is typed in the dialog", async () => {
    await renderPage();

    await press(button(list(), "telop_add"));
    let dialog = within(screen.getByRole("dialog"));
    type(dialog, "telop_text", "New one");
    setTelop({visible: true, text: "other", shownAt: Date.now()});
    await settle();
    expect(field(dialog, "telop_text").value).toBe("New one");
    await press(button(dialog, "commentary_roster_save"));
    await settle(1000);
    expect(screen.queryByRole("dialog")).toBeNull();

    await press(named("telop_edit", "First"));
    dialog = within(screen.getByRole("dialog"));
    type(dialog, "telop_text", "Renamed");
    await press(button(dialog, "commentary_roster_save"));
    await settle(1000);

    expect(writes).toEqual([
        ["PUT", "telop/items", {text: "New one", subText: "", seconds: 0}],
        ["PUT", "telop/items", {id: "a", text: "Renamed", subText: "Sub", seconds: 0}],
    ]);
    expect(named("telop_show", "Renamed")).toBeInTheDocument();
});

test("delete asks first", async () => {
    await renderPage();

    await press(named("telop_delete", "First"));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByText(i18n.t("telop_delete_confirm", {text: "First"}))).toBeInTheDocument();
    expect(writes).toEqual([]);
    await press(button(dialog, "telop_delete"));
    await settle(1000);

    expect(writes).toEqual([["POST", "telop/items:delete", {id: "a", confirm: true}]]);
    expect(list().queryByText("First")).toBeNull();
});

test("the list is moved up and down", async () => {
    await renderPage();
    expect(named("telop_move_up", "First")).toBeDisabled();

    await press(named("telop_move_down", "First"));
    await press(named("telop_move_up", "First"));

    expect(writes).toEqual([["POST", "telop/items:reorder", {order: ["b", "a"]}],
                            ["POST", "telop/items:reorder", {order: ["a", "b"]}]]);
});

test("a change of the look is sent at once", async () => {
    await renderPage();
    const style = card("telop_style_title");

    fireEvent.mouseDown(field(style, "telop_position"));
    await press(screen.getByRole("option", {name: i18n.t("telop_position_top_left")}));
    const color = field(style, "telop_color_accent");
    await act(async () => {
        color.value = "#ff0000";
        color.dispatchEvent(new Event("change", {bubbles: true}));
    });
    await settle();

    expect(writes).toEqual([["PATCH", "telop/style", {position: "top-left"}],
                            ["PATCH", "telop/style", {accentColor: "#ff0000"}]]);
});

test("a save that fails is shown, and the dialog keeps its input", async () => {
    refuse["PUT telop/items"] = 500;
    jest.spyOn(console, "error").mockImplementation(() => undefined);
    await renderPage();

    await press(button(list(), "telop_add"));
    const dialog = within(screen.getByRole("dialog"));
    type(dialog, "telop_text", "Kept");
    await press(button(dialog, "commentary_roster_save"));

    expect(dialog.getByText(i18n.t("telop_save_failed"))).toBeInTheDocument();
    expect(field(dialog, "telop_text").value).toBe("Kept");
});

test("a refused show is shown", async () => {
    refuse["POST telop:show"] = 401;
    jest.spyOn(console, "error").mockImplementation(() => undefined);
    await renderPage();

    await press(named("telop_show", "First"));

    expect(screen.getByText(i18n.t("commentary_token_required"))).toBeInTheDocument();
});

test("a list that cannot be read leaves typing on the spot", async () => {
    refuse["GET telop"] = 403;
    jest.spyOn(console, "error").mockImplementation(() => undefined);
    await renderPage();

    expect(list().getByText(i18n.t("commentary_token_required"))).toBeInTheDocument();
    expect(button(list(), "telop_add")).toBeDisabled();
    type(compose(), "telop_text", "Still works");
    expect(button(compose(), "telop_show")).toBeEnabled();
});

test("the overlay's URL for OBS", async () => {
    await renderPage();

    expect(screen.getByRole("textbox", {name: i18n.t("telop_obs_url")}).value).toMatch(
        /^http:\/\/127\.0\.0\.1:\d+\/layout\/telop\/index\.html$/);
});

// ── the page's own window ──

const pressOpen = () =>
    press(screen.getByRole("button", {name: i18n.t("telop_open_window")}));
const popupAt = (href) => ({
    closed: false, focus: jest.fn(), location: {href, replace: jest.fn()}});

test("in a browser the button opens one window and never loads an open one again", async () => {
    const first = popupAt("about:blank");
    window.open = jest.fn(() => first);
    await renderPage();

    await pressOpen();
    // By its name, and no "noopener": the window gets this tab's
    // sessionStorage, the token in it.
    expect(window.open.mock.calls).toEqual([
        ["", "autona-telop", "popup,width=480,height=900"]]);
    expect(first.location.replace.mock.calls).toEqual([["/web/telop?window=1"]]);

    // Open already, from the page mounted again too.
    cleanup();
    await renderPage();
    await pressOpen();
    expect(window.open).toHaveBeenCalledTimes(1);
    expect(first.focus).toHaveBeenCalledTimes(2);

    // The reference lost: the open one comes back by its name, as it is.
    first.closed = true;
    const open = popupAt("http://localhost/web/telop?window=1");
    window.open.mockReturnValue(open);
    await pressOpen();
    expect(open.location.replace).not.toHaveBeenCalled();
    expect(open.focus).toHaveBeenCalledTimes(1);

    // None made (a popup blocker).
    open.closed = true;
    window.open.mockReturnValue(null);
    await pressOpen();
    expect(window.open).toHaveBeenCalledTimes(3);
});

test("on the desktop every click asks for the exact URL", async () => {
    window.open = jest.fn(() => null);
    await renderPage({desktop: true});
    await pressOpen();
    await pressOpen();
    // Exactly what the desktop takes (_IsTelopWindowUrl).
    const call = ["/web/telop?window=1", "autona-telop", "popup,width=480,height=900"];
    expect(window.open.mock.calls).toEqual([call, call]);
});

test("taking down what is on air does not wait for the list", async () => {
    setTelop({visible: true, text: "x", shownAt: Date.now()});
    await renderPage();
    hold["GET telop"] = new Promise(() => undefined);
    changedElsewhere([...items, NEW]);
    await settle();
    await press(button(onAirCard(), "telop_hide"));
    expect(writes).toEqual([["POST", "telop:hide", {}]]);
});

test("in its own window: neither the button nor OBS's card, what is on air stays", async () => {
    window.history.replaceState(null, "", "/web/telop?window=1");
    await renderPage();

    expect(screen.queryByRole("button", {name: i18n.t("telop_open_window")})).toBeNull();
    expect(screen.queryByRole("region", {name: i18n.t("telop_obs_title")})).toBeNull();
    const region = screen.getByRole("region", {name: i18n.t("telop_on_air_title")});
    expect(region.parentElement).toHaveStyle({position: "sticky", top: "0px"});

    await press(named("telop_show", "First"));
    expect(writes).toEqual([["POST", "telop:show", {id: "a"}]]);
});

test("the page beside the others keeps the OBS card and does not stick", async () => {
    await renderPage();

    expect(screen.getByRole("region", {name: i18n.t("telop_obs_title")})).toBeInTheDocument();
    const region = screen.getByRole("region", {name: i18n.t("telop_on_air_title")});
    expect(region.parentElement).not.toHaveStyle({position: "sticky"});
});

// ── the list changed elsewhere ──

function changedElsewhere(next) {
    items = next;
    listRevision += 1;
    setTelop({listRevision});
}

const NEW = {id: "n", text: "From the other window", subText: "", seconds: 0};

test("a list changed elsewhere is read again, what is typed kept", async () => {
    await renderPage();
    expect(reads).toBe(1);
    type(compose(), "telop_text", "Half typed");
    await press(named("telop_edit", "First"));
    const dialog = within(screen.getByRole("dialog"));
    type(dialog, "telop_text", "Half edited");

    let release;
    hold["GET telop"] = new Promise((resolve) => {
        release = resolve;
    });
    changedElsewhere([...items, NEW]);
    await settle();
    // Nothing shown of the reading: the old list stays meanwhile.
    expect(reads).toBe(2);
    expect(screen.queryByText(i18n.t("commentary_loading"))).toBeNull();
    expect(screen.getByText("Second")).toBeInTheDocument();
    release();
    await settle();

    expect(screen.getByText(NEW.text)).toBeInTheDocument();
    expect(field(dialog, "telop_text").value).toBe("Half edited");
    expect(field(within(document.querySelector("main")), "telop_text").value).toBe("Half typed");

    // Another change of the telop reads nothing.
    setTelop({listRevision, visible: true, text: "x", shownAt: 1});
    await settle();
    expect(reads).toBe(2);
});

test("a change made between the page's read and its state is not missed", async () => {
    setTelop({listRevision: 1});
    await renderPage();
    items = [...items, NEW];
    expect(reads).toBe(2);
    listRevision = 1;
    setTelop({listRevision: 2});
    await settle();
    expect(list().getByText(NEW.text)).toBeInTheDocument();
});

test("a write's answer is not followed by an older list", async () => {
    await renderPage();
    let release;
    hold["GET telop"] = new Promise((resolve) => {
        release = resolve;
    });
    changedElsewhere([...items, NEW]);
    await settle();
    // Made while the list is read: sent after it, so its answer lands last.
    await press(named("telop_move_down", "First"));
    expect(writes).toEqual([]);
    delete hold["GET telop"];
    release();
    await settle();

    expect(writes.map(([, path]) => path)).toEqual(["telop/items:reorder"]);
    expect(list().getAllByRole("listitem").map((row) => row.textContent)).toEqual([
        expect.stringContaining("Second"), expect.stringContaining("First")]);
});

test("a list that cannot be read again stays, and is tried again", async () => {
    jest.spyOn(console, "error").mockImplementation(() => undefined);
    await renderPage();
    refuse["GET telop"] = 500;
    changedElsewhere([...items, NEW]);
    await settle();
    expect(list().getByText("First")).toBeInTheDocument();
    expect(reads).toBe(2);

    // Meanwhile the writes do not wait.
    await press(named("telop_show", "First"));
    expect(writes).toEqual([["POST", "telop:show", {id: "a"}]]);

    delete refuse["GET telop"];
    await settle(1000);
    expect(list().getByText(NEW.text)).toBeInTheDocument();
});
