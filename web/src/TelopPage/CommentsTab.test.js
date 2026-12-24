import React from "react";
import {act, cleanup, fireEvent, render, screen, within} from "@testing-library/react";
import {Provider} from "react-redux";
import i18n from "../i18n/config";
import {autonaStore} from "../redux/store";
import {autonaStateSlice} from "../redux/autonaState";
import {PanelShellContext} from "../PanelShell/context";
import TelopPage from "./index";

// The Telop page's YouTube comments: what each button sends, when the comments
// are read, the list following the new ones or staying put, what a pause looks
// like, the API key's field.

jest.setTimeout(20000);

const STYLE = {position: "bottom-center", size: "medium", animation: "slide",
               backgroundColor: "#1a2440", accentColor: "#e8b923", textColor: "#ffffff"};
const HIDDEN = {visible: false, id: "", text: "", subText: "", seconds: 0, shownAt: 0,
                listRevision: 0, source: "", style: STYLE, commentStyle: STYLE};
const VIDEO = "abcdefghijk";
const ROW = 50;     // px, each row's height below
const BOX = 200;    // and the list's

const comment = (id, more = {}) => ({
    id, videoId: VIDEO, author: `by ${id}`, text: `text ${id}`,
    publishedAt: "2026-12-24T10:00:00Z", afterPause: false, ...more});
const many = (from, count) => Array.from({length: count},
                                         (_, index) => comment(`c${from + index}`));

let data;
let writes;
let reads;
let refuse;  // {"METHOD /path": [status, code]}
let hold;    // while set, that write is never answered

function answer(status, body) {
    const text = JSON.stringify(body);
    return {ok: status < 300, status, json: async () => JSON.parse(text), text: async () => text};
}

async function settle(ms = 0) {
    await act(async () => {
        jest.advanceTimersByTime(ms);
        for (let i = 0; i < 20; i++) {
            await Promise.resolve();
        }
    });
}

const tab = (key) => screen.getByRole("tab", {name: i18n.t(key)});
const card = (key) => within(screen.getByRole("region", {name: i18n.t(key)}));
const list = () => card("telop_comments_list_title");
const button = (scope, key, text) => scope.getByRole(
    "button", {name: text ? `${i18n.t(key)}: ${text}` : i18n.t(key)});
const press = async (element) => {
    fireEvent.click(element);
    await settle();
};
// The lists as they are now, at the next read.
async function change(next) {
    data = {...data, ...next, version: data.version + 1};
    await settle(2000);
}

async function renderComments() {
    render(
        <Provider store={autonaStore}>
            <PanelShellContext.Provider value={{panel: "telop", desktop: false, language: "en"}}>
                <TelopPage/>
            </PanelShellContext.Provider>
        </Provider>,
    );
    await settle();
    await press(tab("telop_tab_comments"));
}

beforeEach(() => {
    jest.useFakeTimers();
    data = {version: 5, status: "running", code: "", retrying: false, gap: false,
            video: {id: VIDEO, title: "Finals"}, keySet: true, keySupported: true,
            settings: {hours: 8, seconds: 10, style: {
                same: true, position: "bottom-center", backgroundColor: "#1a2440",
                accentColor: "#e8b923", textColor: "#ffffff"}},
            interval: 16, usedUnits: 1231, older: false,
            candidates: [comment("k")], comments: [comment("a"), comment("b")]};
    writes = [];
    reads = [];
    refuse = {};
    hold = "";
    if (typeof AbortSignal.timeout !== "function") {
        AbortSignal.timeout = () => undefined;
    }
    global.fetch = jest.fn(async (url, init) => {
        const method = init?.method ?? "GET";
        const {pathname, search} = new URL(url);
        const path = pathname.replace("/api/v1/", "");
        if (method !== "GET") {
            writes.push([method, path, JSON.parse(init.body)]);
        }
        if (path === hold) {
            await new Promise(() => undefined);
        }
        const refused = refuse[`${method} ${path}`];
        if (refused) {
            return answer(refused[0], {ok: false, error: {code: refused[1], message: "no"}});
        }
        if (path === "telop") {
            return answer(200, {ok: true, data: {items: [], style: STYLE, current: HIDDEN,
                                                 onAir: false, now: Date.now()}});
        }
        if (path === "telop/comments") {
            reads.push(search);
            const {comments, candidates, ...status} = data;
            const same = search === `?version=${data.version}`;
            return answer(200, {ok: true, data: same ? {...status, changed: false}
                : {...data, changed: true}});
        }
        const {comments, candidates, ...status} = data;
        return answer(200, {ok: true, data: path.startsWith("telop/comments") ? status : HIDDEN});
    });
    act(() => {
        autonaStore.dispatch(autonaStateSlice.actions.overwrite({
            state: {telop: HIDDEN}, revision: 1}));
    });
});

afterEach(() => {
    cleanup();
    jest.restoreAllMocks();
    jest.useRealTimers();
    delete global.fetch;
    delete document.visibilityState;
});

test("each comment's and candidate's buttons send what they say", async () => {
    await renderComments();
    await press(button(list(), "telop_comments_add", "text a"));
    await press(button(list(), "telop_comments_show_named", "text a"));
    await press(button(list(), "telop_comments_show_unnamed", "text b"));
    const candidates = card("telop_comments_candidates_title");
    await press(button(candidates, "telop_comments_show_named", "text k"));
    await press(button(candidates, "telop_comments_show_unnamed", "text k"));
    await press(button(candidates, "telop_comments_remove", "text k"));

    expect(writes).toEqual([
        ["POST", "telop/comments/candidates", {id: "a"}],
        ["POST", "telop/comments:show", {id: "a", withAuthor: true}],
        ["POST", "telop/comments:show", {id: "b", withAuthor: false}],
        ["POST", "telop/comments:show", {id: "k", withAuthor: true}],
        ["POST", "telop/comments:show", {id: "k", withAuthor: false}],
        ["POST", "telop/comments/candidates:delete", {id: "k"}]]);
});

test("nothing is shown but by a press, whatever arrives", async () => {
    await renderComments();
    await change({comments: many(0, 20)});
    await settle(60000);
    expect(writes).toEqual([]);
});

test("the comments are read only while their tab shows, the lists when changed", async () => {
    await renderComments();
    expect(reads).toEqual([""]);
    await settle(2000);
    expect(reads).toEqual(["", "?version=5"]);
    expect(list().getByText("text a")).toBeInTheDocument();

    await press(tab("telop_title"));
    await settle(10000);
    expect(reads).toHaveLength(2);

    await press(tab("telop_tab_comments"));
    expect(reads).toHaveLength(3);
    Object.defineProperty(document, "visibilityState", {value: "hidden", configurable: true});
    act(() => {
        document.dispatchEvent(new Event("visibilitychange"));
    });
    await settle(10000);
    expect(reads).toHaveLength(3);
});

test("what is typed in one tab is there after the other", async () => {
    await renderComments();
    await press(tab("telop_title"));
    const field = () => card("telop_compose_title").getByLabelText(i18n.t("telop_text"));
    fireEvent.change(field(), {target: {value: "Half typed"}});
    await press(tab("telop_tab_comments"));
    expect(screen.queryByRole("region", {name: i18n.t("telop_compose_title")})).toBeNull();
    await press(tab("telop_title"));
    expect(field().value).toBe("Half typed");
});

test("the reading is started, paused, resumed and stopped", async () => {
    data = {...data, status: "idle", video: {id: "", title: ""}};
    await renderComments();
    const reading = () => card("telop_comments_reading_title");
    const url = () => reading().getByLabelText(i18n.t("telop_comments_url"));
    expect(button(reading(), "telop_comments_start")).toBeDisabled();
    fireEvent.change(url(), {target: {value: "https://youtu.be/x"}});

    refuse["POST telop/comments:start"] = [400, "INVALID_ARGUMENT"];
    jest.spyOn(console, "error").mockImplementation(() => undefined);
    await press(button(reading(), "telop_comments_start"));
    expect(reading().getByText(i18n.t("telop_comments_url_invalid"))).toBeInTheDocument();
    expect(url().value).toBe("https://youtu.be/x");

    refuse = {};
    data = {...data, status: "running", video: {id: VIDEO, title: "Finals"}};
    await press(button(reading(), "telop_comments_start"));
    expect(url().value).toBe(`https://www.youtube.com/watch?v=${VIDEO}`);
    data = {...data, status: "paused"};
    await press(button(reading(), "telop_comments_pause"));
    await press(button(reading(), "telop_comments_resume"));
    data = {...data, status: "idle"};
    await press(button(reading(), "telop_comments_stop"));
    expect(writes.map(([, path]) => path)).toEqual([
        "telop/comments:start", "telop/comments:start", "telop/comments:pause",
        "telop/comments:resume", "telop/comments:stop"]);
    expect(writes[0][2]).toEqual({url: "https://youtu.be/x"});
});

test("a pause stands out, and what was written meanwhile is set apart", async () => {
    data = {...data, status: "paused"};
    await renderComments();
    const reading = card("telop_comments_reading_title");
    expect(reading.getByRole("alert")).toHaveClass("MuiAlert-filledWarning");
    expect(reading.getByText(i18n.t("telop_comments_status_paused"))).toBeInTheDocument();
    expect(reading.getByText(i18n.t("telop_comments_usage",
                                    {seconds: 16, used: "1,231", quota: "10,000"})))
        .toBeInTheDocument();

    await change({status: "running", gap: true, comments: [
        comment("a"), comment("p", {afterPause: true}), comment("q", {afterPause: true}),
        comment("z")]});
    expect(reading.getByText(i18n.t("telop_comments_gap"))).toBeInTheDocument();
    const rows = Array.from(document.querySelectorAll(
        "[data-testid=comment-box]")).pop().querySelectorAll("li");
    expect(Array.from(rows).map((row) => row.dataset.id ?? row.textContent)).toEqual(
        ["a", i18n.t("telop_comments_while_paused"), "p", "q", "z"]);
});

test.each([["error", "quota", false, "telop_comments_error_quota"],
           ["running", "network", true, "telop_comments_retrying"],
           ["ended", "", false, "telop_comments_status_ended"]])(
    "%s %s is said", async (status, code, retrying, key) => {
        data = {...data, status, code, retrying};
        await renderComments();
        expect(card("telop_comments_reading_title").getByText(i18n.t(key))).toBeInTheDocument();
    });

test("the stream is linked by YouTube's name, a candidate's its own", async () => {
    data.candidates = [comment("k", {videoId: "ABCDEFGHIJK"})];
    await renderComments();
    const links = (scope) => scope.getAllByRole("link", {name: "YouTube"}).map(({href}) => href);
    const url = (id) => `https://www.youtube.com/watch?v=${id}`;
    expect(links(list())).toEqual([url(VIDEO), url(VIDEO), url(VIDEO)]);
    expect(links(card("telop_comments_candidates_title"))).toEqual([
        url(VIDEO), url("ABCDEFGHIJK")]);
});

test("taking down does not wait for the lists' writes", async () => {
    await renderComments();
    hold = "telop/comments/candidates";
    await press(button(list(), "telop_comments_add", "text a"));
    await press(button(card("telop_on_air_title"), "telop_hide"));
    expect(writes.map(([, path]) => path)).toEqual(["telop/comments/candidates", "telop:hide"]);
});

test("a comment gone meanwhile is said", async () => {
    refuse["POST telop/comments:show"] = [404, "NOT_FOUND"];
    jest.spyOn(console, "error").mockImplementation(() => undefined);
    await renderComments();
    await press(button(list(), "telop_comments_show_named", "text a"));
    expect(screen.getByText(i18n.t("telop_comments_gone"))).toBeInTheDocument();
});

// ── the list's place ──

// jsdom lays nothing out: rows of ROW px in a box of BOX px.
function layOut() {
    const rows = (element) => Array.from(element.querySelectorAll("li"));
    const define = (name, get) => jest.spyOn(HTMLElement.prototype, name, "get")
        .mockImplementation(get);
    define("clientHeight", () => BOX);
    define("offsetHeight", () => ROW);
    define("offsetTop", function offsetTop() {
        const box = this.closest("[data-testid=comment-box]");
        return box ? rows(box).indexOf(this) * ROW : 0;
    });
    jest.spyOn(Element.prototype, "scrollHeight", "get").mockImplementation(function height() {
        return Math.max(BOX, rows(this).length * ROW);
    });
    jest.spyOn(Element.prototype, "clientHeight", "get").mockImplementation(() => BOX);
}

const listBox = () => screen.getAllByTestId("comment-box")[1];
const latest = (scope = list()) => scope.queryByRole(
    "button", {name: new RegExp(`^${i18n.t("telop_comments_latest")}`)});
const says = (added) => i18n.t("telop_comments_latest_new", {added});
const ids = (box) => Array.from(box.querySelectorAll("[data-id]"), (row) => row.dataset.id);
const drawn = () => ids(listBox());
// Where a row is on the screen, from the box's top.
const place = (id) => listBox().querySelector(`[data-id=${id}]`).offsetTop - listBox().scrollTop;
const scrollTo = (top) => {
    listBox().scrollTop = top;
    fireEvent.scroll(listBox());
};

test("at the bottom the list follows, scrolled back it stays", async () => {
    layOut();
    data.comments = many(0, 10);
    await renderComments();
    expect(listBox().scrollTop).toBe(300);
    fireEvent.scroll(listBox());    // the event of its own move
    expect(latest()).toBeNull();
    await change({comments: many(0, 12)});
    expect(listBox().scrollTop).toBe(400);

    scrollTo(100);
    expect(latest()).toHaveTextContent(i18n.t("telop_comments_latest"));
    // New ones below; every row in view dropped above.
    await change({comments: many(8, 20), older: true});
    expect(listBox().scrollTop).toBe(100);
    expect(drawn()).toEqual(many(0, 12).map(({id}) => id));
    expect(latest()).toHaveTextContent(says(16));
    // Pushed out by newer ones is not deleted.
    expect(list().queryByText(i18n.t("telop_comments_deleted"))).toBeNull();

    await press(latest());
    expect(drawn()).toHaveLength(20);
    expect(listBox().scrollTop).toBe(21 * ROW - BOX);   // the note's row too
    expect(latest()).toBeNull();
    await change({comments: many(9, 20), older: true});
    expect(drawn().pop()).toBe("c28");
});

test("scrolled back to the bottom it takes in what waited", async () => {
    layOut();
    data.comments = many(0, 10);
    await renderComments();
    scrollTo(0);
    await change({comments: many(0, 12)});
    expect(drawn()).toHaveLength(10);
    scrollTo(300);
    expect(drawn()).toHaveLength(12);
    expect(listBox().scrollTop).toBe(400);
});

test.each([["a full list", many(0, 300), many(5, 300), true, 5],
           ["a short list", many(0, 3), many(0, 4), false, 1],
           ["all of the rows replaced", many(0, 10), many(500, 10), true, 10]])(
    "no row moves under the pointer: %s", async (_name, from, to, older, added) => {
        layOut();
        data = {...data, comments: from, older};
        await renderComments();
        const before = [drawn(), listBox().scrollTop];
        fireEvent.pointerEnter(listBox());
        await change({comments: to});
        expect([drawn(), listBox().scrollTop]).toEqual(before);
        expect(latest()).toHaveTextContent(says(added));

        // Let go, it follows again.
        fireEvent.pointerLeave(listBox());
        await settle();
        expect(drawn()).toEqual(to.map(({id}) => id));
        expect(latest()).toBeNull();
    });

test("a touch holds the rows for a second after the finger is up", async () => {
    layOut();
    data.comments = many(0, 10);
    await renderComments();
    fireEvent.touchStart(listBox(), {touches: [{}]});
    await change({comments: many(0, 11)});
    fireEvent.touchEnd(listBox(), {touches: []});
    await settle(900);
    expect(drawn()).toHaveLength(10);
    // Touched again: a second from there.
    fireEvent.touchStart(listBox(), {touches: [{}]});
    fireEvent.touchEnd(listBox(), {touches: []});
    await settle(900);
    expect(drawn()).toHaveLength(10);
    await settle(100);
    expect(drawn()).toHaveLength(11);
});

test("one deleted while the rows are held says so in its place", async () => {
    layOut();
    data.comments = many(0, 5);
    await renderComments();
    fireEvent.pointerEnter(listBox());
    await change({comments: many(0, 5).filter(({id}) => id !== "c2")});
    expect(drawn()).toHaveLength(5);
    const row = within(listBox().querySelector("[data-id=c2]"));
    expect(row.getByText(i18n.t("telop_comments_deleted"))).toBeVisible();
    // Its words keep their height, unseen.
    expect(row.getByText("text c2")).not.toBeVisible();
    for (const each of row.getAllByRole("button")) {
        expect(each).toBeDisabled();
    }
    expect(list().getAllByText(i18n.t("telop_comments_deleted"))).toHaveLength(1);

    fireEvent.pointerLeave(listBox());
    await settle();
    expect(drawn()).toEqual(["c0", "c1", "c3", "c4"]);
});

test("a double click deletes one candidate, not the next as well", async () => {
    layOut();
    data.candidates = [comment("k"), comment("l"), comment("m")];
    await renderComments();
    const box = screen.getAllByTestId("comment-box")[0];
    const remove = () => button(card("telop_comments_candidates_title"),
                                "telop_comments_remove", "text k");
    fireEvent.pointerEnter(box);
    fireEvent.click(remove(), {detail: 1});
    fireEvent.click(remove(), {detail: 2});
    await settle();
    // Deleted here, or in another window: its row is there until let go.
    await change({candidates: [comment("l"), comment("m")]});
    expect(ids(box)).toEqual(["k", "l", "m"]);
    expect(remove()).toBeDisabled();
    expect(writes).toEqual([["POST", "telop/comments/candidates:delete", {id: "k"}]]);
    fireEvent.pointerLeave(box);
    await settle();
    expect(ids(box)).toEqual(["l", "m"]);
});

test("a press just after the rows moved is not taken", async () => {
    layOut();
    data.comments = many(0, 10);
    data.candidates = [comment("k"), comment("l")];
    await renderComments();
    await settle(400);
    await change({comments: many(1, 10), candidates: [comment("l")]});
    const all = () => [
        button(list(), "telop_comments_add", "text c10"),
        button(list(), "telop_comments_show_named", "text c10"),
        button(card("telop_comments_candidates_title"), "telop_comments_show_unnamed", "text l"),
        button(card("telop_comments_candidates_title"), "telop_comments_remove", "text l")];
    await settle(300);
    for (const each of all()) {
        await press(each);
    }
    expect(writes).toEqual([]);

    // Pressed early, let go late.
    fireEvent.pointerDown(all()[1]);
    await settle(200);
    await press(all()[1]);
    expect(writes).toEqual([]);

    fireEvent.pointerDown(all()[1]);
    await press(all()[1]);
    expect(writes).toEqual([["POST", "telop/comments:show", {id: "c10", withAuthor: true}]]);
});

test("the same rows read again do not stop a press", async () => {
    layOut();
    data.comments = many(0, 10);
    await renderComments();
    await settle(400);
    await change({comments: many(0, 10)});
    await press(button(list(), "telop_comments_show_named", "text c9"));
    expect(writes).toHaveLength(1);
});

test("the list says that there are older ones", async () => {
    await renderComments();
    expect(list().queryByText(i18n.t("telop_comments_older"))).toBeNull();
    await change({older: true});
    expect(listBox().querySelector("li")).toHaveTextContent(i18n.t("telop_comments_older"));
});

// ── the settings, the key ──

test.each(["blur", "Enter"])("a number is sent once it is done, by %s", async (by) => {
    await renderComments();
    const settings = card("telop_comments_settings_title");
    const done = (field) => {
        if (by === "Enter") {
            fireEvent.keyDown(field, {key: "Enter"});
        }
        fireEvent.blur(field);
    };
    const hours = settings.getByLabelText(i18n.t("telop_comments_hours"));
    const seconds = settings.getByLabelText(i18n.t("telop_comments_seconds"));
    fireEvent.change(hours, {target: {value: "1"}});
    await settle(5000);
    fireEvent.change(hours, {target: {value: "12"}});
    fireEvent.change(seconds, {target: {value: "3"}});
    await settle(5000);
    expect(writes).toEqual([]);
    data.settings = {...data.settings, hours: 12};
    done(hours);
    expect(hours.value).toBe("12");
    await settle();
    expect(hours.value).toBe("12");
    fireEvent.change(seconds, {target: {value: "30"}});
    data.settings = {...data.settings, seconds: 30};
    done(seconds);
    await settle();
    expect(writes.map(([, , body]) => body)).toEqual([{hours: 12}, {seconds: 30}]);

    // What cannot be is not sent, and the saved one shows again.
    fireEvent.change(hours, {target: {value: "25"}});
    done(hours);
    await settle();
    expect(hours.value).toBe("12");
    expect(writes).toHaveLength(2);
});

test("the settings are sent as they are changed", async () => {
    await renderComments();
    const settings = card("telop_comments_settings_title");
    const hours = settings.getByLabelText(i18n.t("telop_comments_hours"));
    fireEvent.focus(hours);
    fireEvent.change(hours, {target: {value: "25"}});
    fireEvent.change(hours, {target: {value: "12.5"}});
    expect(settings.getByText(i18n.t("telop_comments_hours_interval", {seconds: 25})))
        .toBeInTheDocument();
    fireEvent.blur(hours);
    await settle();

    const choose = async (key, option) => {
        fireEvent.mouseDown(settings.getByLabelText(i18n.t(key)));
        await press(screen.getByRole("option", {name: i18n.t(option)}));
    };
    await choose("telop_comments_ends", "telop_comments_ends_manual");
    data.settings = {...data.settings, style: {...data.settings.style, same: false}};
    await choose("telop_comments_look", "telop_comments_look_own");
    await choose("telop_position", "telop_position_top_left");

    expect(writes).toEqual([
        ["PATCH", "telop/comments/settings", {hours: 12.5}],
        ["PATCH", "telop/comments/settings", {seconds: 0}],
        ["PATCH", "telop/comments/settings", {style: {same: false}}],
        ["PATCH", "telop/comments/settings", {style: {position: "top-left"}}]]);
});

test("without a key the page starts with how to get one", async () => {
    data = {...data, keySet: false, status: "idle", comments: [], candidates: [],
            video: {id: "", title: ""}};
    await renderComments();
    expect(screen.queryByRole("region", {name: i18n.t("telop_comments_list_title")})).toBeNull();
    const key = card("telop_comments_key_title");
    const field = key.getByLabelText(i18n.t("telop_comments_key"));
    expect(field).toHaveAttribute("type", "password");
    expect(field).toHaveAttribute("autocomplete", "off");
    expect(button(key, "telop_comments_key_save")).toBeDisabled();

    fireEvent.change(field, {target: {value: " SECRET "}});
    data = {...data, keySet: true};
    fireEvent.click(button(key, "telop_comments_key_save"));
    expect(field.value).toBe("");
    await settle();
    expect(writes).toEqual([["PUT", "telop/comments/key", {key: "SECRET"}]]);

    // Registered: its place is among the settings, with the way to delete it.
    expect(screen.getByRole("region", {name: i18n.t("telop_comments_list_title")}))
        .toBeInTheDocument();
    await press(button(card("telop_comments_settings_title"), "telop_comments_key_delete"));
    expect(writes[1].slice(0, 2)).toEqual(["DELETE", "telop/comments/key"]);
});

test("off Windows it says that no key can be saved", async () => {
    data = {...data, keySet: false, keySupported: false, status: "idle", comments: [],
            candidates: []};
    await renderComments();
    expect(screen.getByText(i18n.t("telop_comments_key_unsupported"))).toBeInTheDocument();
    expect(screen.queryByLabelText(i18n.t("telop_comments_key"))).toBeNull();
});
