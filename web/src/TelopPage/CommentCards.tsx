import React from "react";
import {
    Alert, Box, Button, Card, CardContent, Link, MenuItem, Stack, TextField, Typography,
} from "@mui/material";
import i18n from "../i18n/config";
import {ColorRow} from "../CommentaryPage/SideCards";
import {useStateChoice} from "../PanelShell/useStateChoice";
import {validSeconds} from "./Fields";
import {Choice} from "./StyleCard";
import {POSITIONS, SECONDS_MAX} from "./types";
import {
    CommentSettings, CommentSettingsPart, CommentsData, CommentStyle, DEFAULT_SECONDS,
    HOURS_MAX, HOURS_MIN, intervalOf, QUOTA_UNITS, validHours, watchUrl,
} from "./commentTypes";

// The cards around the YouTube comments: the reading and its state, the API
// key, and how the comments are read and look.

const LIBRARY_URL = "https://console.cloud.google.com/apis/library/youtube.googleapis.com";
const CREDENTIALS_URL = "https://console.cloud.google.com/apis/credentials";

// ── the reading ──

function statusAlert(data: CommentsData) {
    if (data.retrying && data.status !== "paused") {
        return {severity: "warning", text: "telop_comments_retrying"} as const;
    }
    switch (data.status) {
        case "paused":
            return {severity: "warning", text: "telop_comments_status_paused"} as const;
        case "error":
            return {severity: "error", text: `telop_comments_error_${data.code}`} as const;
        case "running":
            return {severity: "success", text: "telop_comments_status_running"} as const;
        default:
            return {severity: "info", text: `telop_comments_status_${data.status}`} as const;
    }
}

export function ReadingCard({data, failed, start, act}: {
    data: CommentsData;
    // The message's key while this app's server cannot be read ("": it can).
    failed: string;
    // The message's key of a refusal, "" once it was taken.
    start: (url: string) => Promise<string>;
    act: (name: "pause" | "resume" | "stop") => void;
}) {
    // Until something is typed: the stream read last.
    const [typed, setTyped] = React.useState<string | null>(null);
    const [refused, setRefused] = React.useState(false);
    const url = typed ?? (data.video.id ? watchUrl(data.video.id) : "");
    const reading = ["starting", "running", "paused"].includes(data.status);
    const alert = failed ? {severity: "warning", text: failed} as const : statusAlert(data);
    const title = i18n.t("telop_comments_reading_title");

    return (
        <Card variant="outlined" component="section" aria-label={title}>
            <CardContent>
                <Stack spacing={2}>
                    <Typography variant="subtitle1" component="h2">
                        {title}
                    </Typography>
                    <TextField
                        size="small" fullWidth value={url} disabled={reading}
                        label={i18n.t("telop_comments_url")}
                        error={refused}
                        helperText={i18n.t(refused ? "telop_comments_url_invalid"
                            : "telop_comments_url_hint")}
                        onChange={(event) => {
                            setTyped(event.target.value);
                            setRefused(false);
                        }}
                    />
                    <Stack direction="row" flexWrap="wrap" sx={{gap: 1}}>
                        {!reading && (
                            <Button variant="contained" disabled={!url.trim() || !data.keySet}
                                    onClick={() => {
                                        void start(url).then((key) => {
                                            setRefused(key === "telop_comments_url_invalid");
                                            // Then the stream's own URL shows.
                                            if (!key) {
                                                setTyped(null);
                                            }
                                        });
                                    }}>
                                {i18n.t("telop_comments_start")}
                            </Button>
                        )}
                        {reading && (data.status === "paused" ? (
                            <Button variant="contained" onClick={() => act("resume")}>
                                {i18n.t("telop_comments_resume")}
                            </Button>
                        ) : (
                            <Button variant="contained" color="warning" onClick={() => act("pause")}>
                                {i18n.t("telop_comments_pause")}
                            </Button>
                        ))}
                        {reading && (
                            <Button variant="outlined" onClick={() => act("stop")}>
                                {i18n.t("telop_comments_stop")}
                            </Button>
                        )}
                    </Stack>
                    {/* Always there, at one height: the lists below stay where
                        they are when it changes. */}
                    <Alert severity={alert.severity}
                           variant={data.status === "paused" ? "filled" : "standard"}
                           sx={{height: 112, overflowY: "auto"}}>
                        <Typography variant="body2" fontWeight={data.status === "paused" ? 700 : 400}>
                            {i18n.t(alert.text)}
                        </Typography>
                        {data.gap && (
                            <Typography variant="body2">
                                {i18n.t("telop_comments_gap")}
                            </Typography>
                        )}
                        {data.video.title && (
                            <Typography variant="caption" component="p" noWrap>
                                {data.video.title}
                            </Typography>
                        )}
                    </Alert>
                    <Typography variant="body2" color="text.secondary">
                        {i18n.t("telop_comments_usage", {
                            seconds: data.interval,
                            used: data.usedUnits.toLocaleString("en-US"),
                            quota: QUOTA_UNITS.toLocaleString("en-US"),
                        })}
                    </Typography>
                </Stack>
            </CardContent>
        </Card>
    );
}

// ── the API key ──

export function KeyFields({data, save, remove}: {
    data: CommentsData;
    save: (key: string) => void;
    remove: () => void;
}) {
    const [typed, setTyped] = React.useState("");
    if (!data.keySupported) {
        return (
            <Typography variant="body2">{i18n.t("telop_comments_key_unsupported")}</Typography>
        );
    }
    return (
        <Stack spacing={1}>
            {([[1, null], [2, LIBRARY_URL], [3, CREDENTIALS_URL], [4, null]] as const).map(
                ([step, href]) => (
                    <Typography key={step} variant="body2">
                        {`${step}. `}
                        {href ? (
                            <Link href={href} target="_blank" rel="noopener noreferrer">
                                {i18n.t(`telop_comments_key_step_${step}`)}
                            </Link>
                        ) : i18n.t(`telop_comments_key_step_${step}`)}
                    </Typography>
                ))}
            <TextField
                size="small" fullWidth type="password" autoComplete="off"
                label={i18n.t("telop_comments_key")} value={typed}
                helperText={i18n.t(data.keySet ? "telop_comments_key_saved"
                    : "telop_comments_key_none")}
                onChange={(event) => setTyped(event.target.value)}
            />
            <Stack direction="row" flexWrap="wrap" sx={{gap: 1}}>
                <Button variant="outlined" disabled={!typed.trim()}
                        onClick={() => {
                            // Kept nowhere once sent, refused or not.
                            save(typed.trim());
                            setTyped("");
                        }}>
                    {i18n.t("telop_comments_key_save")}
                </Button>
                {data.keySet && (
                    <Button variant="outlined" color="error" onClick={remove}>
                        {i18n.t("telop_comments_key_delete")}
                    </Button>
                )}
            </Stack>
        </Stack>
    );
}

export function KeyCard(props: React.ComponentProps<typeof KeyFields>) {
    const title = i18n.t("telop_comments_key_title");
    return (
        <Card variant="outlined" component="section" aria-label={title}>
            <CardContent>
                <Stack spacing={1}>
                    <Typography variant="subtitle1" component="h2">{title}</Typography>
                    <Typography variant="body2">{i18n.t("telop_comments_key_intro")}</Typography>
                    <KeyFields {...props}/>
                </Stack>
            </CardContent>
        </Card>
    );
}

// ── the settings ──

type Send = (part: CommentSettingsPart) => Promise<unknown>;

// Sent when the field is left, or on Enter: a number half typed is a number too.
function NumberField({label, value, send, valid, hint, limits}: {
    label: string;
    value: number;
    send: (value: number) => Promise<unknown>;
    valid: (text: string) => boolean;
    hint: (text: string, valid: boolean) => string;
    limits: {min: number; max: number; step: number};
}) {
    // null: nothing typed, the saved one shows.
    const [typed, setTyped] = React.useState<string | null>(null);
    // Sent and not answered yet: leaving the field does not send it again.
    const sent = React.useRef<string | null>(null);
    const text = typed ?? String(value);
    const good = valid(text);
    const commit = () => {
        if (typed === null || typed === sent.current) {
            return;
        }
        if (!good || Number(typed) === value) {
            setTyped(null);
            return;
        }
        // It stays until it is answered, unless more is typed by then.
        sent.current = typed;
        const answered = () => {
            sent.current = null;
            setTyped((current) => (current === typed ? null : current));
        };
        send(Number(typed)).then(answered, answered);
    };
    return (
        <TextField size="small" fullWidth type="number" label={label} value={text}
                   error={!good} helperText={hint(text, good)} slotProps={{htmlInput: limits}}
                   onChange={(event) => setTyped(event.target.value)}
                   onBlur={commit}
                   onKeyDown={(event) => {
                       if (event.key === "Enter" && !event.nativeEvent.isComposing) {
                           commit();
                       }
                   }}/>
    );
}

function HoursField({hours, send}: {hours: number; send: Send}) {
    return (
        <NumberField
            label={i18n.t("telop_comments_hours")} value={hours} valid={validHours}
            send={(next) => send({hours: next})}
            limits={{min: HOURS_MIN, max: HOURS_MAX, step: 0.5}}
            hint={(text, valid) => (valid
                ? i18n.t("telop_comments_hours_interval", {seconds: intervalOf(Number(text))})
                : i18n.t("telop_comments_hours_hint", {min: HOURS_MIN, max: HOURS_MAX}))}
        />
    );
}

function SecondsField({seconds, send}: {seconds: number; send: Send}) {
    return (
        <NumberField
            label={i18n.t("telop_comments_seconds")} value={seconds}
            valid={(text) => validSeconds(text) && Number(text) > 0}
            send={(next) => send({seconds: next})}
            limits={{min: 1, max: SECONDS_MAX, step: 1}}
            hint={() => i18n.t("telop_comments_seconds_hint", {max: SECONDS_MAX})}
        />
    );
}

export function SettingsCard({settings, send, children}: {
    settings: CommentSettings;
    send: Send;
    // The API key's part, once there is a key.
    children?: React.ReactNode;
}) {
    const {style} = settings;
    const lastSeconds = React.useRef(DEFAULT_SECONDS);
    if (settings.seconds > 0) {
        lastSeconds.current = settings.seconds;
    }
    const [ends, chooseEnds] = useStateChoice(
        settings.seconds > 0 ? "auto" : "manual",
        (next) => send({seconds: next === "auto" ? lastSeconds.current : 0}));
    const [look, chooseLook] = useStateChoice(
        style.same ? "same" : "own", (next) => send({style: {same: next === "same"}}));
    const sendStyle = (part: Partial<CommentStyle>) => send({style: part});
    const title = i18n.t("telop_comments_settings_title");

    return (
        <Card variant="outlined" component="section" aria-label={title}>
            <CardContent>
                <Stack spacing={2}>
                    <Typography variant="subtitle1" component="h2">{title}</Typography>
                    <HoursField hours={settings.hours} send={send}/>
                    <TextField select size="small" fullWidth value={ends}
                               label={i18n.t("telop_comments_ends")}
                               onChange={(event) => chooseEnds(event.target.value)}>
                        <MenuItem value="auto">{i18n.t("telop_comments_ends_auto")}</MenuItem>
                        <MenuItem value="manual">{i18n.t("telop_comments_ends_manual")}</MenuItem>
                    </TextField>
                    {settings.seconds > 0 && (
                        <SecondsField seconds={settings.seconds} send={send}/>
                    )}
                    <TextField select size="small" fullWidth value={look}
                               label={i18n.t("telop_comments_look")}
                               helperText={i18n.t("telop_comments_look_hint")}
                               onChange={(event) => chooseLook(event.target.value)}>
                        <MenuItem value="same">{i18n.t("telop_comments_look_same")}</MenuItem>
                        <MenuItem value="own">{i18n.t("telop_comments_look_own")}</MenuItem>
                    </TextField>
                    {!style.same && (
                        <>
                            <Choice name="position" value={style.position} options={POSITIONS}
                                    send={sendStyle}/>
                            <ColorRow label={i18n.t("telop_color_background")}
                                      value={style.backgroundColor}
                                      send={(color) => sendStyle({backgroundColor: color})}/>
                            <ColorRow label={i18n.t("telop_color_accent")}
                                      value={style.accentColor}
                                      send={(color) => sendStyle({accentColor: color})}/>
                            <ColorRow label={i18n.t("telop_color_text")} value={style.textColor}
                                      send={(color) => sendStyle({textColor: color})}/>
                        </>
                    )}
                    {children && (
                        <Box>
                            <Typography variant="subtitle2" component="h3" gutterBottom>
                                {i18n.t("telop_comments_key_title")}
                            </Typography>
                            {children}
                        </Box>
                    )}
                </Stack>
            </CardContent>
        </Card>
    );
}
