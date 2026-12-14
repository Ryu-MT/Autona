import React from "react";
import {useSelector} from "react-redux";
import {ToggleButton, ToggleButtonGroup} from "@mui/material";
import i18n from "../i18n/config";
import {ReduxState} from "../redux/store";
import {apiPut} from "../api";
import socketConnection from "../websocketConnection";
import {WRITE_OPTIONS, WRITE_TIMEOUT_MS, getWithRetry} from "../PanelShell/requests";
import {BattleFormat} from "../PanelShell/useBattleFormat";
import {Report} from "../AppShell/parts";
import {CardFrame, Note} from "../EventPage/Cards";

// The battle format card (ADR-005 S-final SF-5a-3's header segment, moved
// onto the Setup page): 1v1 / Team / Crew, PUT /api/v1/battle-format.

// What PUT /battle-format takes, and the labels shown (not translated, as
// the Qt segment's).
const FORMATS: [string, string][] = [
    ["singles", "1v1"], ["team", "Team"], ["crew", "Crew"]];

interface Envelope<T> {
    ok: boolean;
    data: T;
}

// Reads the battle format again on the Socket.IO notice `battle_format` and
// after a lost connection comes back (what was told meanwhile is not known).
// The newest read wins. Returns [what was read (null: nothing yet), read
// again].
export function useNoticedFormat(): [BattleFormat | null, () => void] {
    const [value, setValue] = React.useState<BattleFormat | null>(null);
    const [reads, setReads] = React.useState(0);
    const status = useSelector((root: ReduxState) => root.websocketInfo.status);
    const reread = React.useCallback(() => setReads((count) => count + 1), []);

    React.useEffect(() => {
        const socket = socketConnection.instance();
        socket.on("battle_format", reread);
        return () => {
            socket.off("battle_format", reread);
        };
    }, [reread]);

    const lastStatus = React.useRef(status);
    React.useEffect(() => {
        const was = lastStatus.current;
        lastStatus.current = status;
        if (status === "connected" && was !== "connected") {
            reread();
        }
    }, [status, reread]);

    React.useEffect(() => {
        let live = true;
        getWithRetry<Envelope<BattleFormat>>(
            "/api/v1/battle-format", () => live).then((body) => {
            if (live) {
                setValue(body.data);
            }
        }, (error) => {
            // What was read stays.
            if (live) {
                console.error(error);
            }
        });
        return () => {
            live = false;
        };
    }, [reads]);

    return [value, reread];
}

// The format chosen here: shown until the read after its answer (or a
// newer read, a notice's) says which is in force -- at most WRITE_TIMEOUT_MS
// after the answer, should that read fail. A later choice wins: an answer to
// an older one does nothing.
interface Chosen {
    format: string;
    id: number;
    // The read when the answer came; undefined: not answered yet.
    answeredAt?: BattleFormat | null;
}

export function FormatCard({report, read, reread}: {
    report: Report;
    read: BattleFormat | null;
    reread: () => void;
}) {
    const [chosen, setChosen] = React.useState<Chosen | null>(null);
    const latest = React.useRef(0);
    const lastRead = React.useRef(read);
    lastRead.current = read;
    const shown = chosen?.format ?? read?.format ?? null;

    React.useEffect(() => {
        if (chosen === null || chosen.answeredAt === undefined) {
            return undefined;
        }
        if (read !== chosen.answeredAt) {
            setChosen(null);
            return undefined;
        }
        const {id} = chosen;
        const timer = setTimeout(() => setChosen((current) => (
            current?.id === id ? null : current)), WRITE_TIMEOUT_MS);
        return () => clearTimeout(timer);
    }, [chosen, read]);

    const choose = (format: string | null) => {
        if (!format || format === shown) {
            return;
        }
        const id = ++latest.current;
        setChosen({format, id});
        apiPut("/api/v1/battle-format", {format}, WRITE_OPTIONS).then(
            () => {
                if (latest.current !== id) {
                    return;
                }
                setChosen((current) => (current?.id === id
                    ? {...current, answeredAt: lastRead.current} : current));
                reread();
            },
            (error: unknown) => {
                if (latest.current === id) {
                    setChosen(null);
                }
                report(error);
                reread();
            });
    };

    return (
        <CardFrame title={i18n.t("app_battle_format")}>
            <Note>{i18n.t("setup_format_note")}</Note>
            <ToggleButtonGroup
                exclusive
                size="small"
                value={shown}
                onChange={(_event, value: string | null) => choose(value)}
                aria-label={i18n.t("app_battle_format")}
                // The sidebar segment's look: the chosen one filled, the
                // others muted (color="primary" drew it dark red on dark).
                sx={{
                    "& .MuiToggleButton-root": {
                        color: "text.secondary",
                        "&.Mui-selected, &.Mui-selected:hover": {
                            bgcolor: "secondary.main",
                            color: "common.white",
                        },
                    },
                }}
            >
                {FORMATS.map(([format, label]) => (
                    <ToggleButton key={format} value={format}
                                  sx={{minWidth: 72}}>
                        {label}
                    </ToggleButton>
                ))}
            </ToggleButtonGroup>
        </CardFrame>
    );
}
