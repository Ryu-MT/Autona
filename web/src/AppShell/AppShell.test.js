import React from "react";
import fs from "fs";
import path from "path";
import {act, fireEvent, render, screen, waitFor, within} from "@testing-library/react";
import {Provider} from "react-redux";
import {BrowserRouter, Route, Routes} from "react-router-dom";
import i18n from "../i18n/config";
import {autonaStore} from "../redux/store";
import {autonaStateSlice} from "../redux/autonaState";
import {
    SHELL_ANSWER_TIMEOUT_MS,
    installPanelShellApi,
    loadShellSession,
    receiveShellResult,
    receiveShellState,
} from "../PanelShell/hostApi";
import AppShell from "./index";
import {MENU_PAGES, NAV_SECTIONS} from "./navTable";
import {BUSINESS_INQUIRY_EMAIL, BUSINESS_INQUIRY_URL, DISCORD_URL} from "./externalLinks";
import {setPluginSelection} from "../PluginsPage/pluginSelection";

// The AppShell (ADR-005 S-final SF-5a-3): /web/app/:panel, the panel's page
// inside the Qt main window's frame -- the navigation, the header (the
// collapse button; the tournament, game, modded content and battle format
// are the Setup page's) and the footer (Help & Settings, what the app is busy
// with), all through /api/v1 and the shell requests.

jest.setTimeout(20000);

jest.mock("../ScoreboardPage/websocketInit", () => jest.fn());

// Plain functions, not jest.fn: restoreAllMocks would reset their bodies.
jest.mock("../websocketConnection", () => {
    const handlers = {};
    const socket = {
        connected: false,
        emit: () => {},
        on: (name, fn) => {
            (handlers[name] = handlers[name] || new Set()).add(fn);
        },
        off: (name, fn) => {
            handlers[name]?.delete(fn);
        },
        __handlers: handlers,
    };
    return {__esModule: true, default: {instance: () => socket}};
});

// Every panel a probe: the shell's own parts are what is tested here. No
// JSX in a jest.mock factory.
jest.mock("../PanelShell/registry", () => {
    const h = jest.requireActual("react").createElement;
    const actual = jest.requireActual("../PanelShell/registry");
    const {usePanelShell} = jest.requireActual("../PanelShell/context");
    const probe = (name) => function Probe() {
        const {panel, desktop} = usePanelShell();
        return h("p", null, `page ${name} (${panel}) desktop=${desktop}`);
    };
    const PANELS = Object.fromEntries(
        Object.keys(actual.PANELS).map((name) => [name, probe(name)]));
    return {
        PANELS,
        panelPage: (panel) => (
            Object.prototype.hasOwnProperty.call(PANELS, panel)
                ? PANELS[panel] : undefined),
    };
});

const socket = require("../websocketConnection").default.instance();

let server;
let revision = 0;

function answer(status, body) {
    const text = JSON.stringify(body);
    return {
        ok: status >= 200 && status < 300,
        status,
        json: async () => JSON.parse(text),
        text: async () => text,
    };
}

function ok(status, data) {
    return answer(status, {ok: true, data, revision: 1});
}

function refuse(status, code = "X") {
    return answer(status, {ok: false, error: {code, message: "no"}});
}

function freshServer() {
    return {
        session: refuse(403, "FORBIDDEN"),
        status: ok(200, {revision: 0, jobs: []}),
        plugins: ok(200, []),
        reveal: () => ok(200, undefined),
    };
}

function calls(method, pathname) {
    return global.fetch.mock.calls.filter(([url, init]) =>
        (init?.method ?? "GET") === method
        && new URL(url).pathname === pathname);
}

function setState(tournamentInfo = {}, game = {}) {
    revision += 1;
    act(() => {
        autonaStore.dispatch(autonaStateSlice.actions.overwrite({
            state: {
                tournamentInfo: {
                    tournamentName: "",
                    url: "",
                    load: {status: "idle", error: "", revision: 0},
                    ...tournamentInfo,
                },
                game,
            },
            revision,
        }));
    });
}

async function settle() {
    await act(async () => {
        for (let i = 0; i < 12; i++) {
            await Promise.resolve();
        }
    });
}

function emit(event, payload) {
    act(() => {
        socket.__handlers[event]?.forEach((fn) => fn(payload));
    });
}

async function renderAt(url) {
    window.history.replaceState(null, "", url);
    installPanelShellApi();
    const view = render(
        <Provider store={autonaStore}>
            <BrowserRouter>
                <Routes>
                    <Route path="/web/app/:panel" element={<AppShell/>}/>
                </Routes>
            </BrowserRouter>
        </Provider>,
    );
    await settle();
    return view;
}

function navButton(key) {
    return within(screen.getByRole("navigation", {name: i18n.t("app_navigation")}))
        .getByRole("button", {name: i18n.t(key)});
}

async function openMenu(testId) {
    fireEvent.click(screen.getByTestId(testId));
    await settle();
    return screen.getByRole("menu");
}

beforeEach(() => {
    setPluginSelection(null);
    server = freshServer();
    AbortSignal.timeout = () => undefined;
    global.fetch = jest.fn(async (url, init) => {
        const method = init?.method ?? "GET";
        const {pathname} = new URL(url);
        if (method === "GET") {
            switch (pathname) {
                case "/api/v1/shell-session":
                    return server.session;
                case "/api/v1/status":
                    return server.status;
                case "/api/v1/plugins":
                    return server.plugins;
                default:
                    return refuse(404, "NOT_FOUND");
            }
        }
        if (method === "POST" && pathname === "/api/v1/layouts/folder:reveal") {
            return server.reveal();
        }
        return refuse(404, "NOT_FOUND");
    });
    setState();
});

afterEach(async () => {
    delete global.fetch;
    delete window.matchMedia;
    jest.useRealTimers();
    jest.restoreAllMocks();
    await act(async () => {
        await i18n.changeLanguage("en");
    });
});

// ── the frame and the navigation ────────────────────────────────────────

test("the page named in the URL shows inside the frame", async () => {
    await renderAt("/web/app/setup?desktop=1&lng=en");

    expect(screen.getByText("page setup (setup) desktop=true")).toBeInTheDocument();
    expect(screen.getByTestId("app-sidebar")).toBeInTheDocument();
    expect(screen.getByTestId("app-help")).toBeInTheDocument();
    // The header names the tournament and the game (no controls: they are
    // the Setup page's).
    expect(screen.getByTestId("app-tournament")).toBeInTheDocument();
    expect(screen.queryByTestId("app-game")).not.toBeInTheDocument();
    expect(screen.getByRole("button", {name: i18n.t("app_hide_sidebar")}))
        .toBeInTheDocument();
});

test("the navigation is the Qt sidebar's: its headings (the Setup item has none) and items in order", async () => {
    await renderAt("/web/app/setup?lng=en");
    const nav = screen.getByRole("navigation", {name: i18n.t("app_navigation")});
    const lists = within(nav).getAllByRole("list");

    expect(lists.map((list) => list.getAttribute("aria-labelledby")))
        .toEqual(NAV_SECTIONS.map((section) => (
            section.heading ? `app-nav-${section.heading}` : null)));
    expect(NAV_SECTIONS[0].heading).toBeUndefined();
    lists.forEach((list, index) => {
        const section = NAV_SECTIONS[index];
        if (section.heading) {
            expect(document.getElementById(`app-nav-${section.heading}`))
                .toHaveTextContent(i18n.t(section.heading));
        }
        expect(within(list).getAllByRole("button").map((item) => item.textContent))
            .toEqual(section.items.map((item) => i18n.t(item.label)));
    });
    expect(NAV_SECTIONS.flatMap((section) => section.items.map((item) => item.panel)))
        .toEqual(["setup", "scoreboard", "board", "thumbnail",
                  "result", "top8", "commentary", "statsPreview", "effects", "stats",
                  "playerBrowser", "archive", "plugins"]);
});

test("the archive item shows without asking whether its worker is there", async () => {
    // Its page installs the worker (ADR-006 A7): the navigation asks nothing.
    await renderAt("/web/app/setup?lng=en");
    expect(navButton("app_archive")).toBeInTheDocument();
    expect(global.fetch.mock.calls.map(([url]) => new URL(url).pathname))
        .not.toContain("/api/v1/archive/status");
});

test("the page shown is the highlighted item", async () => {
    await renderAt("/web/app/scoreboard?lng=en");

    expect(navButton("app_scoreboard")).toHaveAttribute("aria-current", "page");
    expect(navButton("app_setup")).not.toHaveAttribute("aria-current");
});

test("the header names the tournament and the game, in two lines", async () => {
    setState({tournamentName: "  Autona Cup  "},
             {codename: "ssbu", name: "Super Smash Bros. Ultimate", selected: true});
    await renderAt("/web/app/top8?lng=en");

    const header = screen.getByTestId("app-tournament");
    expect(header).toHaveAccessibleName(i18n.t("app_open_setup"));
    expect(within(header).getByText("Autona Cup")).toHaveAttribute("title", "Autona Cup");
    expect(within(header).getByText("Super Smash Bros. Ultimate"))
        .toHaveAttribute("title", "Super Smash Bros. Ultimate");
    expect(header.textContent).toBe("Autona CupSuper Smash Bros. Ultimate");
});

test("the header says no tournament / no game when none is set or selected", async () => {
    await renderAt("/web/app/top8?lng=en");
    let header = screen.getByTestId("app-tournament");
    expect(header).toHaveTextContent(i18n.t("app_no_tournament"));
    expect(header).toHaveTextContent(i18n.t("app_no_game"));

    // Unset: the name stays in the state but `selected` is false.
    setState({tournamentName: "Cup"}, {codename: "sf6", name: "Street Fighter 6",
                                       selected: false});
    await settle();
    header = screen.getByTestId("app-tournament");
    expect(header).toHaveTextContent("Cup");
    expect(header).toHaveTextContent(i18n.t("app_no_game"));
    expect(header).not.toHaveTextContent("Street Fighter 6");
});

test("the header's text opens the Setup page, also while it shows", async () => {
    await renderAt("/web/app/top8?desktop=1&lng=en");

    fireEvent.click(screen.getByTestId("app-tournament"));
    await settle();
    expect(window.location.pathname).toBe("/web/app/setup");
    expect(window.location.search).toBe("?desktop=1&lng=en");
    expect(screen.getByText("page setup (setup) desktop=true")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("app-tournament"));
    await settle();
    expect(window.location.pathname).toBe("/web/app/setup");
});

test("the Setup item is the highlighted one on the Setup page", async () => {
    await renderAt("/web/app/setup?lng=en");

    expect(navButton("app_setup")).toHaveAttribute("aria-current", "page");
    expect(navButton("app_scoreboard")).not.toHaveAttribute("aria-current");
});

test("the Setup item opens the Setup page without a reload", async () => {
    await renderAt("/web/app/top8?desktop=1&lng=en");

    fireEvent.click(navButton("app_setup"));
    await settle();

    expect(window.location.pathname).toBe("/web/app/setup");
    expect(window.location.search).toBe("?desktop=1&lng=en");
    expect(screen.getByText("page setup (setup) desktop=true")).toBeInTheDocument();
    expect(navButton("app_setup")).toHaveAttribute("aria-current", "page");
});

test("an item moves to its page without a reload, keeping /web/app/ and the query", async () => {
    await renderAt("/web/app/setup?desktop=1&lng=en");
    const entries = window.history.length;

    fireEvent.click(navButton("app_scoreboard"));
    await settle();

    expect(window.location.pathname).toBe("/web/app/scoreboard");
    expect(window.location.search).toBe("?desktop=1&lng=en");
    expect(window.history.length).toBe(entries);
    expect(screen.getByText("page scoreboard (scoreboard) desktop=true"))
        .toBeInTheDocument();
    expect(navButton("app_scoreboard")).toHaveAttribute("aria-current", "page");
});

test("the desktop's navigate keeps the AppShell", async () => {
    await renderAt("/web/app/setup?desktop=1");

    act(() => {
        window.autonaPanelShell.navigate("top8");
    });
    await settle();

    expect(window.location.pathname).toBe("/web/app/top8");
    expect(screen.getByText("page top8 (top8) desktop=true")).toBeInTheDocument();
});

test("a menu page highlights no item", async () => {
    for (const panel of MENU_PAGES) {
        const {unmount} = await renderAt(`/web/app/${panel}?lng=en`);
        expect(screen.getByText(`page ${panel} (${panel}) desktop=false`))
            .toBeInTheDocument();
        const nav = screen.getByRole("navigation", {name: i18n.t("app_navigation")});
        within(nav).getAllByRole("button").forEach((item) =>
            expect(item).not.toHaveAttribute("aria-current"));
        unmount();
    }
});

function query(name) {
    return new URLSearchParams(window.location.search).get(name);
}

test("the sidebar hides and comes back, kept in the URL (replaced, no storage)", async () => {
    // SF-5b-3: nav=collapsed, which the desktop's view reads back into its
    // next load and the window saves between launches.
    await renderAt("/web/app/setup?desktop=1&lng=en");
    const stored = () => JSON.stringify([{...localStorage}, {...sessionStorage}]);
    const before = stored();
    const entries = window.history.length;

    fireEvent.click(screen.getByRole("button", {name: i18n.t("app_hide_sidebar")}));
    await settle();
    expect(screen.queryByTestId("app-sidebar")).not.toBeInTheDocument();
    expect(screen.getByText("page setup (setup) desktop=true")).toBeInTheDocument();
    expect(query("nav")).toBe("collapsed");
    expect(query("desktop")).toBe("1");
    expect(query("lng")).toBe("en");
    expect(window.history.length).toBe(entries);

    // Another page keeps it.
    act(() => {
        window.autonaPanelShell.navigate("top8");
    });
    await settle();
    expect(window.location.pathname).toBe("/web/app/top8");
    expect(query("nav")).toBe("collapsed");
    expect(screen.queryByTestId("app-sidebar")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", {name: i18n.t("app_show_sidebar")}));
    await settle();
    expect(screen.getByTestId("app-sidebar")).toBeInTheDocument();
    expect(query("nav")).toBeNull();
    expect(query("desktop")).toBe("1");
    expect(window.history.length).toBe(entries);
    expect(stored()).toBe(before);
});

test.each([
    ["nav=collapsed", false],
    ["nav=open", true],
    ["nav=", true],
    ["nav=COLLAPSED", true],
])("a page loaded with %s", async (search, shown) => {
    await renderAt(`/web/app/setup?${search}&lng=en`);

    if (shown) {
        expect(screen.getByTestId("app-sidebar")).toBeInTheDocument();
    } else {
        expect(screen.queryByTestId("app-sidebar")).not.toBeInTheDocument();
        expect(screen.getByRole("button", {name: i18n.t("app_show_sidebar")}))
            .toBeInTheDocument();
    }
});

test("the words follow lng=ja", async () => {
    await renderAt("/web/app/setup?lng=ja");

    expect(navButton("app_setup")).toHaveTextContent("事前設定");
    expect(screen.getByTestId("app-help")).toHaveTextContent("ヘルプ＆設定");
});


// A window `width` px wide, as useMediaQuery reads it.
function viewWidth(width) {
    window.matchMedia = (query) => {
        const max = /max-width:\s*([\d.]+)px/.exec(query);
        const min = /min-width:\s*([\d.]+)px/.exec(query);
        return {
            matches: (!max || width <= Number(max[1]))
                && (!min || width >= Number(min[1])),
            media: query,
            onchange: null,
            addListener: () => {},
            removeListener: () => {},
            addEventListener: () => {},
            removeEventListener: () => {},
            dispatchEvent: () => false,
        };
    };
}

function statusRegions() {
    return screen.getAllByRole("status", {name: i18n.t("app_status")});
}

const LOADING = {revision: 1, jobs: [
    {id: 1, code: "assets_load", args: {codename: "ssbu"}, done: 1, total: 4}]};

test("hidden, the sidebar leaves the status at the bottom left: one live region", async () => {
    await renderAt("/web/app/setup?lng=en");
    fireEvent.click(screen.getByRole("button", {name: i18n.t("app_hide_sidebar")}));
    await settle();
    server.status = ok(200, LOADING);
    emit("status", LOADING);
    await settle();

    let regions = statusRegions();
    expect(regions).toHaveLength(1);
    expect(regions[0]).toHaveAttribute("data-place", "corner");
    expect(regions[0]).toHaveTextContent(
        i18n.t("status_assets_load", {codename: "ssbu"}));
    expect(within(regions[0]).getByRole("progressbar"))
        .toHaveAttribute("aria-valuenow", "25");

    fireEvent.click(screen.getByRole("button", {name: i18n.t("app_show_sidebar")}));
    await settle();
    regions = statusRegions();
    expect(regions).toHaveLength(1);
    expect(regions[0]).toHaveAttribute("data-place", "footer");
    expect(regions[0]).toHaveTextContent(
        i18n.t("status_assets_load", {codename: "ssbu"}));
});

test("hiding and showing the sidebar puts the focus on the button that undoes it", async () => {
    await renderAt("/web/app/setup?lng=en");
    const hide = screen.getByRole("button", {name: i18n.t("app_hide_sidebar")});
    act(() => hide.focus());
    fireEvent.click(hide);
    await settle();
    expect(screen.getByRole("button", {name: i18n.t("app_show_sidebar")})).toHaveFocus();

    fireEvent.click(screen.getByRole("button", {name: i18n.t("app_show_sidebar")}));
    await settle();
    expect(screen.getByRole("button", {name: i18n.t("app_hide_sidebar")})).toHaveFocus();
});

test("below 600 px the sidebar is a drawer, opened from a row above the page", async () => {
    viewWidth(500);
    await renderAt("/web/app/setup?lng=en");
    const content = screen.getByTestId("app-content");
    // In the row above the page, not over it.
    const opener = within(content).getByRole("button", {name: i18n.t("app_show_sidebar")});
    expect(screen.queryByRole("navigation", {name: i18n.t("app_navigation")}))
        .not.toBeInTheDocument();
    // The status: a line below the page, the one live region.
    server.status = ok(200, LOADING);
    emit("status", LOADING);
    await settle();
    const regions = statusRegions();
    expect(regions).toHaveLength(1);
    expect(regions[0]).toHaveAttribute("data-place", "bar");
    expect(regions[0]).toHaveTextContent(
        i18n.t("status_assets_load", {codename: "ssbu"}));

    fireEvent.click(opener);
    await settle();
    expect(screen.getByTestId("app-sidebar")).toBeVisible();
    fireEvent.click(navButton("app_scoreboard"));
    await settle();

    expect(window.location.pathname).toBe("/web/app/scoreboard");
    await waitFor(() => expect(screen.queryByRole("navigation",
                                                  {name: i18n.t("app_navigation")}))
        .not.toBeInTheDocument());
    expect(screen.getByText("page scoreboard (scoreboard) desktop=false"))
        .toBeInTheDocument();
});

// ── the footer ──────────────────────────────────────────────────────────

test("the footer shows the app's current job, a bar when it counts", async () => {
    await renderAt("/web/app/setup?lng=en");
    const status = screen.getByTestId("app-status");
    expect(status).toHaveAttribute("role", "status");
    expect(status).toHaveTextContent("");
    expect(within(status).queryByRole("progressbar")).not.toBeInTheDocument();

    emit("status", {revision: 1, jobs: [
        {id: 1, code: "startgg_set", args: {}, done: 0, total: 0}]});
    await settle();
    expect(status).toHaveTextContent(i18n.t("status_startgg_set"));
    expect(within(status).queryByRole("progressbar")).not.toBeInTheDocument();

    emit("status", {revision: 2, jobs: [
        {id: 2, code: "assets_load", args: {codename: "ssbu"}, done: 3, total: 4}]});
    await settle();
    expect(status).toHaveTextContent(
        i18n.t("status_assets_load", {codename: "ssbu"}));
    expect(within(status).getByRole("progressbar"))
        .toHaveAttribute("aria-valuenow", "75");

    emit("status", {revision: 3, jobs: []});
    await settle();
    expect(status).toHaveTextContent("");
});

function shellUrls() {
    return window.open.mock.calls.map(([url]) => new URL(url));
}

test("in the desktop's window the Help menu asks the desktop", async () => {
    server.session = ok(200, {ticket: "ticket-1"});
    jest.spyOn(window, "open").mockImplementation(() => null);
    act(() => receiveShellState({alwaysOnTop: false}));
    await renderAt("/web/app/setup?desktop=1&lng=en");

    let menu = await openMenu("app-help");
    const items = Array.from(menu.querySelectorAll('[role^="menuitem"]'))
        .map((item) => item.textContent);
    expect(items).toEqual([
        i18n.t("app_settings"), i18n.t("app_always_on_top"),
        i18n.t("app_add_game_assets"), i18n.t("app_open_layout_folder"),
        i18n.t("app_open_reference"),
        i18n.t("app_companion_settings"), i18n.t("app_obs_settings"),
        i18n.t("app_check_updates"), i18n.t("app_discord"),
        i18n.t("app_inquiry"), i18n.t("app_about")]);
    expect(within(menu).getByText(i18n.t("app_api_settings"))).toBeInTheDocument();
    const onTop = within(menu).getByRole("menuitemcheckbox",
                                         {name: i18n.t("app_always_on_top")});
    expect(onTop).toHaveAttribute("aria-checked", "false");

    fireEvent.click(onTop);
    await settle();
    let url = shellUrls()[0];
    expect(url.pathname).toBe("/web/shell-request");
    expect(url.searchParams.get("verb")).toBe("alwaysOnTop");
    expect(url.searchParams.get("on")).toBe("1");
    expect(url.searchParams.get("ticket")).toBe("ticket-1");
    act(() => {
        receiveShellResult(url.searchParams.get("request"),
                           {ok: true, alwaysOnTop: true});
        receiveShellState({alwaysOnTop: true});
    });
    await settle();

    menu = await openMenu("app-help");
    expect(within(menu).getByRole("menuitemcheckbox",
                                  {name: i18n.t("app_always_on_top")}))
        .toHaveAttribute("aria-checked", "true");
    fireEvent.click(within(menu).getByRole("menuitem", {name: i18n.t("app_discord")}));
    await settle();
    url = shellUrls()[1];
    expect(url.searchParams.get("verb")).toBe("openExternal");
    expect(url.searchParams.get("target")).toBe("discord");
    act(() => receiveShellResult(url.searchParams.get("request"), {ok: true}));

    menu = await openMenu("app-help");
    fireEvent.click(within(menu).getByRole("menuitem", {name: i18n.t("app_inquiry")}));
    await settle();
    url = shellUrls()[2];
    expect(url.searchParams.get("target")).toBe("inquiry");
    act(() => receiveShellResult(url.searchParams.get("request"),
                                 {ok: false, error: "open_failed"}));
    await settle();
    // Answered, not done: not "no answer".
    expect(screen.getByText(i18n.t("app_shell_not_done"))).toBeInTheDocument();
    expect(screen.queryByText(i18n.t("app_shell_failed"))).not.toBeInTheDocument();

    menu = await openMenu("app-help");
    fireEvent.click(within(menu).getByRole("menuitem", {name: i18n.t("app_check_updates")}));
    await settle();
    url = shellUrls()[3];
    expect(url.searchParams.get("verb")).toBe("checkUpdates");
    act(() => receiveShellResult(url.searchParams.get("request"),
                                 {ok: false, error: "busy"}));
    await settle();
    expect(screen.getByText(i18n.t("app_updates_busy"))).toBeInTheDocument();
    act(() => receiveShellState({}));
});

test("in the desktop's window the Help menu opens the layout folder; a failure is told", async () => {
    server.session = ok(200, {ticket: "ticket-1"});
    await renderAt("/web/app/setup?desktop=1&lng=en");

    let menu = await openMenu("app-help");
    fireEvent.click(within(menu).getByRole("menuitem",
                                           {name: i18n.t("app_open_layout_folder")}));
    await settle();
    expect(calls("POST", "/api/v1/layouts/folder:reveal")).toHaveLength(1);
    expect(screen.queryByText(i18n.t("app_layout_folder_failed"))).not.toBeInTheDocument();

    server.reveal = () => refuse(404, "NOT_FOUND");
    menu = await openMenu("app-help");
    fireEvent.click(within(menu).getByRole("menuitem",
                                           {name: i18n.t("app_open_layout_folder")}));
    await settle();
    expect(calls("POST", "/api/v1/layouts/folder:reveal")).toHaveLength(2);
    expect(screen.getByText(i18n.t("app_layout_folder_failed"))).toBeInTheDocument();
});

test("elsewhere the Help menu offers no layout folder", async () => {
    server.session = refuse(403, "FORBIDDEN");
    await renderAt("/web/app/setup?lng=en");

    const menu = await openMenu("app-help");
    expect(within(menu).queryByText(i18n.t("app_open_layout_folder")))
        .not.toBeInTheDocument();
});

test("elsewhere the Help menu offers no shell request, and links the addresses", async () => {
    server.session = refuse(403, "FORBIDDEN");
    jest.spyOn(window, "open").mockImplementation(() => null);
    await renderAt("/web/app/setup?lng=en");

    const menu = await openMenu("app-help");
    expect(within(menu).queryByText(i18n.t("app_always_on_top"))).not.toBeInTheDocument();
    expect(within(menu).queryByText(i18n.t("app_check_updates"))).not.toBeInTheDocument();
    const discord = within(menu).getByRole("menuitem", {name: i18n.t("app_discord")});
    expect(discord.tagName).toBe("A");
    expect(discord).toHaveAttribute("href", DISCORD_URL);
    expect(discord).toHaveAttribute("target", "_blank");
    expect(discord).toHaveAttribute("rel", "noopener noreferrer");
    const inquiry = within(menu).getByRole("menuitem", {name: i18n.t("app_inquiry")});
    expect(inquiry.tagName).toBe("A");
    expect(inquiry).toHaveAttribute("href", `mailto:${BUSINESS_INQUIRY_EMAIL}`);
    expect(inquiry).not.toHaveAttribute("target");
    expect(window.open).not.toHaveBeenCalled();
});


test("the Help menu's shell requests: a newer request, no answer, no ticket", async () => {
    server.session = ok(200, {ticket: "ticket-2"});
    jest.spyOn(window, "open").mockImplementation(() => null);
    await renderAt("/web/app/setup?desktop=1&lng=en");
    const click = async (key) => {
        const menu = await openMenu("app-help");
        fireEvent.click(within(menu).getByRole("menuitem", {name: i18n.t(key)}));
        await settle();
    };

    // The newer one answers; the older says nothing.
    await click("app_check_updates");
    await click("app_check_updates");
    const second = shellUrls()[1];
    act(() => receiveShellResult(second.searchParams.get("request"), {ok: true}));
    await settle();
    expect(screen.queryByText(i18n.t("app_shell_failed"))).not.toBeInTheDocument();
    expect(screen.queryByText(i18n.t("app_shell_not_done"))).not.toBeInTheDocument();

    // No answer within the wait.
    jest.useFakeTimers();
    await click("app_discord");
    act(() => {
        jest.advanceTimersByTime(SHELL_ANSWER_TIMEOUT_MS);
    });
    await settle();
    jest.useRealTimers();
    expect(screen.getByText(i18n.t("app_shell_failed"))).toBeInTheDocument();

    // The ticket dropped (read again: 403, not the desktop's any more).
    server.session = refuse(403, "FORBIDDEN");
    await act(async () => {
        await loadShellSession().catch(() => undefined);
    });
    await click("app_inquiry");
    expect(screen.getByText(i18n.t("app_shell_unavailable"))).toBeInTheDocument();
});

test("while it is not known whose window this is, the addresses wait", async () => {
    server.session = new Promise(() => {});
    await renderAt("/web/app/setup?lng=en");

    const menu = await openMenu("app-help");
    expect(within(menu).getByRole("menuitem", {name: i18n.t("app_discord")}))
        .toHaveAttribute("aria-disabled", "true");
    expect(within(menu).getByRole("menuitem", {name: i18n.t("app_inquiry")}))
        .toHaveAttribute("aria-disabled", "true");
    expect(within(menu).queryByText(i18n.t("app_check_updates"))).not.toBeInTheDocument();
});

test("a failed read in the desktop's view: read again from the menu; the inquiry to copy", async () => {
    // A session answer without a ticket: the read failed.
    server.session = ok(200, {});
    jest.spyOn(console, "error").mockImplementation(() => {});
    const writeText = jest.fn(async () => undefined);
    Object.defineProperty(navigator, "clipboard",
                          {value: {writeText}, configurable: true});
    try {
        await renderAt("/web/app/setup?desktop=1&lng=en");
        const before = calls("GET", "/api/v1/shell-session").length;

        await openMenu("app-help");
        await settle();
        expect(calls("GET", "/api/v1/shell-session").length).toBe(before + 1);
        let menu = screen.getByRole("menu");
        const inquiry = within(menu).getByRole("menuitem", {
            name: (name) => name.startsWith(i18n.t("app_inquiry"))});
        expect(inquiry).toHaveTextContent(BUSINESS_INQUIRY_EMAIL);
        expect(inquiry).not.toHaveAttribute("href");
        // Discord stays a link: the view hands a clicked http(s) window on.
        expect(within(menu).getByRole("menuitem", {name: i18n.t("app_discord")}))
            .toHaveAttribute("href", DISCORD_URL);
        fireEvent.click(inquiry);
        await settle();
        expect(writeText).toHaveBeenCalledWith(BUSINESS_INQUIRY_EMAIL);
        expect(screen.getByText(i18n.t("guide_copied"))).toBeInTheDocument();

        // Read again, and now it is the desktop's.
        server.session = ok(200, {ticket: "ticket-3"});
        await openMenu("app-help");
        await settle();
        menu = screen.getByRole("menu");
        expect(within(menu).getByRole("menuitemcheckbox",
                                      {name: i18n.t("app_always_on_top")}))
            .toBeInTheDocument();
    } finally {
        delete navigator.clipboard;
    }
});

test("the Help menu's pages open in the AppShell", async () => {
    await renderAt("/web/app/setup?lng=en");
    const pages = [["app_settings", "settings"], ["app_add_game_assets", "assets"],
                   ["app_open_reference", "api"], ["app_companion_settings", "companion"],
                   ["app_obs_settings", "obs"], ["app_about", "about"]];

    for (const [key, panel] of pages) {
        await openMenu("app-help");
        fireEvent.click(screen.getByRole("menuitem", {name: i18n.t(key)}));
        await settle();
        expect(window.location.pathname).toBe(`/web/app/${panel}`);
        expect(screen.getByText(`page ${panel} (${panel}) desktop=false`))
            .toBeInTheDocument();
    }
});

test("the outside addresses are src/AutonaExternalLinks.py's", () => {
    const python = fs.readFileSync(
        path.join(__dirname, "..", "..", "..", "src", "AutonaExternalLinks.py"),
        "utf8");
    const value = (name) => python.match(
        new RegExp(`^${name} = "([^"]+)"`, "m"))?.[1];
    expect(DISCORD_URL).toBe(value("DISCORD_URL"));
    expect(BUSINESS_INQUIRY_EMAIL).toBe(value("BUSINESS_INQUIRY_EMAIL"));
    expect(BUSINESS_INQUIRY_URL).toBe(`mailto:${value("BUSINESS_INQUIRY_EMAIL")}`);
});

// ── SF-5b-2: M3 (game.selected), L2 (a failed load told), L4 (busy for its own) ──
function failedAt(revision) {
    setState({load: {status: "error", error: "load_failed", revision}},
             {codename: "sf6"});
}

function told() {
    return screen.queryByText(i18n.t("app_tournament_load_failed"));
}

test("a load that failed elsewhere is told, kept until closed, with a way to the Setup page", async () => {
    await renderAt("/web/app/top8?lng=en");
    expect(told()).not.toBeInTheDocument();

    failedAt(7);
    await settle();

    expect(told()).toBeInTheDocument();
    // Not on a timer (it has a button on it).
    jest.useFakeTimers();
    act(() => {
        jest.advanceTimersByTime(60000);
    });
    jest.useRealTimers();
    expect(told()).toBeInTheDocument();

    const alert = screen.getByText(i18n.t("app_tournament_load_failed"))
        .closest("[role=alert]");
    fireEvent.click(within(alert).getByRole("button", {name: "Close"}));
    await settle();
    expect(told()).not.toBeInTheDocument();
});

test("the notice's button goes to the Setup page", async () => {
    await renderAt("/web/app/top8?desktop=1&lng=en");
    failedAt(7);
    await settle();

    const alert = screen.getByText(i18n.t("app_tournament_load_failed"))
        .closest("[role=alert]");
    fireEvent.click(within(alert).getByRole("button",
                                           {name: i18n.t("app_set_tournament")}));
    await settle();

    expect(window.location.pathname).toBe("/web/app/setup");
    expect(window.location.search).toContain("desktop=1");
    expect(screen.getByText("page setup (setup) desktop=true")).toBeInTheDocument();
    // Gone with the click, and not told again on the page that says it.
    expect(told()).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("the notice goes once the Setup page shows, reached another way", async () => {
    await renderAt("/web/app/top8?desktop=1&lng=en");
    failedAt(7);
    await settle();
    expect(told()).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("app-tournament"));
    await settle();

    expect(window.location.pathname).toBe("/web/app/setup");
    expect(told()).not.toBeInTheDocument();
});

test("a load that failed before the page opened is told once per revision", async () => {
    failedAt(7);
    await renderAt("/web/app/top8?lng=en");
    expect(told()).toBeInTheDocument();

    fireEvent.click(within(screen.getByText(i18n.t("app_tournament_load_failed"))
        .closest("[role=alert]")).getByRole("button", {name: "Close"}));
    await settle();
    failedAt(7);
    await settle();
    expect(told()).not.toBeInTheDocument();
});

test("the failure told is kept in the URL, replaced", async () => {
    await renderAt("/web/app/top8?desktop=1&lng=en");
    const entries = window.history.length;

    failedAt(7);
    await settle();

    expect(told()).toBeInTheDocument();
    expect(query("told")).toBe("7");
    expect(query("desktop")).toBe("1");
    expect(window.history.length).toBe(entries);
});

test("an AppShell mounted again does not tell the same failure again", async () => {
    // A page the desktop's view discarded and loaded again, a load it makes
    // again: the URL it loads keeps told= (SF-5b-3).
    failedAt(7);
    const first = await renderAt("/web/app/top8?lng=en");
    expect(told()).toBeInTheDocument();
    first.unmount();

    await renderAt(window.location.pathname + window.location.search);
    expect(told()).not.toBeInTheDocument();

    // The next failure is told.
    failedAt(8);
    await settle();
    expect(told()).toBeInTheDocument();
    expect(query("told")).toBe("8");
});

test.each([
    ["told=7", false],
    ["told=6", true],
    ["told=abc", true],
    ["told=-7", true],
    ["told=", true],
])("a page loaded with %s and the failure of revision 7", async (search, shown) => {
    failedAt(7);
    await renderAt(`/web/app/top8?${search}&lng=en`);

    if (shown) {
        expect(told()).toBeInTheDocument();
        expect(query("told")).toBe("7");
    } else {
        expect(told()).not.toBeInTheDocument();
    }
});

test("on the Setup page the card says it: told once the operator leaves", async () => {
    await renderAt("/web/app/setup?lng=en");

    failedAt(7);
    await settle();
    expect(told()).not.toBeInTheDocument();

    act(() => {
        window.autonaPanelShell.navigate("top8");
    });
    await settle();
    expect(told()).toBeInTheDocument();
});
// ── the installed plugins under "Plugins" ───────────────────────────────

const PLUGIN_ROWS = [
    {id: "taguyan.vodsplit", name: "Archive", badge: "builtin", has_icon: true,
     state: "ready"},
    {id: "acme.one", name: {en: "Acme One", ja: "エーシーエム"}, badge: "manual",
     has_icon: true, state: "ready"},
    {id: "acme/two", name: "Acme Two", badge: "dev", has_icon: false,
     state: "ready"},
];

function pluginsList() {
    const nav = screen.getByRole("navigation", {name: i18n.t("app_navigation")});
    const list = within(nav).getAllByRole("list").find((el) =>
        el.getAttribute("aria-labelledby") === "app-nav-app_plugins_category");
    return within(list).getAllByRole("button");
}

function asShell() {
    server.session = ok(200, {ticket: "ticket-1"});
    server.plugins = ok(200, PLUGIN_ROWS);
}

test("in the desktop's window each installed plugin is an item after the fixed ones, the built-in left out", async () => {
    asShell();
    await renderAt("/web/app/setup?lng=en");

    expect(pluginsList().map((item) => item.textContent)).toEqual([
        i18n.t("app_archive"), i18n.t("app_plugins"), "Acme One", "Acme Two"]);
});

test("a plugin item shows its icon, or the list icon when it has none", async () => {
    asShell();
    await renderAt("/web/app/setup?lng=en");
    const [, , one, two] = pluginsList();

    expect(within(one).getByRole("presentation").getAttribute("src"))
        .toContain("/api/v1/plugins/acme.one/icon");
    expect(within(two).getByRole("presentation").getAttribute("src"))
        .toContain("/assets/icons/list.svg");
});

test("outside the desktop's window the plugin items are not listed", async () => {
    server.plugins = ok(200, PLUGIN_ROWS);
    await renderAt("/web/app/setup?lng=en");

    expect(pluginsList()).toHaveLength(2);
    expect(calls("GET", "/api/v1/plugins")).toHaveLength(0);
});

test("a list that cannot be read leaves the fixed items", async () => {
    asShell();
    server.plugins = refuse(500, "INTERNAL");
    await renderAt("/web/app/setup?lng=en");

    expect(calls("GET", "/api/v1/plugins").length).toBeGreaterThan(0);
    expect(pluginsList()).toHaveLength(2);
});

test("a re-read that fails keeps the rows already read", async () => {
    asShell();
    await renderAt("/web/app/setup?lng=en");
    expect(pluginsList()).toHaveLength(4);

    server.plugins = refuse(500, "INTERNAL");
    const before = calls("GET", "/api/v1/plugins").length;
    act(() => {
        window.dispatchEvent(new Event("focus"));
    });
    await waitFor(() => expect(calls("GET", "/api/v1/plugins").length)
        .toBeGreaterThan(before));
    await settle();

    expect(pluginsList()).toHaveLength(4);
});

test("an id with a slash is encoded in the icon's URL", async () => {
    asShell();
    server.plugins = ok(200, [
        {id: "acme/two", name: "Acme Two", badge: "dev", has_icon: true,
         state: "ready"}]);
    await renderAt("/web/app/setup?lng=en");
    const [, , item] = pluginsList();

    expect(within(item).getByRole("presentation").getAttribute("src"))
        .toContain("/api/v1/plugins/acme%2Ftwo/icon");
});

test("a plugin item opens the plugins page highlighted, the fixed item lets it go", async () => {
    asShell();
    await renderAt("/web/app/setup?lng=en");

    fireEvent.click(screen.getByRole("button", {name: "Acme Two"}));
    await settle();

    expect(window.location.pathname).toBe("/web/app/plugins");
    expect(screen.getByRole("button", {name: "Acme Two"}))
        .toHaveAttribute("aria-current", "page");
    expect(navButton("app_plugins")).not.toHaveAttribute("aria-current");

    fireEvent.click(navButton("app_plugins"));
    await settle();

    expect(navButton("app_plugins")).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", {name: "Acme Two"}))
        .not.toHaveAttribute("aria-current");
});
