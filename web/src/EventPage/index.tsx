import React from "react";
import {useSelector} from "react-redux";
import {
    Alert,
    Box,
    Button,
    CircularProgress,
    Typography,
} from "@mui/material";
import i18n from "../i18n/config";
import {ReduxState} from "../redux/store";
import {
    apiDelete,
    apiErrorCode,
    apiErrorStatus,
    apiGetBlob,
    apiPatch,
    apiPost,
    apiPut,
} from "../api";
import {showSnackbar} from "../ScoreboardPage/Feedback";
import socketConnection from "../websocketConnection";
import {
    WRITE_OPTIONS,
    WRITE_TIMEOUT_MS,
    getWithRetry,
    useSerialRequests,
    withDeadline,
} from "../PanelShell/requests";
import {
    IMAGE_UPLOAD_MAX_BYTES,
    UPLOAD_TIMEOUT_MS,
    orgImagePath,
    readDataUrl,
} from "../PanelShell/imageUpload";
import {ColorKind} from "../CommentaryPage/SideCards";
import {
    ColorsCard,
    GameEntry,
    HiveeKeyStatus,
    InfoCard,
    isHiveeEventUrl,
    InfoFields,
    MediaCard,
    MediaKind,
    TournamentCard,
    TournamentLoad,
    TournamentMedia,
    readLoad,
} from "./Cards";

// The tournament half of the Setup page (ADR-005 S4g; the 大会情報 panel's
// page until the Setup page took it in, SetupPage/index.tsx): the start.gg
// tournament, its details, its colours and its icon / banner. The page puts
// its battle format card after the tournament card and its modded content
// switch under the game (the two slots). It writes through
// /api/v1 only -- core's TournamentService / TournamentInfoService /
// TournamentMediaService / ColorService do the work -- and renders the
// state it gets over Socket.IO (tournamentInfo.*, game): the tournament's
// URL and how its set / clear is going too (tournamentInfo.url / load,
// S4g review M1), whoever set it -- the page, the sidebar, another client,
// the launch's restore. Only the game list is read (GET /api/v1/games):
// when the page opens, when the state's game changes (a game loaded) and
// when the page is on screen again -- and, for a Hivee tournament, whether
// an API key is saved for its site (GET /api/v1/tournament's hiveeKey; the
// key is never read back), when the tournament's URL or load changes.

interface Envelope<T> {
    ok: boolean;
    data: T;
}

interface EventState {
    stream?: {orgIconVersion?: number};
    tournamentInfo?: Partial<Record<keyof InfoFields, unknown>> & {
        themeColor?: string;
        accentColor?: string;
        logoVersion?: number;
        bannerVersion?: number;
        media?: Partial<TournamentMedia>;
        url?: unknown;
        load?: Partial<TournamentLoad>;
    };
    // selected: false once the tournament is unset (the codename stays);
    // missing on an older server.
    game?: {codename?: string | null; selected?: boolean};
}

function version(value: unknown): number {
    return typeof value === "number" ? value : 0;
}

function readMedia(raw: Partial<TournamentMedia> | undefined): TournamentMedia {
    const media = raw && typeof raw === "object" ? raw : {};
    return {
        status: media.status ?? "idle",
        error: typeof media.error === "string" ? media.error : "",
        revision: version(media.revision),
    };
}

// PATCH /api/v1/colors/tournament: a colour or two, or back to the
// defaults.
type ColorsBody = Partial<Record<ColorKind, string>> | {reset: true};

// What a refused write says; null: nothing (the caller tells it). `code`
// is /api/v1's error code (CONFLICT, NOT_READY, ...).
type Refusal = (status: number | undefined,
                code: string | undefined) => string | null;

// `formatCard` goes after the tournament card, `modsSwitch` right under the
// game field: the Setup page's, which has the state they read and the way to
// tell a failure. Only the cards are drawn (no <main> of its own).
export function EventContent({formatCard, modsSwitch}: {
    formatCard?: React.ReactNode;
    modsSwitch?: React.ReactNode;
}) {
    const state = useSelector((root: ReduxState) =>
        root.autonaState.autonaState as unknown as EventState);
    const info = state.tournamentInfo ?? {};
    const media = readMedia(info.media);
    const load = readLoad(info.load);
    const url = typeof info.url === "string" ? info.url : "";
    const game = state.game;
    const [games, setGames] = React.useState<Record<string, GameEntry> | null>(null);
    const gamesRead = React.useRef(false);
    const [loadFailed, setLoadFailed] = React.useState(false);
    // Bumped to read the game list again (the reload button, the page on
    // screen again).
    const [loads, setLoads] = React.useState(0);
    // A set / clear of this page's: not answered yet, then -- answered --
    // the revision of tournamentInfo.load it was published at, until the
    // state the page has reaches it (at most WRITE_TIMEOUT_MS: a state that
    // never comes does not hold the buttons for ever).
    const [requesting, setRequesting] = React.useState(false);
    const [awaiting, setAwaiting] = React.useState<number | null>(null);
    // The revision of the last one's answer (kept after the state reached
    // it): the load the buttons stay busy for while it runs.
    const [sent, setSent] = React.useState<number | null>(null);
    // A refusal for want of the access token (another computer opened the
    // page without it) is told once: every write after it is refused too.
    const toldToken = React.useRef(false);
    const serial = useSerialRequests();
    const mounted = React.useRef(true);
    // GET /api/v1/tournament's hiveeKey (null: no Hivee URL, or not read).
    const [hiveeKey, setHiveeKey] = React.useState<HiveeKeyStatus | null>(
        null);

    React.useEffect(() => {
        mounted.current = true;
        return () => {
            mounted.current = false;
        };
    }, []);

    // The game list (S4g review L8): read again when the state's game
    // changes (a game loaded) and when the page is on screen again (the
    // desktop's view shown again, a browser tab back) -- a rescan alone
    // writes no state, so a game added meanwhile shows then. A list read
    // once went stale. The newest read wins.
    React.useEffect(() => {
        const shown = () => {
            if (document.visibilityState === "visible") {
                setLoads((count) => count + 1);
            }
        };
        document.addEventListener("visibilitychange", shown);
        return () => document.removeEventListener("visibilitychange", shown);
    }, []);

    // The list is read again on Socket.IO's `games_changed` (a game added,
    // removed, rescanned) and once a lost connection is back (what was told
    // meanwhile is not known). The newest read wins (the effect below).
    const socketStatus = useSelector(
        (root: ReduxState) => root.websocketInfo.status);
    const lastSocketStatus = React.useRef(socketStatus);
    React.useEffect(() => {
        const reread = () => setLoads((count) => count + 1);
        const socket = socketConnection.instance();
        socket.on("games_changed", reread);
        return () => {
            socket.off("games_changed", reread);
        };
    }, []);
    React.useEffect(() => {
        const was = lastSocketStatus.current;
        lastSocketStatus.current = socketStatus;
        if (socketStatus === "connected" && was !== "connected") {
            setLoads((count) => count + 1);
        }
    }, [socketStatus]);

    React.useEffect(() => {
        let live = true;
        getWithRetry<Envelope<Record<string, GameEntry>>>(
            "/api/v1/games", () => live)
            .then((body) => {
                if (live) {
                    gamesRead.current = true;
                    setGames(body.data ?? {});
                }
            }, (error) => {
                console.error(error);
                // A list read already stays (a reread failing is no reason
                // to take the page away).
                if (live && !gamesRead.current) {
                    setLoadFailed(true);
                }
            });
        return () => {
            live = false;
        };
    }, [loads, game]);

    // Whether a Hivee API key is saved for the tournament's site: read for a
    // Hivee tournament only (a start.gg one's page reads nothing but the
    // games), again whenever the URL or its load changes (a save / delete
    // loads the tournament again). The newest read wins.
    React.useEffect(() => {
        let live = true;
        if (!isHiveeEventUrl(url)) {
            setHiveeKey(null);
            return undefined;
        }
        getWithRetry<Envelope<{hiveeKey?: HiveeKeyStatus | null}>>(
            "/api/v1/tournament", () => live)
            .then((body) => {
                if (live) {
                    setHiveeKey(body.data?.hiveeKey ?? null);
                }
            }, (error) => {
                console.error(error);
            });
        return () => {
            live = false;
        };
    }, [url, load.revision]);

    const reload = React.useCallback(() => {
        setLoadFailed(false);
        setLoads((count) => count + 1);
    }, []);

    // A failed request told: the token once, else what `refusal` makes of
    // its status and code (or the generic failure).
    const report = React.useCallback((error: unknown, refusal?: Refusal) => {
        console.error(error);
        const status = apiErrorStatus(error);
        if (status === 401 || status === 403) {
            if (!toldToken.current) {
                toldToken.current = true;
                showSnackbar(i18n.t("stream_token_required"), "error");
            }
        } else {
            const message = refusal ? refusal(status, apiErrorCode(error))
                : i18n.t("request_failed");
            if (message) {
                showSnackbar(message, "error");
            }
        }
    }, []);

    const write = React.useCallback(<T,>(request: () => Promise<T>,
                                         refusal?: Refusal) =>
        serial(request).catch((error: unknown) => {
            report(error, refusal);
            throw error;
        }), [serial, report]);

    // ── the tournament ──

    const tournamentRefusal: Refusal = React.useCallback((status) => {
        if (status === 400) {
            return i18n.t("event_url_invalid");
        }
        if (status === 409) {
            return i18n.t("event_busy");
        }
        return i18n.t("request_failed");
    }, []);

    // The page's own set / clear is in the state once tournamentInfo.load
    // reaches the revision the 202 named (published before the 202, S4g
    // review M1): until then the buttons stay busy, so the previous
    // request's result is never taken for this one's.
    React.useEffect(() => {
        if (awaiting === null) {
            return undefined;
        }
        if (load.revision >= awaiting) {
            setAwaiting(null);
            return undefined;
        }
        const timer = setTimeout(() => setAwaiting(null), WRITE_TIMEOUT_MS);
        return () => clearTimeout(timer);
    }, [awaiting, load.revision]);

    // Accepted (202): how it goes is the state's tournamentInfo.load. A
    // Hivee API key's save / delete answers its status too.
    // Whether the request was accepted.
    const run = React.useCallback((request: () => Promise<string>,
                                   refusal: Refusal = tournamentRefusal,
    ): Promise<boolean> => {
        setRequesting(true);
        return write(request, refusal).then((text) => {
            if (!mounted.current) {
                return true;
            }
            const data = (JSON.parse(text) as Envelope<{
                loadRevision?: unknown;
                hiveeKey?: HiveeKeyStatus | null;
            }>).data;
            if (data && data.hiveeKey !== undefined) {
                setHiveeKey(data.hiveeKey);
            }
            const revision = data?.loadRevision;
            setAwaiting(typeof revision === "number" ? revision : null);
            setSent(typeof revision === "number" ? revision : null);
            setRequesting(false);
            return true;
        }, () => {
            if (mounted.current) {
                setRequesting(false);
            }
            return false;
        });
    }, [write, tournamentRefusal]);

    const setTournament = React.useCallback(
        (target: string, flags: {force?: boolean; fetchMedia?: boolean}) => {
            void run(() => apiPost("/api/v1/tournament",
                                   {url: target, ...flags}, WRITE_OPTIONS));
        }, [run]);
    const clearTournament = React.useCallback(() => {
        void run(() => apiDelete("/api/v1/tournament", WRITE_OPTIONS));
    }, [run]);

    // 400: no key's shape; 409: the tournament is no Hivee one any more,
    // settings.json cannot be written, or a load is being handed over.
    const keyRefusal: Refusal = React.useCallback((status) => (
        status === 400 ? i18n.t("event_hivee_key_invalid")
            : i18n.t("request_failed")), []);
    const saveHiveeKey = React.useCallback(
        (key: string) => run(() => apiPut("/api/v1/tournament/hivee-key",
                                          {key}, WRITE_OPTIONS), keyRefusal),
        [run, keyRefusal]);
    const clearHiveeKey = React.useCallback(() => {
        void run(() => apiDelete("/api/v1/tournament/hivee-key",
                                 WRITE_OPTIONS), keyRefusal);
    }, [run, keyRefusal]);

    // ── the details ──

    const sendField = React.useCallback(
        (fields: Partial<InfoFields>) => write(
            () => apiPatch("/api/v1/tournament/info", fields, WRITE_OPTIONS),
            (status) => (status === 400 && "startAtDate" in fields
                ? i18n.t("event_date_invalid")
                : i18n.t("request_failed"))),
        [write]);
    const refuseEntrants = React.useCallback(() => {
        showSnackbar(i18n.t("event_entrants_invalid"), "error");
    }, []);
    const chooseGame = React.useCallback(
        (codename: string) => write(
            () => apiPost("/api/v1/game", {codename}, WRITE_OPTIONS),
            (status) => (status === 409 ? i18n.t("event_game_busy")
                : i18n.t("request_failed"))),
        [write]);

    // ── the colours ──

    const sendColors = React.useCallback(
        (colors: ColorsBody) => write(
            () => apiPatch("/api/v1/colors/tournament", colors,
                           WRITE_OPTIONS)),
        [write]);
    const resetColors = React.useCallback(() => {
        sendColors({reset: true}).catch(() => undefined);
    }, [sendColors]);

    // ── the icon / banner ──

    const orgIconVersion = version(state.stream?.orgIconVersion);
    const [applyingOrgIcon, setApplyingOrgIcon] = React.useState(false);

    const upload = React.useCallback((kind: MediaKind, file: Blob) => {
        const tooLarge = () => i18n.t("stream_org_too_large",
                                      {max: IMAGE_UPLOAD_MAX_BYTES / 1024 / 1024});
        if (file.size > IMAGE_UPLOAD_MAX_BYTES) {
            showSnackbar(tooLarge(), "error");
            return;
        }
        const refusal: Refusal = (status) => {
            if (status === 413) {
                return tooLarge();
            }
            if (status === 400) {
                return i18n.t("stream_org_invalid");
            }
            if (status === 500) {
                return i18n.t("event_media_save_failed");
            }
            return i18n.t("request_failed");
        };
        // Not one of the queued writes (up to a minute on the LAN): the
        // preview follows the version the import publishes.
        return withDeadline(async () => apiPut(
            `/api/v1/tournament/media/${kind}`,
            {image: await readDataUrl(file)},
            {timeoutMs: UPLOAD_TIMEOUT_MS}), UPLOAD_TIMEOUT_MS)
            .catch((error: unknown) => report(error, refusal));
    }, [report]);

    const applyOrgIcon = React.useCallback(async () => {
        setApplyingOrgIcon(true);
        try {
            const icon = await apiGetBlob(orgImagePath("icon", orgIconVersion));
            await upload("icon", icon);
        } catch (error) {
            report(error, () => i18n.t("event_media_org_icon_failed"));
        } finally {
            setApplyingOrgIcon(false);
        }
    }, [orgIconVersion, report, upload]);

    const fetchMedia = React.useCallback(() => {
        // Accepted (202): the run reports itself in tournamentInfo.media.
        // 409: one is running for this tournament already (CONFLICT), or
        // none is loaded (NOT_READY) -- told by the answer's code, not by
        // the state the page has (S4g review L5).
        write(() => apiPost("/api/v1/tournament/media/fetch", {},
                            WRITE_OPTIONS),
              (status, code) => {
                  if (status !== 409) {
                      return i18n.t("request_failed");
                  }
                  return code === "NOT_READY"
                      ? i18n.t("event_media_no_tournament") : null;
              })
            .then((text) => {
                const queued = (JSON.parse(String(text)) as
                    Envelope<{queued?: boolean}>).data?.queued;
                if (queued) {
                    showSnackbar(i18n.t("event_media_queued"), "info");
                }
            }, (error: unknown) => {
                if (apiErrorStatus(error) === 409
                        && apiErrorCode(error) !== "NOT_READY") {
                    showSnackbar(i18n.t("event_media_running"), "info");
                }
            });
    }, [write]);

    const resetMedia = React.useCallback(() => {
        write(() => apiDelete("/api/v1/tournament/media", WRITE_OPTIONS),
              (status) => (status === 500 ? i18n.t("event_media_save_failed")
                  : i18n.t("request_failed")))
            .catch(() => undefined);
    }, [write]);

    // The battle format card does not wait for the game list: it is drawn
    // while the list is loading or failed too.
    if (loadFailed) {
        return (
            <>
                <Alert
                    severity="error"
                    action={
                        <Button color="inherit" size="small" onClick={reload}>
                            {i18n.t("event_reload")}
                        </Button>
                    }
                >
                    {i18n.t("event_load_failed")}
                </Alert>
                {formatCard}
            </>
        );
    }
    if (!games) {
        return (
            <>
                <Box sx={{display: "flex", gap: 1, alignItems: "center"}}>
                    <CircularProgress size={20}/>
                    <Typography>{i18n.t("event_loading")}</Typography>
                </Box>
                {formatCard}
            </>
        );
    }

    return (
        <>
            <TournamentCard
                url={url}
                load={load}
                waiting={requesting || awaiting !== null}
                sent={sent}
                setTournament={setTournament}
                clear={clearTournament}
                hiveeKey={hiveeKey}
                saveHiveeKey={saveHiveeKey}
                clearHiveeKey={clearHiveeKey}
            />
            {formatCard}
            <InfoCard
                info={info}
                games={games}
                game={game?.selected === false ? ""
                    : game?.codename ?? ""}
                sendField={sendField}
                chooseGame={chooseGame}
                refuseEntrants={refuseEntrants}
                belowGame={modsSwitch}
            />
            <ColorsCard
                theme={typeof info.themeColor === "string"
                    ? info.themeColor : ""}
                accent={typeof info.accentColor === "string"
                    ? info.accentColor : ""}
                send={sendColors}
                reset={resetColors}
            />
            <MediaCard
                logoVersion={version(info.logoVersion)}
                bannerVersion={version(info.bannerVersion)}
                media={media}
                hivee={isHiveeEventUrl(url)}
                upload={upload}
                fetch={fetchMedia}
                applyOrgIcon={orgIconVersion > 0 ? applyOrgIcon : undefined}
                applyingOrgIcon={applyingOrgIcon}
                reset={resetMedia}
            />
        </>
    );
}
