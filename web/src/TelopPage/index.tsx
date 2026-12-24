import React from "react";
import {useSelector} from "react-redux";
import {Box, Button, Card, CardContent, Stack, Tab, Tabs, Typography} from "@mui/material";
import {OpenInNew} from "@mui/icons-material";
import i18n from "../i18n/config";
import {BACKEND_PORT} from "../env";
import {ReduxState} from "../redux/store";
import {apiGetJson, apiPatch, apiPost, apiPut} from "../api";
import {FeedbackProvider, showSnackbar} from "../ScoreboardPage/Feedback";
import {usePanelShell} from "../PanelShell/context";
import {
    getWithRetry, LOAD_ATTEMPTS, LOAD_RETRY_MS, useSerialRequests, WRITE_OPTIONS,
} from "../PanelShell/requests";
import {OBS_HOST} from "../CommentaryPage/SideCards";
import {UrlRow} from "../BoardPage/Cards";
import CommentsTab from "./CommentsTab";
import Fields, {Draft, draftBody, EMPTY_DRAFT, validDraft} from "./Fields";
import ItemList from "./ItemList";
import OnAirCard from "./OnAirCard";
import StyleCard from "./StyleCard";
import {
    DEFAULT_STYLE, errorKey, onAir, TelopData, TelopItem, TelopState, TelopStyle,
} from "./types";

// The Telop panel as a React page, /web/telop: free text put on the stream by
// the overlay layout/telop. What is on air comes from the state (`telop`); the
// registered ones, which the state does not carry, from GET /api/v1/telop. The
// second tab is the YouTube comments' (CommentsTab).

const OVERLAY_PATH = "/layout/telop/index.html";

// The page in a window of its own, to keep beside the scoreboard's: exactly
// what the desktop's view keeps to itself and opens its telop window for
// (_IsTelopWindowUrl in src/AutonaWebPanelHost.py). In a browser, a popup.
const WINDOW_URL = "/web/telop?window=1";
const WINDOW_NAME = "autona-telop";
const WINDOW_FEATURES = "popup,width=480,height=900";

// The popup opened, kept while the page is away (another panel).
let popup: Window | null = null;

// Without "noopener", unlike the app's other new windows: the popup is this
// server's own page, and it needs the opener. Only then does the browser give
// it a copy of this tab's sessionStorage, where the token of a page opened
// from another computer is (autonaToken.ts) -- the token is never in the URL
// -- and hand back the reference that brings the open one to the front.
// Opened again by its URL, it would be loaded again and lose what is typed.
// So a reference lost (this tab loaded again) is asked for by the name alone,
// which leaves an open popup as it is and makes an empty one otherwise.
// On the desktop the view makes no popup (the reference is a closed window's
// at once): every click asks again, by the exact URL, and the desktop fronts
// its window.
function openWindow(desktop: boolean) {
    if (desktop) {
        window.open(WINDOW_URL, WINDOW_NAME, WINDOW_FEATURES);
        return;
    }
    if (!popup || popup.closed) {
        popup = window.open("", WINDOW_NAME, WINDOW_FEATURES);
        if (popup?.location.href === "about:blank") {
            popup.location.replace(WINDOW_URL);
        }
    }
    popup?.focus();
}

type Envelope<T> = {ok: boolean; data: T};

function TelopContent() {
    const {language, desktop} = usePanelShell();
    const telop = useSelector((state: ReduxState) =>
        (state.autonaState.autonaState as unknown as {telop?: TelopState}).telop);
    // This page is the one in the window of its own.
    const windowed = new URLSearchParams(window.location.search).get("window") === "1";
    const [items, setItems] = React.useState<TelopItem[]>([]);
    // The listRevision `items` are at least as new as.
    const [listed, setListed] = React.useState(0);
    const [loadedStyle, setLoadedStyle] = React.useState<TelopStyle>(DEFAULT_STYLE);
    const [offset, setOffset] = React.useState(0);
    const [status, setStatus] = React.useState("loading");
    const [loads, setLoads] = React.useState(0);
    const [draft, setDraft] = React.useState<Draft>(EMPTY_DRAFT);
    const [registering, setRegistering] = React.useState(false);
    const [tab, setTab] = React.useState<"telop" | "comments">("telop");
    const serial = useSerialRequests();
    // What is on air has an order of its own: taking it down never waits for
    // the list.
    const onAirSerial = useSerialRequests();

    React.useEffect(() => {
        const previous = document.title;
        document.title = `Autona ${i18n.t("telop_title")}`;
        return () => {
            document.title = previous;
        };
    }, [language]);

    React.useEffect(() => {
        let live = true;
        setStatus("loading");
        getWithRetry<Envelope<TelopData>>("/api/v1/telop", () => live).then(({data}) => {
            if (live) {
                setItems(data.items);
                setListed(data.current.listRevision);
                setLoadedStyle(data.style);
                setOffset(data.now - Date.now());
                setStatus("ready");
            }
        }, (reason) => {
            console.error(reason);
            if (live) {
                setStatus(errorKey(reason, "telop_load_failed"));
            }
        });
        return () => {
            live = false;
        };
    }, [loads]);

    const reload = React.useCallback(() => setLoads((count) => count + 1), []);

    // Every write, in order. A failure is shown and passed on to the caller.
    const write = React.useCallback((request: () => Promise<string>, fallback: string,
                                      queue = serial) =>
        queue(request).then(
            (text) => JSON.parse(text).data,
            (error: unknown) => {
                console.error(error);
                const key = errorKey(error, fallback);
                showSnackbar(i18n.t(key), "error");
                // Gone elsewhere: the list shown is old.
                if (key === "telop_gone") {
                    reload();
                }
                throw error;
            }), [serial, reload]);

    // The list changed, here or elsewhere (another window or computer): read
    // it again, with nothing shown of it. In the writes' order, so that the
    // answer of a write is never followed by an older list. A failure keeps
    // the list shown; tried again, but not while the writes wait.
    const revision = telop?.listRevision;
    React.useEffect(() => {
        if (status !== "ready" || revision === undefined || revision === listed) {
            return undefined;
        }
        let live = true;
        let timer: ReturnType<typeof setTimeout> | undefined;
        const read = (attempt: number) => {
            serial(() => apiGetJson<Envelope<TelopData>>("/api/v1/telop")).then(({data}) => {
                if (live) {
                    setItems(data.items);
                    setListed(data.current.listRevision);
                }
            }, (reason) => {
                console.error(reason);
                if (live && attempt < LOAD_ATTEMPTS) {
                    timer = setTimeout(() => read(attempt + 1), LOAD_RETRY_MS * attempt);
                }
            });
        };
        read(1);
        return () => {
            live = false;
            clearTimeout(timer);
        };
    }, [status, revision, listed, serial]);

    const writeItems = React.useCallback(
        (request: () => Promise<string>) =>
            write(request, "telop_save_failed").then(setItems), [write]);
    const save = React.useCallback(
        (body: object) => writeItems(() => apiPut("/api/v1/telop/items", body, WRITE_OPTIONS)),
        [writeItems]);
    const remove = React.useCallback(
        (id: string) => writeItems(() => apiPost(
            "/api/v1/telop/items:delete", {id, confirm: true}, WRITE_OPTIONS)),
        [writeItems]);
    const reorder = React.useCallback(
        (order: string[]) => writeItems(() => apiPost(
            "/api/v1/telop/items:reorder", {order}, WRITE_OPTIONS)).catch((error) => {
            // Refused when the list changed elsewhere: read it again.
            reload();
            throw error;
        }),
        [writeItems, reload]);
    const show = React.useCallback((body: object) => {
        write(() => apiPost("/api/v1/telop:show", body, WRITE_OPTIONS), "request_failed",
              onAirSerial).catch(() => undefined);
    }, [write, onAirSerial]);
    const hide = React.useCallback(() => {
        write(() => apiPost("/api/v1/telop:hide", undefined, WRITE_OPTIONS), "request_failed",
              onAirSerial).catch(() => undefined);
    }, [write, onAirSerial]);
    const sendStyle = React.useCallback(
        (part: Partial<TelopStyle>) =>
            write(() => apiPatch("/api/v1/telop/style", part, WRITE_OPTIONS), "telop_save_failed")
                .then(setLoadedStyle),
        [write]);

    const register = async () => {
        setRegistering(true);
        try {
            await save(draftBody(draft));
            showSnackbar(i18n.t("telop_registered"), "success");
        } catch {
            // Told by write().
        } finally {
            setRegistering(false);
        }
    };

    const style = {...loadedStyle, ...telop?.style};
    const url = `http://${OBS_HOST}:${BACKEND_PORT}${OVERLAY_PATH}`;
    const composeTitle = i18n.t("telop_compose_title");
    const obsTitle = i18n.t("telop_obs_title");

    return (
        <Box component="main" sx={{p: 2, maxWidth: 720}}>
            <Stack spacing={2}>
                <Stack direction="row" alignItems="center" justifyContent="space-between">
                    <Typography variant="h6" component="h1">
                        {i18n.t("telop_title")}
                    </Typography>
                    {!windowed && (
                        <Button size="small" startIcon={<OpenInNew/>} onClick={() => openWindow(desktop)}>
                            {i18n.t("telop_open_window")}
                        </Button>
                    )}
                </Stack>
                {/* In its own window it stays in reach while the list scrolls. */}
                <Box sx={windowed ? {position: "sticky", top: 0, zIndex: "appBar",
                                     bgcolor: "background.default"} : undefined}>
                    <OnAirCard telop={telop} offset={offset} hide={hide} compact={windowed}
                               steady={tab === "comments"}/>
                </Box>
                {/* Both stay mounted: what is typed in one is there on coming back. */}
                <Tabs value={tab} onChange={(_event, next) => setTab(next)} variant="fullWidth">
                    <Tab value="telop" label={i18n.t("telop_title")}
                         id="telop-tab-telop" aria-controls="telop-panel-telop"/>
                    <Tab value="comments" label={i18n.t("telop_tab_comments")} sx={{textTransform: "none"}}
                         id="telop-tab-comments" aria-controls="telop-panel-comments"/>
                </Tabs>
                <div role="tabpanel" id="telop-panel-telop" aria-labelledby="telop-tab-telop"
                     hidden={tab !== "telop"}>
                    <Stack spacing={2}>
                        <Card variant="outlined" component="section" aria-label={composeTitle}>
                            <CardContent>
                                <Stack spacing={2}>
                                    <Typography variant="subtitle1" component="h2">
                                        {composeTitle}
                                    </Typography>
                                    <Fields draft={draft} change={setDraft}/>
                                    <Stack direction="row" spacing={1}>
                                        <Button variant="contained" disabled={!validDraft(draft)}
                                                onClick={() => show(draftBody(draft))}>
                                            {i18n.t("telop_show")}
                                        </Button>
                                        <Button variant="outlined" loading={registering}
                                                disabled={!validDraft(draft) || status !== "ready"}
                                                onClick={register}>
                                            {i18n.t("telop_register")}
                                        </Button>
                                    </Stack>
                                </Stack>
                            </CardContent>
                        </Card>
                        {/* The list's "live" mark follows the on-air rule too. */}
                        <LiveItemList
                            telop={telop} offset={offset}
                            items={items} status={status} reload={reload}
                            show={(id) => show({id})} save={save} remove={remove} reorder={reorder}
                        />
                        <StyleCard style={style} send={sendStyle}/>
                        {!windowed && <Card variant="outlined" component="section" aria-label={obsTitle}>
                            <CardContent>
                                <Stack spacing={1}>
                                    <Typography variant="subtitle1" component="h2">
                                        {obsTitle}
                                    </Typography>
                                    {[1, 2, 3].map((step) => (
                                        <Typography key={step} variant="body2">
                                            {`${step}. ${i18n.t(`telop_obs_step_${step}`)}`}
                                        </Typography>
                                    ))}
                                    <UrlRow label={i18n.t("telop_obs_url")} url={url}/>
                                </Stack>
                            </CardContent>
                        </Card>}
                    </Stack>
                </div>
                <div role="tabpanel" id="telop-panel-comments" aria-labelledby="telop-tab-comments"
                     hidden={tab !== "comments"}>
                    <CommentsTab shown={tab === "comments"} onAirSerial={onAirSerial}/>
                </div>
            </Stack>
        </Box>
    );
}

// The list, drawn again when the time of what is on air is up.
function LiveItemList({telop, offset, ...props}: {
    telop: TelopState | undefined;
    offset: number;
} & Omit<React.ComponentProps<typeof ItemList>, "onAirId">) {
    const [, expired] = React.useState(0);
    const now = Date.now() + offset;
    const live = onAir(telop, now);
    const end = live && telop && telop.seconds > 0
        ? telop.shownAt + telop.seconds * 1000 : 0;

    React.useEffect(() => {
        if (!end) {
            return undefined;
        }
        const timer = setTimeout(() => expired((count) => count + 1),
                                 Math.max(0, end - (Date.now() + offset)) + 20);
        return () => clearTimeout(timer);
    }, [end, offset]);

    return <ItemList {...props} onAirId={live ? telop?.id ?? "" : ""}/>;
}

export default function TelopPage() {
    return (
        <FeedbackProvider>
            <TelopContent/>
        </FeedbackProvider>
    );
}
