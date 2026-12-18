import React from "react";
import {act, render} from "@testing-library/react";
import {Provider} from "react-redux";
import {autonaStore} from "./redux/store";
import socketConnection from "./websocketConnection";
import websocketInit from "./ScoreboardPage/websocketInit";
import {ASK_RETRY_MS, ASK_TIMEOUT_MS, useFreshPlayers} from "./playerDb";

// The player database is asked for when a page needs it (playerDb.ts): the
// real store and socket handlers, with the server's side of the socket stood
// in for.

jest.mock("./websocketConnection", () => {
    const handlers = {};
    const asks = [];
    const emitted = [];
    // Not jest.fn: CRA resets mocks' implementations before each test.
    const socket = {
        handlers, asks, emitted,
        on: (event, handler) => {
            handlers[event] = handler;
        },
        connect: () => {},
        emit: (event) => {
            emitted.push(event);
        },
        timeout: (ms) => ({
            emit: (event, payload, ack) => {
                asks.push({event, payload, ack, ms});
            },
        }),
    };
    return {__esModule: true, default: {instance: () => socket}};
});

const socket = socketConnection.instance();
const players = () => Object.keys(autonaStore.getState().autonaPlayers.players);

function Field({wanted}) {
    useFreshPlayers(wanted);
    return null;
}

function fields(...wanted) {
    return <Provider store={autonaStore}>
        {wanted.map((one, i) => <Field key={i} wanted={one}/>)}
    </Provider>;
}

function tell(event, data) {
    act(() => {
        socket.handlers[event](data);
    });
}

function list(...tags) {
    act(() => {
        socket.handlers.playerdb(Object.fromEntries(
            tags.map((tag) => [tag, {gamerTag: tag}])));
    });
}

// The server's answer: the `playerdb` event, then the ack.
function answer(ask, ...tags) {
    list(...tags);
    act(() => {
        ask.ack(null, {ok: true});
    });
}

// What socket.io-client gives after `timeout`, and on a disconnection.
function giveUp(ask) {
    act(() => {
        ask.ack(new Error("operation has timed out"));
    });
}

function wait(ms) {
    act(() => {
        jest.advanceTimersByTime(ms);
    });
}

beforeEach(() => {
    jest.spyOn(console, "log").mockImplementation(() => {});
    jest.spyOn(console, "error").mockImplementation(() => {});
    global.fetch = () => new Promise(() => {});
    jest.useFakeTimers();
    websocketInit();
    if (autonaStore.getState().websocketInfo.status === "connected") {
        tell("disconnect");
    }
    socket.asks.length = 0;
    socket.emitted.length = 0;
});

afterEach(() => {
    jest.useRealTimers();
    delete global.fetch;
});

test("connecting reads nothing; the first field reads it once for all, ahead", () => {
    tell("connect");
    expect(socket.asks).toEqual([]);
    expect(socket.emitted).toEqual(["characters", "games"]);

    // Never read: without waiting for the focus.
    render(fields(false, false, true));
    expect(socket.asks).toHaveLength(1);
    expect(socket.asks[0]).toMatchObject(
        {event: "playerdb", payload: {}, ms: ASK_TIMEOUT_MS});

    answer(socket.asks[0], "Alpha", "Bravo");
    expect(players()).toEqual(["Alpha", "Bravo"]);
    expect(autonaStore.getState().autonaPlayers.players.Alpha.prefixed_tag)
        .toBe("Alpha");
    expect(socket.asks).toHaveLength(1);
});

// From here the store has a list (one store for the file, as in a page).

function connectedWith(...tags) {
    tell("connect");
    const view = render(fields(true));
    answer(socket.asks[0], ...tags);
    view.unmount();
    socket.asks.length = 0;
}

test("a change is asked for when a field needs the list, not before", () => {
    connectedWith("Alpha");
    const view = render(fields(false));

    tell("playerdb_changed", {});
    tell("playerdb_changed", {});
    expect(socket.asks).toEqual([]);

    view.rerender(fields(true));
    expect(socket.asks).toHaveLength(1);
    // The list it has stays until the newer one is here.
    expect(players()).toEqual(["Alpha"]);
    answer(socket.asks[0], "Alpha", "Bravo");
    expect(players()).toEqual(["Alpha", "Bravo"]);

    // Current: the next focus asks nothing.
    view.rerender(fields(false));
    view.rerender(fields(true));
    expect(socket.asks).toHaveLength(1);
});

test("a change while a field has the focus is read at once", () => {
    connectedWith("Alpha");
    render(fields(true));
    expect(socket.asks).toEqual([]);

    tell("playerdb_changed", {});
    expect(socket.asks).toHaveLength(1);
});

test("a change told while the list is on its way is read after it", () => {
    connectedWith("Alpha");
    render(fields(true));
    tell("playerdb_changed", {});
    tell("playerdb_changed", {});
    expect(socket.asks).toHaveLength(1);

    // It may have been read before the second change.
    answer(socket.asks[0], "Old");
    expect(socket.asks).toHaveLength(2);
    answer(socket.asks[1], "New");
    expect(players()).toEqual(["New"]);
    expect(socket.asks).toHaveLength(2);
});

test("a reconnection makes the list old: what happened meanwhile was not told", () => {
    connectedWith("Alpha");
    const view = render(fields(false));
    tell("playerdb_changed", {});
    view.rerender(fields(true));
    expect(socket.asks).toHaveLength(1);

    // Its answer never comes: the connection went.
    giveUp(socket.asks[0]);
    tell("disconnect");
    wait(ASK_RETRY_MS);
    expect(socket.asks).toHaveLength(1);
    tell("connect");
    expect(socket.asks).toHaveLength(2);
    answer(socket.asks[1], "Bravo");
    expect(players()).toEqual(["Bravo"]);
});

test("a connection that may not read it is not asked again and again", () => {
    connectedWith("Alpha");
    const view = render(fields(false));
    tell("playerdb_changed", {});
    view.rerender(fields(true));
    act(() => {
        socket.asks[0].ack(null, {ok: false, error: {code: "UNAUTHENTICATED"}});
    });
    view.rerender(fields(false));
    view.rerender(fields(true));
    expect(socket.asks).toHaveLength(1);
    // What it had stays, as when the pushes stopped coming.
    expect(players()).toEqual(["Alpha"]);
});

test("no answer: the next focus asks again, and a late one does not pass for new", () => {
    connectedWith("Alpha");
    const view = render(fields(false));
    tell("playerdb_changed", {});
    view.rerender(fields(true));
    giveUp(socket.asks[0]);
    expect(socket.asks).toHaveLength(1);

    list("Late");
    expect(players()).toEqual(["Late"]);
    view.rerender(fields(false));
    view.rerender(fields(true));
    expect(socket.asks).toHaveLength(2);
    answer(socket.asks[1], "Bravo");
    expect(players()).toEqual(["Bravo"]);
    // Later still: older than what is here.
    list("Late");
    expect(players()).toEqual(["Bravo"]);
});

test.each([
    ["no answer in time", giveUp],
    // A handler that raised: acked all the same, with nothing.
    ["the server failed", (ask) => act(() => ask.ack(null))],
])("%s: what still wants the list asks again after a while", (_why, fail) => {
    connectedWith("Alpha");
    render(fields(true, true));
    tell("playerdb_changed", {});
    fail(socket.asks[0]);
    wait(ASK_RETRY_MS - 1);
    expect(socket.asks).toHaveLength(1);
    wait(1);
    expect(socket.asks).toHaveLength(2);

    fail(socket.asks[1]);
    wait(ASK_RETRY_MS);
    expect(socket.asks).toHaveLength(3);
    answer(socket.asks[2], "Bravo");
    expect(players()).toEqual(["Bravo"]);
    wait(10 * ASK_RETRY_MS);
    expect(socket.asks).toHaveLength(3);
});

test("after a failure a new change is not kept waiting, and no focus, no retry", () => {
    connectedWith("Alpha");
    const view = render(fields(true));
    tell("playerdb_changed", {});
    giveUp(socket.asks[0]);
    tell("playerdb_changed", {});
    expect(socket.asks).toHaveLength(2);

    giveUp(socket.asks[1]);
    view.rerender(fields(false));
    wait(10 * ASK_RETRY_MS);
    expect(socket.asks).toHaveLength(2);
});
