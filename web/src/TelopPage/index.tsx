import React from "react";
import {useSelector} from "react-redux";
import {Box, Button, Card, CardContent, Stack, Typography} from "@mui/material";
import i18n from "../i18n/config";
import {BACKEND_PORT} from "../env";
import {ReduxState} from "../redux/store";
import {apiPatch, apiPost, apiPut} from "../api";
import {FeedbackProvider, showSnackbar} from "../ScoreboardPage/Feedback";
import {usePanelShell} from "../PanelShell/context";
import {getWithRetry, useSerialRequests, WRITE_OPTIONS} from "../PanelShell/requests";
import {OBS_HOST} from "../CommentaryPage/SideCards";
import {UrlRow} from "../BoardPage/Cards";
import Fields, {Draft, draftBody, EMPTY_DRAFT, validDraft} from "./Fields";
import ItemList from "./ItemList";
import OnAirCard from "./OnAirCard";
import StyleCard from "./StyleCard";
import {
    DEFAULT_STYLE, errorKey, onAir, TelopData, TelopItem, TelopState, TelopStyle,
} from "./types";

// The Telop panel as a React page, /web/telop: free text put on the stream by
// the overlay layout/telop. What is on air comes from the state (`telop`); the
// registered ones, which the state does not carry, from GET /api/v1/telop.

const OVERLAY_PATH = "/layout/telop/index.html";

type Envelope<T> = {ok: boolean; data: T};

function TelopContent() {
    const {language} = usePanelShell();
    const telop = useSelector((state: ReduxState) =>
        (state.autonaState.autonaState as unknown as {telop?: TelopState}).telop);
    const [items, setItems] = React.useState<TelopItem[]>([]);
    const [loadedStyle, setLoadedStyle] = React.useState<TelopStyle>(DEFAULT_STYLE);
    const [offset, setOffset] = React.useState(0);
    const [status, setStatus] = React.useState("loading");
    const [loads, setLoads] = React.useState(0);
    const [draft, setDraft] = React.useState<Draft>(EMPTY_DRAFT);
    const [registering, setRegistering] = React.useState(false);
    const serial = useSerialRequests();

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
    const write = React.useCallback((request: () => Promise<string>, fallback: string) =>
        serial(request).then(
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
        write(() => apiPost("/api/v1/telop:show", body, WRITE_OPTIONS), "request_failed")
            .catch(() => undefined);
    }, [write]);
    const hide = React.useCallback(() => {
        write(() => apiPost("/api/v1/telop:hide", undefined, WRITE_OPTIONS), "request_failed")
            .catch(() => undefined);
    }, [write]);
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
                <Typography variant="h6" component="h1">
                    {i18n.t("telop_title")}
                </Typography>
                <OnAirCard telop={telop} offset={offset} hide={hide}/>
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
                <Card variant="outlined" component="section" aria-label={obsTitle}>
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
                </Card>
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
