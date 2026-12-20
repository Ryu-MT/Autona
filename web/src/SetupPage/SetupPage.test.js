import React from "react";
import {act, cleanup, fireEvent, render, screen, waitFor, within} from "@testing-library/react";
import {Provider} from "react-redux";
import i18n from "../i18n/config";
import {autonaStore} from "../redux/store";
import {autonaStateSlice} from "../redux/autonaState";
import {PanelShellContext} from "../PanelShell/context";
import {WRITE_TIMEOUT_MS} from "../PanelShell/requests";
import * as Feedback from "../ScoreboardPage/Feedback";
import SetupPage from "./index";

// The Setup page (the AppShell header's battle format and modded content
// switch, the Event page's cards and the Stream page's cards in one scroll).
// The cards' own behaviour is EventPage/ and StreamPage/'s tests; here: the
// page's order, and the two controls that came from the header -- the battle
// format card (PUT /api/v1/battle-format) and the modded content switch under
// the game field.

jest.setTimeout(20000);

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

const socket = require("../websocketConnection").default.instance();

const GAMES = {
    ssbu: {name: "Super Smash Bros. Ultimate"},
    sf6: {name: "Street Fighter 6"},
};

let revision = 0;
let server;

function answer(status, body) {
    const text = JSON.stringify(body);
    return {
        ok: status >= 200 && status < 300,
        status,
        json: async () => JSON.parse(text),
        text: async () => text,
    };
}

function setState(game = {}) {
    revision += 1;
    act(() => {
        autonaStore.dispatch(autonaStateSlice.actions.overwrite({
            state: {
                tournamentInfo: {
                    tournamentName: "", eventName: "", address: "",
                    numEntrants: 0, startAtDate: null,
                    themeColor: "#181B21", accentColor: "#f0a500",
                    logoVersion: 5, bannerVersion: 0,
                    media: {status: "idle", error: "", revision: 0},
                    url: "",
                    load: {status: "idle", error: "", revision: 0},
                },
                game,
                stream: {url: "", title: "", titleAuto: ""},
            },
            revision,
        }));
    });
}

function calls(method, pathname) {
    return global.fetch.mock.calls.filter(([url, init]) =>
        (init?.method ?? "GET") === method
        && new URL(url).pathname === pathname);
}

function bodies(method, pathname) {
    return calls(method, pathname).map(([, init]) => JSON.parse(init.body));
}

async function renderPage() {
    render(
        <Provider store={autonaStore}>
            <PanelShellContext.Provider
                value={{panel: "setup", desktop: false, language: "en"}}>
                <SetupPage/>
            </PanelShellContext.Provider>
        </Provider>,
    );
    // The last stream card.
    await screen.findByRole("region", {name: i18n.t("stream_thumbnail")});
}

beforeEach(() => {
    server = {
        format: {format: "singles", board: 1},
        put: () => answer(200, {ok: true, data: {changed: true}}),
        game: () => answer(202, {ok: true, data: {accepted: true}}),
        games: () => answer(200, {ok: true, data: GAMES}),
        formatRead: null,
        editor: {
            templates: {1: "{{p1.details}} vs {{p2.details}}", 2: "Teams", 3: "Crew"},
            defaults: {1: "{{p1.details}} vs {{p2.details}}", 2: "Teams", 3: "Crew"},
            overrides: {}, maxLength: 8000,
            fields: {"tournament.name": "Cup", "event.name": "", "channel.url": "",
                     "p1.details": "Alpha", "p2.details": "Beta", "p1.playerName": "Alpha"},
            slots: 2,
            groups: {
                single: ["details", "playerName", "score"],
                team: ["details", "name", "names", "score"],
                player: ["name", "sponsor", "character", "seed"],
                crew: ["details", "name", "names", "stocks", "activeName", "activeStock"],
                member: ["name", "stock"],
            },
        },
    };
    AbortSignal.timeout = () => undefined;
    global.fetch = jest.fn(async (url, init) => {
        const method = init?.method ?? "GET";
        const {pathname} = new URL(url);
        if (method === "GET") {
            switch (pathname) {
                case "/api/v1/scoreboards/1/post":
                case "/api/v1/scoreboards/2/post":
                case "/api/v1/scoreboards/3/post":
                    return answer(200, {ok: true, data: {editor: server.editor}});
                case "/api/v1/games":
                    return server.games();
                case "/api/v1/battle-format":
                    return server.formatRead ? server.formatRead()
                        : answer(200, {ok: true, data: server.format});
                case "/api/v1/stream/channels":
                    return answer(200, {ok: true, data: {channels: []}});
                case "/api/v1/stream/thumbnail/options":
                    return answer(200, {ok: true, data: {
                        source: "banner", style: "center",
                        overlayOrgIcon: false}});
                default:
                    return answer(404, {ok: false});
            }
        }
        if (method === "PUT" && pathname === "/api/v1/battle-format") {
            return server.put(JSON.parse(init.body));
        }
        if (method === "POST" && pathname === "/api/v1/game") {
            return server.game(JSON.parse(init.body));
        }
        return answer(200, {ok: true, revision: 1});
    });
    setState();
});

afterEach(() => {
    jest.useRealTimers();
    delete global.fetch;
});

async function settle() {
    await act(async () => {
        for (let i = 0; i < 12; i++) {
            await Promise.resolve();
        }
    });
}

function emit(event, payload = {}) {
    act(() => {
        socket.__handlers[event]?.forEach((fn) => fn(payload));
    });
}

const MODDED = {codename: "ssbu", selected: true, has_modded_content: true,
                mods_active: false};
const modsSwitch = () => screen.queryByRole("switch",
                                            {name: i18n.t("app_modded_content")});

test("the cards come in the page's order, the stream's under its heading", async () => {
    await renderPage();

    const regions = screen.getAllByRole("region").map(
        (el) => el.getAttribute("aria-label"));
    expect(regions).toEqual([
        i18n.t("event_tournament"), i18n.t("event_info"),
        i18n.t("app_battle_format"), i18n.t("event_colors"), i18n.t("event_media"),
        i18n.t("stream_destination"), i18n.t("stream_title_card"),
        i18n.t("stream_org"), i18n.t("stream_thumbnail"), i18n.t("post_template_title")]);
    const heading = screen.getByRole("heading",
                                     {name: i18n.t("setup_stream_heading")});
    expect(heading.compareDocumentPosition(
        screen.getByRole("region", {name: i18n.t("stream_destination")})))
        .toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(document.title).toBe(`Autona ${i18n.t("app_setup")}`);
});

test("the tweet card inserts at the selection, previews and saves only tweet settings", async () => {
    await renderPage();
    const card = within(screen.getByRole("region", {name: i18n.t("post_template_title")}));
    const input = await card.findByRole("textbox", {name: i18n.t("post_template_body")});
    expect(input).toHaveValue("{{p1.details}} vs {{p2.details}}");
    expect(card.getByText("Alpha vs Beta")).toBeInTheDocument();
    const save = card.getByRole("button", {name: i18n.t("post_template_save")});
    expect(save).toBeDisabled();
    fireEvent.change(input, {target: {value: "{{oops}}"}});
    expect(save).toBeDisabled();
    fireEvent.change(input, {target: {value: "{{tournament.name}}\n[replace]\nLIVE {{channel.url}}"}});
    const start = input.value.indexOf("replace");
    input.setSelectionRange(start, start + "replace".length);
    fireEvent.click(card.getByTitle("{{p1.playerName}}"));
    expect(input).toHaveValue("{{tournament.name}}\n[{{p1.playerName}}]\nLIVE {{channel.url}}");
    const tournament = card.getByRole("textbox", {name: i18n.t("post_field_tournament_name")});
    fireEvent.change(tournament, {target: {value: "Cup X"}});
    expect(card.getByText("Cup X [Alpha]")).toBeInTheDocument();
    fireEvent.click(card.getByRole("button", {name: i18n.t("post_template_auto_field", {
        name: i18n.t("post_field_tournament_name")})}));
    expect(tournament).toHaveValue("Cup");
    fireEvent.click(save);
    await settle();
    expect(bodies("PATCH", "/api/v1/settings/post-template")).toEqual([{
        templates: {...server.editor.templates, 1: input.value}, overrides: {},
    }]);
    expect(bodies("PATCH", "/api/v1/tournament/info")).toEqual([]);
    expect(save).toBeDisabled();
    fireEvent.click(card.getByRole("button", {name: i18n.t("post_template_reset")}));
    expect(input).toHaveValue(server.editor.defaults[1]);
});

test("tweet insertion follows singles, team slots and the crew stock model", async () => {
    await renderPage();
    const card = within(screen.getByRole("region", {name: i18n.t("post_template_title")}));
    const format = await card.findByRole("combobox", {name: i18n.t("post_template_format")});
    const pick = async name => {
        fireEvent.mouseDown(format);
        fireEvent.click(await screen.findByRole("option", {name}));
    };
    expect(card.getByText("1P")).toBeInTheDocument();
    expect(card.getByText("2P")).toBeInTheDocument();
    expect(card.queryByText("3P")).toBeNull();
    expect(card.queryByText("4P")).toBeNull();
    expect(card.queryByTitle("{{team1.name}}")).toBeNull();
    await pick("Team");
    expect(card.queryByText("1P")).toBeNull();
    expect(card.getByTitle("{{team1.player1.name}}")).toBeInTheDocument();
    expect(card.getByTitle("{{team2.player2.character}}")).toBeInTheDocument();
    expect(card.getByTitle("{{team1.score}}")).toBeInTheDocument();
    expect(card.queryByTitle("{{team1.activeStock}}")).toBeNull();
    fireEvent.click(card.getByTitle("{{team1.player2.name}}"));
    expect(card.getByRole("textbox", {name: i18n.t("post_template_body")}).value)
        .toContain("{{team1.player2.name}}");
    await pick("Crew");
    expect(card.getByTitle("{{team2.activeName}}")).toBeInTheDocument();
    expect(card.getByTitle("{{team1.stocks}}")).toBeInTheDocument();
    expect(card.getByTitle("{{team1.member1.stock}}")).toBeInTheDocument();
    expect(card.queryByTitle("{{team1.player1.seed}}")).toBeNull();
    expect(card.queryByTitle("{{team1.score}}")).toBeNull();
});

test("the battle format card: shown as read, PUT on a choice, read again on its notice", async () => {
    await renderPage();
    const card = screen.getByRole("region", {name: i18n.t("app_battle_format")});
    const group = within(card).getByRole("group",
                                        {name: i18n.t("app_battle_format")});
    expect(within(group).getAllByRole("button").map((b) => b.textContent))
        .toEqual(["1v1", "Team", "Crew"]);
    await waitFor(() => expect(within(group).getByRole("button", {name: "1v1"}))
        .toHaveAttribute("aria-pressed", "true"));

    server.format = {format: "team", board: 2};
    fireEvent.click(within(group).getByRole("button", {name: "Team"}));
    await waitFor(() => expect(bodies("PUT", "/api/v1/battle-format"))
        .toEqual([{format: "team"}]));
    expect(within(group).getByRole("button", {name: "Team"}))
        .toHaveAttribute("aria-pressed", "true");

    // The format in force: nothing sent.
    fireEvent.click(within(group).getByRole("button", {name: "Team"}));
    expect(bodies("PUT", "/api/v1/battle-format")).toHaveLength(1);

    // Switched elsewhere (another client).
    server.format = {format: "crew", board: 3};
    emit("battle_format");
    await waitFor(() => expect(within(group).getByRole("button", {name: "Crew"}))
        .toHaveAttribute("aria-pressed", "true"));
});

test("a refused format change is told in the page's snackbar and the format read again", async () => {
    jest.spyOn(console, "error").mockImplementation(() => {});
    server.put = () => answer(500, {ok: false, error: {code: "X", message: "no"}});
    await renderPage();
    const group = screen.getByRole("group", {name: i18n.t("app_battle_format")});
    await waitFor(() => expect(within(group).getByRole("button", {name: "1v1"}))
        .toHaveAttribute("aria-pressed", "true"));

    fireEvent.click(within(group).getByRole("button", {name: "Crew"}));

    expect(await screen.findByText(i18n.t("request_failed"))).toBeInTheDocument();
    await waitFor(() => expect(within(group).getByRole("button", {name: "1v1"}))
        .toHaveAttribute("aria-pressed", "true"));
    console.error.mockRestore();
});

test("the modded content switch shows only for a game that has some, right under the game field", async () => {
    setState({codename: "ssbu", selected: true, has_modded_content: false});
    await renderPage();
    expect(modsSwitch()).not.toBeInTheDocument();

    setState(MODDED);
    const toggle = await screen.findByRole("switch",
                                          {name: i18n.t("app_modded_content")});
    expect(toggle).not.toBeChecked();
    const card = screen.getByRole("region", {name: i18n.t("event_info")});
    expect(card).toContainElement(toggle);
    const game = within(card).getByRole("combobox", {name: i18n.t("event_game")});
    expect(game.compareDocumentPosition(toggle))
        .toBe(Node.DOCUMENT_POSITION_FOLLOWING);

    fireEvent.click(toggle);
    await waitFor(() => expect(bodies("POST", "/api/v1/game")).toEqual([
        {codename: "ssbu", modsActive: true}]));

    setState({...MODDED, mods_active: true});
    await waitFor(() => expect(modsSwitch()).toBeChecked());
});

test("no modded content switch while no game is selected, or without a game", async () => {
    setState({codename: "sf6", selected: false, has_modded_content: true});
    await renderPage();
    expect(modsSwitch()).not.toBeInTheDocument();

    setState({has_modded_content: true});
    await waitFor(() => expect(modsSwitch()).not.toBeInTheDocument());
});

test("a refused modded content change is told in the page's snackbar", async () => {
    jest.spyOn(console, "error").mockImplementation(() => {});
    server.game = () => answer(409, {ok: false, error: {code: "CONFLICT", message: "no"}});
    setState(MODDED);
    await renderPage();

    fireEvent.click(await screen.findByRole("switch",
                                           {name: i18n.t("app_modded_content")}));

    expect(await screen.findByText(i18n.t("event_game_busy"))).toBeInTheDocument();
    console.error.mockRestore();
});

test("a refusal for want of the token is told once", async () => {
    jest.spyOn(console, "error").mockImplementation(() => {});
    const snackbar = jest.spyOn(Feedback, "showSnackbar");
    server.game = () => answer(401, {ok: false, error: {code: "UNAUTHENTICATED", message: "no"}});
    setState(MODDED);
    await renderPage();

    for (let i = 0; i < 2; i++) {
        fireEvent.click(await screen.findByRole("switch",
                                               {name: i18n.t("app_modded_content")}));
        await settle();
    }

    expect(calls("POST", "/api/v1/game")).toHaveLength(2);
    // Told once (the first snackbar is closed by the second click's
    // clickaway, so it is the calls that are counted).
    const told = snackbar.mock.calls.filter(
        ([message]) => message === i18n.t("stream_token_required"));
    expect(told).toHaveLength(1);
    console.error.mockRestore();
    snackbar.mockRestore();
});

test("the battle format: the later choice wins, shown until the read after it", async () => {
    await renderPage();
    const group = screen.getByRole("group", {name: i18n.t("app_battle_format")});
    const pressed = () => within(group).getAllByRole("button")
        .filter((button) => button.getAttribute("aria-pressed") === "true")
        .map((button) => button.textContent);
    await waitFor(() => expect(pressed()).toEqual(["1v1"]));
    const answers = [];
    server.put = (body) => new Promise((resolve) => {
        answers.push(() => resolve(answer(200, {ok: true, data: {
            format: body.format, changed: true}})));
    });

    fireEvent.click(within(group).getByRole("button", {name: "Team"}));
    await settle();
    fireEvent.click(within(group).getByRole("button", {name: "Crew"}));
    await settle();
    expect(bodies("PUT", "/api/v1/battle-format")).toEqual([
        {format: "team"}, {format: "crew"}]);
    expect(pressed()).toEqual(["Crew"]);

    // The earlier one's answer: nothing changes.
    answers[0]();
    await settle();
    expect(pressed()).toEqual(["Crew"]);

    // The later one's: still shown while it is read again.
    let read;
    server.formatRead = () => new Promise((resolve) => {
        read = () => resolve(answer(200, {ok: true, data: {format: "crew", board: 3}}));
    });
    answers[1]();
    await settle();
    expect(read).toBeDefined();
    expect(pressed()).toEqual(["Crew"]);
    read();
    await settle();
    expect(pressed()).toEqual(["Crew"]);
});

test("the modded content switch keeps its turn until the load is over", async () => {
    setState(MODDED);
    await renderPage();
    const toggle = () => screen.getByRole("switch", {name: i18n.t("app_modded_content")});
    jest.useFakeTimers();

    fireEvent.click(toggle());
    await settle();
    expect(bodies("POST", "/api/v1/game")).toEqual([
        {codename: "ssbu", modsActive: true}]);
    emit("status", {revision: 1, jobs: [
        {id: 1, code: "assets_load", args: {codename: "ssbu"}, done: 0, total: 3}]});
    await settle();
    act(() => {
        jest.advanceTimersByTime(WRITE_TIMEOUT_MS * 2);
    });
    await settle();
    expect(toggle()).toBeChecked();

    // The load over and the state as it was (it failed): the state's.
    emit("status", {revision: 2, jobs: []});
    await settle();
    expect(toggle()).not.toBeChecked();

    // No load told at all: the state's, WRITE_TIMEOUT_MS after the answer.
    fireEvent.click(toggle());
    await settle();
    act(() => {
        jest.advanceTimersByTime(WRITE_TIMEOUT_MS - 1);
    });
    expect(toggle()).toBeChecked();
    act(() => {
        jest.advanceTimersByTime(1);
    });
    await settle();
    expect(toggle()).not.toBeChecked();
    jest.useRealTimers();

    // Loaded: the state says so.
    fireEvent.click(toggle());
    await settle();
    setState({...MODDED, mods_active: true});
    await settle();
    expect(toggle()).toBeChecked();
});

test("the battle format can be switched while the games are loading or cannot be read", async () => {
    jest.spyOn(console, "error").mockImplementation(() => {});
    let release;
    server.games = () => new Promise((resolve) => {
        release = () => resolve(answer(200, {ok: true, data: GAMES}));
    });
    await renderPage();
    // Loading: the games' spinner, the format card, no details card yet.
    expect(screen.getByText(i18n.t("event_loading"))).toBeInTheDocument();
    expect(screen.queryByRole("region", {name: i18n.t("event_info")}))
        .not.toBeInTheDocument();
    let group = screen.getByRole("group", {name: i18n.t("app_battle_format")});
    fireEvent.click(within(group).getByRole("button", {name: "Team"}));
    await waitFor(() => expect(bodies("PUT", "/api/v1/battle-format"))
        .toEqual([{format: "team"}]));
    release();
    await screen.findByRole("region", {name: i18n.t("event_info")});
    // The same card, not one mounted again: its focus and the choice it holds
    // until the app has it stay.
    expect(screen.getByRole("group", {name: i18n.t("app_battle_format")}))
        .toBe(group);
    cleanup();

    // Not readable: the failure with its reload button, and the format card.
    server.games = () => answer(403, {ok: false, error: {code: "FORBIDDEN", message: "no"}});
    await renderPage();
    expect(await screen.findByText(i18n.t("event_load_failed"))).toBeInTheDocument();
    group = screen.getByRole("group", {name: i18n.t("app_battle_format")});
    fireEvent.click(within(group).getByRole("button", {name: "Crew"}));
    await waitFor(() => expect(bodies("PUT", "/api/v1/battle-format"))
        .toEqual([{format: "team"}, {format: "crew"}]));
    console.error.mockRestore();
});

test("the games are read again on games_changed, by name", async () => {
    await renderPage();
    await screen.findByRole("region", {name: i18n.t("event_info")});
    const before = calls("GET", "/api/v1/games").length;

    server.games = () => answer(200, {ok: true, data: {
        ...GAMES, zzz: {name: "Zeta"}, abc: {name: "arcana heart"}}});
    emit("games_changed");
    await waitFor(() => expect(calls("GET", "/api/v1/games").length)
        .toBe(before + 1));
    await settle();

    fireEvent.mouseDown(screen.getByRole("combobox", {name: i18n.t("event_game")}));
    const options = (await screen.findAllByRole("option"))
        .map((option) => option.textContent);
    expect(options).toEqual([i18n.t("event_game_none"), "arcana heart",
                             "Street Fighter 6", "Super Smash Bros. Ultimate",
                             "Zeta"]);
});
