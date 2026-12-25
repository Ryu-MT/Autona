import React from "react";
import {act, fireEvent, render, screen, within} from "@testing-library/react";
import {Provider} from "react-redux";
import i18n from "../i18n/config";
import {autonaStore} from "../redux/store";
import {
    autonaPlayersSlice,
    autonaStateSlice,
    websocketInfoSlice,
} from "../redux/autonaState";
import socketConnection from "../websocketConnection";
import {STATE_FIELD_DEBOUNCE_MS} from "../PanelShell/useStateField";
import CommentaryPage, {
    LOAD_ATTEMPTS,
    LOAD_RETRY_MS,
    WRITE_TIMEOUT_MS,
    movedOrder,
} from "./index";

// The Commentary panel in React (ADR-005 S4b): it shows commentary.* from
// the state and writes through /api/v1/commentary. The input rules are
// useStateField's (focused field not overwritten, no send while an IME
// composes); a fifth caster refused by the server puts the checkbox back.

// The wait of a test here is fake timers, so nothing waits in real time. What
// takes the time is CPU: the page is 12 cards of MUI fields (a mount is about
// 300 ms in jsdom). Under 1 s to 4 s on an idle machine; a whole `npm test`
// makes that 5-6 times longer, which went past the default 5 s (twice, the
// test of a write that never answers).
jest.setTimeout(20000);

jest.mock("../websocketConnection", () => {
    const asks = [];
    const socket = {connected: false, emit: jest.fn(), on: jest.fn(), off: jest.fn(),
                    // What was asked for with an answer expected (playerDb.ts).
                    asks, timeout: () => ({emit: (event) => asks.push(event)})};
    return {__esModule: true, default: {instance: () => socket}};
});

const SLOTS = Array.from({length: 12}, (_, i) => String(i + 1));
const OPTIONS = {
    roles: ["実況", "解説"],
    icons: [{id: "mic", label: "マイク"}, {id: "test-icon", label: "Test icon"}],
    slots: SLOTS,
    maxDisplay: 4,
};
const ROSTER = "/api/v1/commentary/roster";
const PROFILE = {
    id: "one", nameJa: "オムナオ", nameEn: "Omunao", preferred: "ja",
    team: "Club", role: "実況", twitter: "omu", icon: "mic", note: "Guest",
};
let profiles;
const DESIGN = {
    id: "commentators", kind: "commentary", displayName: "Default",
    entry: "index.html",
};
const OTHER_DESIGN = {
    id: "custom/casters", kind: "commentary", displayName: "Custom",
    entry: "index.html",
};

function caster(fields = {}) {
    return {
        name: "", team: "", twitter: "", role: "", icon: "", note: "",
        display: 0, ...fields,
    };
}

function lineup(overrides = {}) {
    const slots = {};
    SLOTS.forEach((slot) => {
        slots[slot] = caster(overrides[slot]);
    });
    return slots;
}

let revision = 0;

function setState(commentary, rest = {}) {
    revision += 1;
    act(() => {
        autonaStore.dispatch(autonaStateSlice.actions.overwrite({
            state: {commentary, tournamentInfo: {}, ...rest}, revision,
        }));
    });
}

function answer(status, body) {
    return {
        ok: status >= 200 && status < 300,
        status,
        json: async () => body,
        text: async () => JSON.stringify(body),
    };
}

// What the server answers to a write (PATCH / POST / PUT): 200 by default.
let writeStatus;
// GET path suffix -> how many more times it answers 500.
let failing;
// A write path suffix whose next request never answers.
let hang;

function writes(method, path) {
    return global.fetch.mock.calls
        .filter(([url, init]) => (init?.method ?? "GET") === method
            && url.endsWith(path))
        .map(([, init]) => JSON.parse(init.body));
}

async function settle(ms = 0) {
    await act(async () => {
        jest.advanceTimersByTime(ms);
        for (let i = 0; i < 8; i++) {
            await Promise.resolve();
        }
    });
}

function renderBare() {
    render(
        <Provider store={autonaStore}>
            <CommentaryPage/>
        </Provider>,
    );
}

async function renderPage() {
    renderBare();
    await settle();
    await screen.findByRole("region", {
        name: i18n.t("commentary_slot", {slot: "1"}), hidden: true,
    });
}

// `hidden: true`: these run many times a test, and without it each element
// the query looks at is checked for being hidden, through jsdom's
// getComputedStyle over the theme's rules (about 600 ms a query on this page's
// 12 cards, 3 ms with it). Nothing on the page is hidden to find by mistake.
function card(slot) {
    return screen.getByRole("region", {
        name: i18n.t("commentary_slot", {slot}), hidden: true,
    });
}

function nameField(slot) {
    return within(card(slot)).getByRole("combobox", {
        name: i18n.t("commentary_name"), hidden: true,
    });
}

function displayBox(slot) {
    return within(card(slot)).getByRole("checkbox", {
        name: i18n.t("commentary_display"), hidden: true,
    });
}

beforeEach(() => {
    jest.useFakeTimers();
    profiles = [];
    writeStatus = 200;
    failing = {};
    hang = null;
    if (typeof AbortSignal.timeout !== "function") {
        AbortSignal.timeout = () => undefined;
    }
    unlisted = [];
    listedContract = null;
    global.fetch = jest.fn(async (url, init) => {
        const method = init?.method ?? "GET";
        const failed = Object.keys(failing).find((path) => url.endsWith(path));
        if (method === "GET" && failed && failing[failed] > 0) {
            failing[failed] -= 1;
            return answer(500, {ok: false});
        }
        if (method !== "GET" && hang && url.endsWith(hang)) {
            hang = null;
            return new Promise(() => {});
        }
        if (method !== "GET") {
            if (url.endsWith("/api/v1/layouts/selected/commentary")) {
                return answer(writeStatus, {ok: true, data: OTHER_DESIGN});
            }
            return answer(writeStatus, writeStatus === 200
                ? {ok: true, revision: 1}
                : {ok: false, error: {code: "CONFLICT", message: "no"}});
        }
        if (url.endsWith("/api/v1/commentary/options")) {
            return answer(200, {ok: true, data: OPTIONS});
        }
        if (url.endsWith(ROSTER)) {
            return answer(200, {ok: true, data: profiles});
        }
        if (url.endsWith("/api/v1/shell-session")) {
            return answer(200, {ok: true, data: {ticket: "test"}});
        }
        if (url.endsWith("/api/v1/layouts/kit/commentary/ai-prompt")) {
            return answer(200, {ok: true, data: {text: "Commentary"}});
        }
        if (url.endsWith("/api/v1/layouts?kind=commentary")) {
            return answer(200, {ok: true, data: [DESIGN, OTHER_DESIGN].map(
                (entry) => (listedContract ? {...entry, contract: listedContract}
                                           : entry)), unlisted});
        }
        if (url.endsWith("/api/v1/layouts/selected/commentary")) {
            return answer(200, {ok: true, data: DESIGN});
        }
        if (url.endsWith("/api/v1/health")) {
            // The preview listener's port (ADR-005 S-final SF-8a).
            return answer(200, {ok: true, data: {previewPort: 52345}});
        }
        return answer(404, {ok: false});
    });
    setState(lineup());
    act(() => {
        autonaStore.dispatch(autonaPlayersSlice.actions.overwrite({}));
    });
});

afterEach(() => {
    jest.useRealTimers();
    delete global.fetch;
});

// GET /api/v1/layouts' folders it could not list (ADR-008 D3).
let unlisted = [];
// The contract the list's entries declare (null: none), as read now.
let listedContract = null;

test("the slots and the role suggestions come from the server", async () => {
    await renderPage();

    SLOTS.forEach((slot) => expect(card(slot)).toBeInTheDocument());
    const role = within(card("1")).getByRole("combobox", {name: i18n.t("commentary_role")});
    fireEvent.focus(role);
    fireEvent.keyDown(role, {key: "ArrowDown"});

    expect(screen.getByRole("option", {name: "実況"})).toBeInTheDocument();
    expect(screen.getByRole("option", {name: "解説"})).toBeInTheDocument();
});

test("the cards are on screen", async () => {
    // The one test that looks: the locators here do not (`hidden: true`). The
    // first and the last card, the box by its label (MUI's input has opacity 0).
    await renderPage();

    ["1", "12"].forEach((slot) => {
        expect(card(slot)).toBeVisible();
        expect(nameField(slot)).toBeVisible();
        expect(displayBox(slot).closest("label")).toBeVisible();
    });
});

test("the cards show the state as it changes", async () => {
    await renderPage();

    setState(lineup({2: {name: "Alice", display: 1}}));

    expect(nameField("2")).toHaveValue("Alice");
    expect(displayBox("2")).toBeChecked();
    expect(nameField("1")).toHaveValue("");
});

const muteUrl = "/api/v1/plugins/taguyan.commentary/settings";
const allMuted = {name: true, team: true, role: true, icon: true, note: true, twitter: true};

test("unchecking Team hides it on all cards and checking it restores the values", async () => {
    const casters = lineup({1: {name: "Alice", team: "A", display: 1}, 12: {team: "Z"}});
    setState(casters, {commentary_display: {muted: {}}});
    await renderPage();
    await settle();
    fireEvent.click(screen.getByRole("button", {name: i18n.t("commentary_settings"), hidden: true}));
    const team = () => screen.getByRole("checkbox", {name: i18n.t("commentary_team"), hidden: true});
    expect(team()).toBeChecked();
    fireEvent.click(team());
    expect(team()).not.toBeChecked();
    await settle();
    expect(writes("PATCH", muteUrl)).toEqual([{values: {team: true}}]);
    setState(casters, {commentary_display: {muted: {team: true}}});
    expect(team()).not.toBeChecked();
    expect(screen.queryAllByRole("textbox", {name: i18n.t("commentary_team"), hidden: true})).toHaveLength(0);
    expect(nameField("1")).toHaveValue("Alice");
    expect(displayBox("1")).toBeChecked();
    expect(displayBox("12")).not.toBeChecked();
    fireEvent.click(team());
    await settle();
    expect(writes("PATCH", muteUrl)[1]).toEqual({values: {team: false}});
    setState(casters, {commentary_display: {muted: {team: false}}});
    expect(team()).toBeChecked();
    expect(within(card("1")).getByDisplayValue("A")).toBeVisible();
    expect(within(card("12")).getByDisplayValue("Z")).toBeVisible();
    expect(writes("PATCH", "/api/v1/commentary/1")).toEqual([]);
});

test("all muted leaves the grip and display switch, with a single reset", async () => {
    setState(lineup(), {commentary_display: {muted: allMuted}});
    await renderPage();
    await settle();
    expect(within(card("1")).queryAllByRole("textbox")).toHaveLength(0);
    expect(within(card("1")).queryAllByRole("combobox")).toHaveLength(0);
    expect(displayBox("1")).toBeEnabled();
    dragCard("1", "3");
    fireEvent.click(screen.getByRole("button", {name: i18n.t("commentary_settings"), hidden: true}));
    fireEvent.click(screen.getByRole("button", {name: i18n.t("commentary_show_all_fields")}));
    await settle();
    expect(writes("POST", "/api/v1/commentary/reorder")).toEqual([
        {order: ["2", "3", "1", ...SLOTS.slice(3)]},
    ]);
    expect(writes("PATCH", muteUrl)).toEqual([{values: {
        name: false, team: false, role: false, icon: false, note: false, twitter: false,
    }}]);
});

test("card count hides the tail but keeps its on-air slots in the cap and reorder", async () => {
    const casters = lineup({1: {display: 1}, 2: {display: 1}, 3: {display: 1},
                            12: {display: 1, name: "Last"}});
    const showCount = (cardCount) => setState(casters, {
        commentary_display: {muted: {}, cardCount, nameStyle: "profile"},
    });
    showCount(12);
    await renderPage();
    await settle();
    fireEvent.click(screen.getByRole("button", {name: i18n.t("commentary_settings"), hidden: true}));
    fireEvent.mouseDown(screen.getByRole("combobox", {name: i18n.t("commentary_card_count"), hidden: true}));
    expect(screen.getAllByRole("option").map(o => o.textContent))
        .toEqual(["4", "5", "6", "7", "8", "9", "10", "11", "12"]);
    fireEvent.click(screen.getByRole("option", {name: "4"}));
    await settle(500);
    expect(writes("PATCH", muteUrl)).toEqual([{values: {card_count: "4"}}]);
    showCount(4);
    expect(document.querySelectorAll("[data-caster-card]")).toHaveLength(4);
    expect(displayBox("4")).toBeDisabled();
    dragCard("1", "4");
    await settle();
    expect(writes("POST", "/api/v1/commentary/reorder")).toEqual([
        {order: ["2", "3", "4", "1", ...SLOTS.slice(4)]},
    ]);
    fireEvent.click(screen.getByRole("button", {name: i18n.t("commentary_show_all"), hidden: true}));
    expect(nameField("12")).toHaveValue("Last");
    expect(displayBox("12")).toBeChecked();
    fireEvent.click(screen.getByRole("button", {
        name: i18n.t("commentary_restore_count", {count: 4}), hidden: true,
    }));
    expect(document.querySelectorAll("[data-caster-card]")).toHaveLength(4);
    expect(writes("PATCH", muteUrl)).toHaveLength(1);
    expect(writes("PATCH", "/api/v1/commentary/12")).toEqual([]);
});

test("the name preference affects new roster picks only, keeping the UI Japanese", async () => {
    const language = i18n.language;
    await i18n.changeLanguage("ja");
    try {
        profiles = [{...PROFILE, nameJa: "オムナオト", nameEn: "Omnaoto"},
                    {...PROFILE, id: "jp", nameJa: "ケイ", nameEn: ""}];
        const casters = lineup({3: {name: "手入力"}});
        const style = nameStyle => setState(casters, {
            commentary_display: {muted: {}, cardCount: 4, nameStyle},
        });
        style("profile");
        await renderPage();
        await settle();
        fireEvent.click(screen.getByRole("button", {name: "表示設定", hidden: true}));
        fireEvent.mouseDown(screen.getByRole("combobox", {name: "名簿の名前表記", hidden: true}));
        fireEvent.click(screen.getByRole("option", {name: "英字優先"}));
        await settle(500);
        expect(writes("PATCH", muteUrl)).toEqual([{values: {name_style: "en"}}]);
        style("en");
        const pick = async (slot, query, name) => {
            const field = nameField(slot);
            fireEvent.focus(field);
            fireEvent.change(field, {target: {value: query}});
            fireEvent.click(screen.getByRole("option"));
            await settle();
            expect(field).toHaveValue(name);
            expect(writes("PATCH", `/api/v1/commentary/${slot}`)[0])
                .toMatchObject({name, role: "実況", team: "Club"});
        };
        await pick("1", "オム", "Omnaoto");
        await pick("2", "ケイ", "ケイ");
        expect(nameField("3")).toHaveValue("手入力");
        expect(i18n.language).toBe("ja");
        expect(within(card("1")).getByText("配信に表示")).toBeVisible();
        style("ja");
        await pick("4", "Omna", "オムナオト");
        expect(profiles[0].preferred).toBe("ja");
        expect(writes("PUT", ROSTER)).toEqual([]);
        expect(writes("PATCH", "/api/v1/commentary/3")).toEqual([]);
    } finally {
        await act(async () => { await i18n.changeLanguage(language); });
    }
});

test("single name mode edits only the default name, with no hidden alias in the write", async () => {
    profiles = [{...PROFILE, name: PROFILE.nameJa}];
    setState(lineup(), {commentary_display: {muted: {}, cardCount: 4, nameStyle: "single"}});
    await renderPage();
    fireEvent.click(screen.getByRole("button", {name: i18n.t("commentary_roster")}));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.queryByText(/Omunao/)).toBeNull();
    fireEvent.click(dialog.getByRole("button", {name: /オムナオ/}));
    const name = dialog.getByRole("textbox", {name: i18n.t("commentary_name")});
    expect(name).toHaveValue("オムナオ");
    expect(dialog.queryByLabelText(i18n.t("commentary_name_en"))).toBeNull();
    fireEvent.change(name, {target: {value: "オムナオト"}});
    writeStatus = 500;
    fireEvent.click(dialog.getByRole("button", {name: i18n.t("commentary_roster_save")}));
    await settle();
    expect(writes("PUT", ROSTER)).toEqual([{
        id: PROFILE.id, name: "オムナオト", team: "Club", twitter: "omu",
        role: "実況", icon: "mic", note: "Guest",
    }]);
});

test("typing is sent to the slot's field after the debounce", async () => {
    await renderPage();

    fireEvent.focus(nameField("3"));
    fireEvent.change(nameField("3"), {target: {value: "Bob"}});
    await settle(STATE_FIELD_DEBOUNCE_MS);

    expect(writes("PATCH", "/api/v1/commentary/3")).toEqual([{name: "Bob"}]);
});

test("mounting and state updates alone send nothing", async () => {
    await renderPage();
    await settle(STATE_FIELD_DEBOUNCE_MS);

    setState(lineup({2: {name: "Alice", display: 1}}));
    await settle(STATE_FIELD_DEBOUNCE_MS);

    expect(writes("PATCH", "/api/v1/commentary/2")).toEqual([]);
    const sent = global.fetch.mock.calls
        .filter(([, init]) => (init?.method ?? "GET") !== "GET");
    expect(sent).toEqual([]);
});

test("a state update does not overwrite the field being typed into", async () => {
    await renderPage();
    const field = nameField("1");

    fireEvent.focus(field);
    fireEvent.change(field, {target: {value: "Ali"}});
    // Another writer changes the name while it is being typed.
    setState(lineup({1: {name: "Someone else"}}));

    expect(nameField("1")).toHaveValue("Ali");
});

test("nothing is sent while an IME composes", async () => {
    await renderPage();
    const field = nameField("1");

    fireEvent.focus(field);
    fireEvent.compositionStart(field);
    fireEvent.change(field, {target: {value: "やま"}});
    await settle(STATE_FIELD_DEBOUNCE_MS * 4);
    expect(writes("PATCH", "/api/v1/commentary/1")).toEqual([]);

    // Enter confirms the conversion: not a pick, not a send of its own.
    fireEvent.keyDown(field, {key: "Enter", keyCode: 229, which: 229});
    fireEvent.change(field, {target: {value: "山田"}});
    fireEvent.compositionEnd(field);
    await settle(STATE_FIELD_DEBOUNCE_MS);

    expect(writes("PATCH", "/api/v1/commentary/1")).toEqual([{name: "山田"}]);
});

test("checking a caster shows them on stream", async () => {
    await renderPage();

    fireEvent.click(displayBox("2"));
    await settle();

    expect(writes("PATCH", "/api/v1/commentary/2")).toEqual([{display: true}]);
    expect(displayBox("2")).toBeChecked();
});

test("a fifth caster refused by the server puts the checkbox back", async () => {
    // Three shown here; the server already has a fourth (another writer).
    setState(lineup({1: {display: 1}, 2: {display: 1}, 3: {display: 1}}));
    await renderPage();
    writeStatus = 409;

    fireEvent.click(displayBox("5"));
    expect(displayBox("5")).toBeChecked();
    await settle();

    expect(writes("PATCH", "/api/v1/commentary/5")).toEqual([{display: true}]);
    expect(displayBox("5")).not.toBeChecked();
    expect(screen.getByText(i18n.t("commentary_display_limit", {max: 4})))
        .toBeInTheDocument();
});

test("a write that never answers is given up on and the next one goes", async () => {
    await renderPage();
    hang = "/api/v1/commentary/1";

    fireEvent.focus(nameField("1"));
    fireEvent.change(nameField("1"), {target: {value: "Ada"}});
    await settle(STATE_FIELD_DEBOUNCE_MS);
    fireEvent.click(displayBox("2"));
    await settle(WRITE_TIMEOUT_MS - STATE_FIELD_DEBOUNCE_MS - 1);
    // Queued behind the write that does not answer.
    expect(writes("PATCH", "/api/v1/commentary/2")).toEqual([]);

    await settle(STATE_FIELD_DEBOUNCE_MS + 1);

    expect(screen.getByText(i18n.t("request_failed"))).toBeInTheDocument();
    expect(writes("PATCH", "/api/v1/commentary/2")).toEqual([{display: true}]);
});

test("a write refused for want of the access token is told once", async () => {
    await renderPage();
    writeStatus = 401;
    const told = () => screen.queryByText(i18n.t("commentary_token_required"));

    fireEvent.click(displayBox("1"));
    await settle();
    expect(told()).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("alert")).getByRole("button"));
    await settle(1000);
    expect(told()).toBeNull();

    writeStatus = 403;
    fireEvent.click(displayBox("2"));
    await settle();

    expect(writes("PATCH", "/api/v1/commentary/2")).toEqual([{display: true}]);
    expect(told()).toBeNull();
    expect(screen.queryByText(i18n.t("request_failed"))).toBeNull();
});

test("a load that fails is tried again", async () => {
    failing["/api/v1/commentary/options"] = LOAD_ATTEMPTS - 1;
    renderBare();
    await settle();
    for (let attempt = 1; attempt < LOAD_ATTEMPTS; attempt++) {
        await settle(LOAD_RETRY_MS * attempt);
    }

    expect(await screen.findByRole("region", {
        name: i18n.t("commentary_slot", {slot: "1"}),
    })).toBeInTheDocument();
    expect(screen.queryByText(i18n.t("commentary_load_failed"))).toBeNull();
});

test("a load that keeps failing can be reloaded", async () => {
    failing["/api/v1/layouts?kind=commentary"] = LOAD_ATTEMPTS;
    renderBare();
    await settle();
    for (let attempt = 1; attempt < LOAD_ATTEMPTS; attempt++) {
        await settle(LOAD_RETRY_MS * attempt);
    }
    expect(screen.getByText(i18n.t("commentary_load_failed"))).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", {name: i18n.t("commentary_reload")}));
    await settle();

    expect(await screen.findByRole("region", {
        name: i18n.t("commentary_slot", {slot: "1"}),
    })).toBeInTheDocument();
    expect(screen.queryByText(i18n.t("commentary_load_failed"))).toBeNull();
});

test("with four shown, the others cannot be checked", async () => {
    setState(lineup({1: {display: 1}, 2: {display: 1}, 3: {display: 1},
                     4: {display: 1}}));
    await renderPage();

    expect(displayBox("5")).toBeDisabled();
    expect(displayBox("4")).toBeEnabled();
});

function dragCard(from, onto) {
    const grip = within(card(from)).getByRole("button", {name: i18n.t("commentary_drag")});
    const dataTransfer = {setData: jest.fn(), setDragImage: jest.fn()};
    fireEvent.dragStart(grip, {dataTransfer});
    fireEvent.dragOver(card(onto), {dataTransfer});
    fireEvent.drop(card(onto), {dataTransfer});
    fireEvent.dragEnd(grip, {dataTransfer});
}

test("dragging a card reorders the casters on the server", async () => {
    await renderPage();

    // jsdom has no layout: a drop lands below the card it is dropped on.
    dragCard("1", "3");
    await settle();

    expect(writes("POST", "/api/v1/commentary/reorder")).toEqual([
        {order: ["2", "3", "1", ...SLOTS.slice(3)]},
    ]);
});

test("a card dropped where it was sends nothing", async () => {
    await renderPage();

    dragCard("2", "1");  // below card 1: where card 2 already is
    await settle();

    expect(writes("POST", "/api/v1/commentary/reorder")).toEqual([]);
});

test("a drag sends what is being typed to the slot it was typed into first", async () => {
    await renderPage();
    const field = nameField("1");

    fireEvent.focus(field);
    fireEvent.change(field, {target: {value: "Carol"}});
    field.focus();
    dragCard("1", "3");
    await settle();

    const sent = global.fetch.mock.calls
        .filter(([, init]) => init?.method && init.method !== "GET")
        .map(([url, init]) => [url.replace(/^.*\/api\/v1/, ""), JSON.parse(init.body)]);
    expect(sent[0]).toEqual(["/commentary/1", {name: "Carol"}]);
    expect(sent[1][0]).toEqual("/commentary/reorder");
});

test("the order moves one card and keeps the rest", () => {
    const slots = ["1", "2", "3", "4"];
    expect(movedOrder(slots, "3", 0)).toEqual(["3", "1", "2", "4"]);
    expect(movedOrder(slots, "1", 4)).toEqual(["2", "3", "4", "1"]);
    expect(movedOrder(slots, "2", 1)).toEqual(slots);
    expect(movedOrder(slots, "2", 2)).toEqual(slots);
});

function loadPlayerDb() {
    act(() => {
        autonaStore.dispatch(autonaPlayersSlice.actions.overwrite({
            "AB | Taro": {
                gamerTag: "Taro", prefix: "AB", name: "Taro Yamada",
                twitter: "taro", country_code: "JP", custom_textbox: "",
                prefixed_tag: "",
            },
            "Hanako": {
                gamerTag: "Hanako", prefix: "", name: "", twitter: "",
                country_code: "", custom_textbox: "", prefixed_tag: "",
            },
        }));
    });
}

test("either spelling finds a roster profile before players and fills only the live fields", async () => {
    loadPlayerDb();
    profiles = [PROFILE, {...PROFILE, id: "two", nameJa: "タロウ", nameEn: "Taro"}];
    setState(lineup({1: {display: 1, role: "old", team: "old"}}));
    await renderPage();
    const field = nameField("1");
    fireEvent.focus(field);
    fireEvent.change(field, {target: {value: "Ta"}});
    const matches = screen.getAllByRole("option");
    expect(matches[0]).toHaveTextContent("タロウ");
    expect(matches[1]).toHaveTextContent("AB | Taro");
    for (const value of ["オム", "おむ", "ｵﾑ", "OMU", "nao"]) {
        fireEvent.change(field, {target: {value}});
        expect(screen.getByRole("option")).toHaveTextContent("オムナオ / Omunao");
    }
    fireEvent.click(screen.getByRole("option"));
    expect(field).toHaveValue("オムナオ");
    await settle(STATE_FIELD_DEBOUNCE_MS * 2);
    expect(writes("PATCH", "/api/v1/commentary/1")).toEqual([{
        name: "オムナオ", team: "Club", twitter: "omu", role: "実況",
        icon: "mic", note: "Guest",
    }]);
    expect(writes("POST", "/api/v1/commentary/1/player")).toEqual([]);
    expect(displayBox("1")).toBeChecked();
});

test("a changed player database is read when a name field gets the focus", async () => {
    const {asks} = socketConnection.instance();
    asks.length = 0;
    loadPlayerDb();
    await renderPage();
    act(() => {
        autonaStore.dispatch(websocketInfoSlice.actions.setStatus("connected"));
        autonaStore.dispatch(autonaPlayersSlice.actions.changed());
    });
    expect(asks).toEqual([]);

    fireEvent.focus(nameField("2"));
    expect(asks).toEqual(["playerdb"]);
    act(() => {
        autonaStore.dispatch(websocketInfoSlice.actions.setStatus("initial"));
    });
});

test("a roster pick can show English and clear fields left by a previous caster", async () => {
    profiles = [{...PROFILE, preferred: "en", twitter: "", team: "", icon: ""}];
    setState(lineup({2: {twitter: "old", team: "old", icon: "mic"}}));
    await renderPage();
    const field = nameField("2");
    fireEvent.focus(field);
    fireEvent.change(field, {target: {value: "オム"}});
    fireEvent.keyDown(field, {key: "ArrowDown"});
    fireEvent.keyDown(field, {key: "Enter"});
    await settle(STATE_FIELD_DEBOUNCE_MS * 2);
    expect(field).toHaveValue("Omunao");
    expect(writes("PATCH", "/api/v1/commentary/2")).toEqual([{
        name: "Omunao", team: "", twitter: "", role: "実況", icon: "", note: "Guest",
    }]);
});

test("typing a matching name without picking keeps the other fields and roster untouched", async () => {
    profiles = [PROFILE];
    await renderPage();
    const field = nameField("3");
    fireEvent.focus(field);
    fireEvent.change(field, {target: {value: "Omunao"}});
    fireEvent.blur(field);
    await settle(STATE_FIELD_DEBOUNCE_MS * 2);
    expect(writes("PATCH", "/api/v1/commentary/3")).toEqual([{name: "Omunao"}]);
    expect(writes("PUT", ROSTER)).toEqual([]);
});

test("copy a slot into a new draft and keep the draft on a failed save", async () => {
    setState(lineup({1: {name: "オムナオ", role: "実況", team: "Club", icon: "mic",
        twitter: "omu", note: "Guest", display: 1}}));
    await renderPage();
    const button = (label) => screen.getByRole("button", {name: i18n.t(label)});
    fireEvent.click(button("commentary_roster"));
    fireEvent.click(button("commentary_roster_add"));
    const dialog = within(screen.getByRole("dialog"));
    fireEvent.mouseDown(dialog.getByRole("combobox", {name: i18n.t("commentary_roster_copy")}));
    fireEvent.click(screen.getByRole("option", {name: /オムナオ/}));
    await settle(400);
    const name = dialog.getByRole("textbox", {name: i18n.t("commentary_name_en")});
    fireEvent.change(name, {target: {value: "Omunao"}});
    writeStatus = 500;
    fireEvent.click(button("commentary_roster_save"));
    await settle();
    expect(writes("PUT", ROSTER)).toEqual([{
        nameJa: "オムナオ", nameEn: "Omunao", preferred: "ja",
        team: "Club", role: "実況", twitter: "omu", icon: "mic", note: "Guest",
    }]);
    expect(dialog.getByRole("alert")).toHaveTextContent(i18n.t("commentary_roster_failed"));
    expect(name).toHaveValue("Omunao");
    fireEvent.click(button("commentary_roster_cancel"));
    expect(dialog.getByText(i18n.t("commentary_roster_empty"))).toBeVisible();
    expect(writes("PATCH", "/api/v1/commentary/1")).toEqual([]);
});

test("the name field offers the player DB on focus", async () => {
    loadPlayerDb();
    await renderPage();

    fireEvent.focus(nameField("1"));

    expect(screen.getByRole("option", {name: "AB | Taro"})).toBeInTheDocument();
    expect(screen.getByRole("option", {name: "Hanako"})).toBeInTheDocument();
});

test("candidates that arrive render no card again, and show in an open list", async () => {
    await renderPage();
    const translate = jest.spyOn(i18n, "t");
    loadPlayerDb();
    // Each card names its slot as it renders, each name field its label.
    const drawn = translate.mock.calls.filter(
        ([key]) => key === "commentary_slot" || key === "commentary_name");
    translate.mockRestore();
    expect(drawn).toEqual([]);

    act(() => {
        autonaStore.dispatch(autonaPlayersSlice.actions.overwrite({}));
    });
    fireEvent.focus(nameField("1"));
    fireEvent.keyDown(nameField("1"), {key: "ArrowDown"});
    expect(screen.queryByRole("option", {name: "Hanako"})).toBeNull();
    loadPlayerDb();
    expect(screen.getByRole("option", {name: "Hanako"})).toBeInTheDocument();
});

test("the icon list has every icon once opened, and the chosen one shows closed", async () => {
    setState(lineup({2: {icon: "test-icon"}}));
    const translate = jest.spyOn(i18n, "t");
    await renderPage();
    const named = translate.mock.calls.map(([key]) => key);
    translate.mockRestore();
    // Closed, no row but the chosen one is made.
    expect(named).toContain("commentary_icon_test-icon");
    expect(named).not.toContain("commentary_icon_mic");
    const icon = within(card("2")).getByRole("combobox", {
        name: new RegExp(i18n.t("commentary_icon")), hidden: true,
    });
    expect(icon).toHaveTextContent("Test icon");

    fireEvent.mouseDown(icon);
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
        i18n.t("commentary_icon_none"), i18n.t("commentary_icon_mic"), "Test icon"]);
    fireEvent.click(screen.getByRole("option", {name: i18n.t("commentary_icon_mic")}));
    await settle();
    expect(writes("PATCH", "/api/v1/commentary/2")).toEqual([{icon: "mic"}]);
});

test("a player picked from the DB fills the caster and shows the tag", async () => {
    loadPlayerDb();
    await renderPage();
    const field = nameField("1");

    fireEvent.focus(field);
    fireEvent.change(field, {target: {value: "Ta"}});
    fireEvent.click(await screen.findByRole("option", {name: "AB | Taro"}));
    expect(nameField("1")).toHaveValue("Taro");
    await settle(STATE_FIELD_DEBOUNCE_MS * 2);

    expect(writes("POST", "/api/v1/commentary/1/player")).toEqual([
        expect.objectContaining({gamerTag: "Taro", prefix: "AB", twitter: "taro"}),
    ]);
    // The typed "Ta" is replaced by the pick, not sent.
    expect(writes("PATCH", "/api/v1/commentary/1")).toEqual([]);
});

test("Enter takes a candidate the keyboard moved to, not one the mouse is over", async () => {
    loadPlayerDb();
    await renderPage();
    const field = nameField("1");

    fireEvent.focus(field);
    fireEvent.change(field, {target: {value: "Ta"}});
    // The mouse passing over a candidate highlights it; Enter does not take it.
    fireEvent.mouseMove(await screen.findByRole("option", {name: "AB | Taro"}));
    fireEvent.keyDown(field, {key: "Enter"});
    await settle(STATE_FIELD_DEBOUNCE_MS * 2);

    expect(writes("POST", "/api/v1/commentary/1/player")).toEqual([]);
    expect(nameField("1")).toHaveValue("Ta");
    // The typed text is sent as typed, as without the popup.
    expect(writes("PATCH", "/api/v1/commentary/1")).toEqual([{name: "Ta"}]);

    // Moved to with the keyboard, it is. (The first ArrowDown opens the
    // list again: Enter closed it.)
    fireEvent.keyDown(field, {key: "ArrowDown"});
    fireEvent.keyDown(field, {key: "ArrowDown"});
    const option = await screen.findByRole("option", {name: "AB | Taro"});
    expect(field.getAttribute("aria-activedescendant")).toBe(option.id);
    fireEvent.keyDown(field, {key: "Enter"});
    await settle(STATE_FIELD_DEBOUNCE_MS * 2);

    expect(writes("POST", "/api/v1/commentary/1/player")).toEqual([
        expect.objectContaining({gamerTag: "Taro", prefix: "AB"}),
    ]);
    expect(nameField("1")).toHaveValue("Taro");
});

function obsUrl() {
    return screen.getByRole("textbox", {name: i18n.t("commentary_obs_url")});
}

function preview() {
    return screen.getByTitle(i18n.t("commentary_preview"));
}

test("the selected design is previewed and its URL is the one to copy", async () => {
    await renderPage();

    expect(obsUrl().value).toMatch(
        /^http:\/\/127\.0\.0\.1:\d+\/layout\/commentators\/index\.html$/);
    expect(preview()).toHaveAttribute(
        "src", expect.stringMatching(/\/layout\/commentators\/index\.html$/));
});

test("a design picked is saved and then previewed", async () => {
    await renderPage();

    fireEvent.mouseDown(screen.getByRole("combobox", {name: i18n.t("commentary_design")}));
    fireEvent.click(screen.getByRole("option", {name: "Custom"}));
    await settle();

    expect(writes("PUT", "/api/v1/layouts/selected/commentary")).toEqual([
        {id: "custom/casters"},
    ]);
    expect(obsUrl().value).toMatch(/\/layout\/custom\/casters\/index\.html$/);
    expect(preview()).toHaveAttribute(
        "src", expect.stringMatching(/\/layout\/custom\/casters\/index\.html$/));
});

test("choosing the design shown saves it: it may be a fallback", async () => {
    // A pick of the value it holds is nothing to the select.
    await renderPage();

    const select = screen.getByRole("combobox", {name: i18n.t("commentary_design")});
    const shown = select.textContent;
    fireEvent.mouseDown(select);
    fireEvent.click(screen.getByRole("option", {name: shown}));
    await settle();

    expect(writes("PUT", "/api/v1/layouts/selected/commentary")).toEqual([
        {id: "commentators"},
    ]);
});

test("matching the tournament writes its colours to the commentary's", async () => {
    setState(lineup(), {
        tournamentInfo: {themeColor: "#112233", accentColor: "#445566"},
    });
    await renderPage();

    fireEvent.click(screen.getByRole("button", {
        name: i18n.t("commentary_color_match_tournament"),
    }));
    await settle();

    expect(writes("PATCH", "/api/v1/colors/commentary")).toEqual([
        {theme: "#112233", accent: "#445566"},
    ]);
});

test("matching the tournament waits for the tournament's colours", async () => {
    await renderPage();  // a state without them: not arrived yet

    expect(screen.getByRole("button", {
        name: i18n.t("commentary_color_match_tournament"),
    })).toBeDisabled();
});

test("the colours show the commentary's own, else the tournament's", async () => {
    setState(lineup(), {
        tournamentInfo: {themeColor: "#112233", accentColor: "#445566"},
        colors: {commentary: {themeColor: "#abcdef"}},
    });
    await renderPage();

    expect(screen.getByLabelText(i18n.t("commentary_color_theme")))
        .toHaveValue("#abcdef");
    expect(screen.getByLabelText(i18n.t("commentary_color_accent")))
        .toHaveValue("#445566");
});

test("the folders the catalog could not list show under the designs, and the reload reads them again", async () => {
    unlisted = [{folder: "commentators_broken", kind: "commentary",
                 reason: "no_entry", detail: "index.html"}];
    await renderPage();
    const title = i18n.t("layout_unlisted_title");
    expect(screen.getByRole("region", {name: title})).toHaveTextContent(
        "layout/commentators_broken/");

    unlisted = [];
    // Its settings.json now declares the contract: the shown design follows.
    listedContract = 1;
    const reads = global.fetch.mock.calls.filter(([url]) =>
        url.endsWith("/api/v1/layouts?kind=commentary")).length;
    fireEvent.click(screen.getByRole("button", {name: i18n.t("layout_reload")}));
    await settle();

    expect(global.fetch.mock.calls.filter(([url]) =>
        url.endsWith("/api/v1/layouts?kind=commentary")).length).toBe(reads + 1);
    expect(screen.queryByRole("region", {name: title})).toBeNull();
    expect(screen.getByRole("combobox", {name: i18n.t("layout_sample")}))
        .toBeInTheDocument();
});
