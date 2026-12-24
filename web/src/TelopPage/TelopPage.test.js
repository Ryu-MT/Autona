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
// out, and failures shown on the page.

jest.setTimeout(20000);

const STYLE = {position: "bottom-center", size: "medium", animation: "slide",
               backgroundColor: "#1a2440", accentColor: "#e8b923", textColor: "#ffffff"};
const HIDDEN = {visible: false, id: "", text: "", subText: "", seconds: 0,
                shownAt: 0, style: STYLE};

let items;
let writes;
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

async function renderPage() {
    render(
        <Provider store={autonaStore}>
            <PanelShellContext.Provider
                value={{panel: "telop", desktop: false, language: "en"}}>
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
            return answer(refused);
        }
        if (method === "GET") {
            return answer(200, {items, style: STYLE, current: HIDDEN,
                                onAir: false, now: Date.now()});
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
