import React from "react";
import {useSelector} from "react-redux";
import {FormControlLabel, Switch} from "@mui/material";
import i18n from "../i18n/config";
import {ReduxState} from "../redux/store";
import {apiPost} from "../api";
import {WRITE_OPTIONS, WRITE_TIMEOUT_MS} from "../PanelShell/requests";
import {useAppStatus} from "../PanelShell/useAppStatus";
import {Refusal, Report} from "../AppShell/parts";

// The modded content switch (ADR-005 S-final SF-5a-3's header switch, moved
// under the game field of the Setup page's details card): the game loaded
// again with them on or off (POST /api/v1/game, modsActive).

interface GameState {
    game?: {
        codename?: unknown;
        mods_active?: unknown;
        has_modded_content?: unknown;
        // Whether a game is selected: false after the tournament is unset
        // although `codename` stays. Missing on an older server.
        selected?: unknown;
    };
}

const gameRefusal: Refusal = (status) => (
    status === 409 ? i18n.t("event_game_busy") : i18n.t("request_failed"));

// Shown only for a game that ships modded content (has_modded_content).
export function ModsSwitch({report}: {report: Report}) {
    const game = useSelector((root: ReduxState) =>
        (root.autonaState.autonaState as unknown as GameState).game) ?? {};
    const codename = typeof game.codename === "string" ? game.codename : "";
    // No game selected (the tournament was unset): no switch to show.
    if (game.selected === false || game.has_modded_content !== true
        || !codename) {
        return null;
    }
    return <ModsControl key={codename} codename={codename}
                        value={Boolean(game.mods_active)} report={report}/>;
}

// What the switch was turned to, held until the load it started is over:
// the state's mods_active changes only once the game has loaded again, which
// takes seconds. Over: the state's value changed, the write failed, the
// asset load (StatusService's assets_load job) was seen and is gone, or none
// was seen within WRITE_TIMEOUT_MS of the answer (a loader that tells no
// job). The newest turn is the one held.
interface HeldTurn {
    value: boolean;
    id: number;
    answered: boolean;
    sawLoad: boolean;
}

function ModsControl({codename, value, report}: {
    codename: string;
    value: boolean;
    report: Report;
}) {
    const {status} = useAppStatus();
    const loading = status.jobs.some((job) => job.code === "assets_load");
    const [held, setHeld] = React.useState<HeldTurn | null>(null);
    const latest = React.useRef(0);

    React.useEffect(() => {
        setHeld(null);
    }, [value]);

    React.useEffect(() => {
        if (held === null) {
            return undefined;
        }
        if (loading) {
            if (!held.sawLoad) {
                setHeld({...held, sawLoad: true});
            }
            return undefined;
        }
        if (!held.answered) {
            return undefined;
        }
        if (held.sawLoad) {
            setHeld(null);
            return undefined;
        }
        const {id} = held;
        const timer = setTimeout(() => setHeld((current) => (
            current?.id === id ? null : current)), WRITE_TIMEOUT_MS);
        return () => clearTimeout(timer);
    }, [held, loading]);

    const choose = (next: boolean) => {
        const id = ++latest.current;
        setHeld({value: next, id, answered: false, sawLoad: false});
        apiPost("/api/v1/game", {codename, modsActive: next}, WRITE_OPTIONS)
            .then(() => {
                setHeld((current) => (current?.id === id
                    ? {...current, answered: true} : current));
            }, (error: unknown) => {
                setHeld((current) => (current?.id === id ? null : current));
                report(error, gameRefusal);
            });
    };

    return (
        <FormControlLabel
            sx={{mx: 0}}
            control={<Switch size="small" checked={held ? held.value : value}
                             onChange={(event) => choose(event.target.checked)}/>}
            label={i18n.t("app_modded_content")}
        />
    );
}
