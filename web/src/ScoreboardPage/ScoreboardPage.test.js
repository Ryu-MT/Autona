import React from "react";
import {act, render} from "@testing-library/react";
import {Provider} from "react-redux";
import {autonaStore} from "../redux/store";
import {
    autonaPlayersSlice,
    websocketInfoSlice,
} from "../redux/autonaState";
import socketConnection from "../websocketConnection";
import ScoreboardPage from "./index";

// The browser's scoreboard (/scoreboard, /team) keeps the player database
// current without a focus: it waits for the first list, and sends a card's
// characters with the database's mains.

jest.mock("../websocketConnection", () => {
    const asks = [];
    const socket = {
        asks,
        connected: true,
        on: () => {},
        off: () => {},
        connect: () => {},
        emit: () => {},
        timeout: () => ({emit: (event, _payload, ack) => {
            asks.push({event, ack});
        }}),
    };
    return {__esModule: true, default: {instance: () => socket}};
});

test("the player database is read at once, and again after every change", () => {
    const {asks} = socketConnection.instance();
    const {changed, overwrite} = autonaPlayersSlice.actions;
    const {setStatus} = websocketInfoSlice.actions;
    render(<Provider store={autonaStore}><ScoreboardPage/></Provider>);
    expect(asks).toEqual([]);

    act(() => {
        autonaStore.dispatch(autonaPlayersSlice.actions.connected());
        autonaStore.dispatch(setStatus("connected"));
    });
    expect(asks.map(({event}) => event)).toEqual(["playerdb"]);
    act(() => {
        autonaStore.dispatch(overwrite({}));
        asks[0].ack(null, {ok: true});
    });
    expect(asks).toHaveLength(1);

    act(() => {
        autonaStore.dispatch(changed());
    });
    expect(asks).toHaveLength(2);
});
