import React from "react";
import {useSelector} from "react-redux";
import {autonaPlayersSlice} from "./redux/autonaState";
import {autonaStore, ReduxState} from "./redux/store";
import socketConnection from "./websocketConnection";

// The player database in the store is read when a page needs it, not pushed:
// the whole list is some 700 KB for 2,500 players, and most changes come
// while nobody is choosing a name. The server only tells that it changed
// (`playerdb_changed`, ScoreboardPage/websocketInit); the list a page has
// stays shown until the newer one is here.

// How long an answer may take before the request counts as failed.
export const ASK_TIMEOUT_MS = 10000;
// After a failure, for what still wants the list. A new reason (a focus, a
// change) does not wait.
export const ASK_RETRY_MS = 5000;

// One request at a time, for every field and page that wants the list.
export function askForPlayers() {
    if (autonaStore.getState().autonaPlayers.askedVersion !== null) {
        return;
    }
    const {asked, answered, failed} = autonaPlayersSlice.actions;
    autonaStore.dispatch(asked());
    // Over the socket: GET /playerdb sorts the players, this keeps the
    // database's order. The list is the `playerdb` event, which comes before
    // the ack; the ack alone ends the request, so that no two are out at once
    // and an event cannot pass for the answer to another.
    socketConnection.instance().timeout(ASK_TIMEOUT_MS).emit(
        "playerdb", {}, (error: unknown, answer?: {ok?: boolean}) => {
            if (!error && typeof answer?.ok === "boolean") {
                // false: this connection may not read it (no access token).
                autonaStore.dispatch(answered());
                return;
            }
            // No ack in time, or the empty one of a handler that failed.
            console.error("the player database request failed", error);
            autonaStore.dispatch(failed());
        });
}

// Keeps the store's players current while `wanted` (a name field has the
// focus), and reads them once ahead of the first need: the first field to
// get the focus has its candidates at once.
export function useFreshPlayers(wanted: boolean) {
    const due = useSelector((state: ReduxState) => {
        const {initializing, version, loadedVersion} = state.autonaPlayers;
        return (wanted || initializing) && loadedVersion < version
            && state.websocketInfo.status === "connected"
            // Both: a change told while the list was on its way is asked for
            // again once that one is here.
            ? `${loadedVersion}/${version}` : null;
    });
    const failures = useSelector((state: ReduxState) =>
        state.autonaPlayers.failures);
    const failuresSeen = React.useRef(failures);
    React.useEffect(() => {
        const failed = failures !== failuresSeen.current;
        failuresSeen.current = failures;
        if (due === null) {
            return undefined;
        }
        if (!failed) {
            askForPlayers();
            return undefined;
        }
        const timer = setTimeout(askForPlayers, ASK_RETRY_MS);
        return () => clearTimeout(timer);
    }, [due, wanted, failures]);
}
