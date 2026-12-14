import React from "react";
import {useSelector} from "react-redux";
import {Alert, Box, Button, Chip, MenuItem, Stack, TextField, Typography} from "@mui/material";
import {apiErrorStatus, apiGetJson, apiPatch} from "../api";
import i18n from "../i18n/config";
import {ReduxState} from "../redux/store";
import {CardFrame, Note} from "../EventPage/Cards";
import {showSnackbar} from "../ScoreboardPage/Feedback";
import socketConnection from "../websocketConnection";
import {
    COMMON, Fields, invalidOverride, METADATA, PostEditor, PostSettings, previewPost,
} from "./postTemplate";

const formats = ["1v1", "Team", "Crew"];
const label = (name: string) => i18n.t("post_field_" + name.replace(".", "_"));

export function PostTemplateCard({activeBoard}: {activeBoard: number}) {
    const [choice, setChoice] = React.useState<number | null>(null);
    const board = choice ?? activeBoard;
    const [editor, setEditor] = React.useState<(PostEditor & {board: number}) | null>(null);
    const [draft, setDraft] = React.useState<PostSettings | null>(null);
    const [saving, setSaving] = React.useState(false);
    const [error, setError] = React.useState("");
    const [reads, reload] = React.useReducer(n => n + 1, 0);
    const input = React.useRef<HTMLTextAreaElement>(null);

    // Refresh the preview data independently of the unsaved form.
    const basis = useSelector((root: ReduxState) => {
        const data = root.autonaState.autonaState;
        return JSON.stringify([data?.score?.[board], data?.tournamentInfo?.tournamentName,
                               data?.tournamentInfo?.eventName, data?.stream?.url]);
    });
    React.useEffect(() => {
        const socket = socketConnection.instance();
        const pending = (message: {board: number}) => {
            if (message.board === board) reload();
        };
        socket.on("scoreboard_pending", pending);
        socket.on("post_templates_changed", reload);
        socket.on("connect", reload);
        return () => {
            socket.off("scoreboard_pending", pending);
            socket.off("post_templates_changed", reload);
            socket.off("connect", reload);
        };
    }, [board]);
    React.useEffect(() => {
        let active = true;
        const timer = setTimeout(() => {
            apiGetJson<{data: {editor: PostEditor}}>("/api/v1/scoreboards/" + board + "/post?template=1")
                .then(({data}) => {
                    if (active) {
                        setEditor({...data.editor, board});
                        setError("");
                    }
                }).catch(reason => {
                    if (active) setError([401, 403].includes(apiErrorStatus(reason) ?? 0)
                        ? "score_post_token" : "score_post_failed");
                });
        }, 150);
        return () => { active = false; clearTimeout(timer); };
    }, [board, basis, reads]);

    const title = i18n.t("post_template_title");
    if (!editor || error) {
        return <CardFrame title={title}>
            {error ? <Alert severity="warning" action={
                <Button color="inherit" onClick={reload}>{i18n.t("score_post_retry")}</Button>
            }>{i18n.t(error)}</Alert> : <Note>{i18n.t("loading")}</Note>}
        </CardFrame>;
    }

    const {defaults, groups} = editor;
    const {templates, overrides} = draft ?? editor;
    const invalidMetadata = METADATA.some(key => invalidOverride(key, overrides[key]));
    const template = templates[board];
    const values = {...editor.fields, ...overrides};
    const preview = previewPost(template.trim() ? template : defaults[board], values, board, groups);
    const invalid = Object.entries(templates).find(([key, value]) =>
        Array.from(value).length > editor.maxLength ||
        previewPost(value, values, Number(key), groups) === null);
    const changed = (value: string) =>
        setDraft({overrides, templates: {...templates, [board]: value}});
    const override = (key: string, value?: string) => {
        const next = {...overrides};
        if (value === undefined) delete next[key];
        else next[key] = value;
        setDraft({templates, overrides: next});
    };
    function insert(key: string) {
        const area = input.current;
        if (!area) return;
        const start = area.selectionStart;
        const token = "{{" + key + "}}";
        changed(template.slice(0, start) + token + template.slice(area.selectionEnd));
        requestAnimationFrame(() => {
            area.focus();
            area.setSelectionRange(start + token.length, start + token.length);
        });
    }
    function chip(key: string, text: string, group = "") {
        return <Chip key={key} size="small" variant="outlined" disabled={saving}
                     label={text} title={"{{" + key + "}}"}
                     aria-label={i18n.t("post_template_insert", {name: (group + " " + text).trim()})}
                     onClick={() => insert(key)}/>;
    }

    async function save() {
        if (!draft || saving) return;
        setSaving(true);
        try {
            await apiPatch("/api/v1/settings/post-template", draft);
            const normalized: Fields = {};
            for (const [key, value] of Object.entries(draft.templates)) {
                normalized[key] = value.trim() ? value : defaults[key];
            }
            setEditor(current => current && {...current, templates: normalized, overrides});
            setDraft(null);
            showSnackbar(i18n.t("post_template_saved"), "success");
        } catch {
            showSnackbar(i18n.t("post_template_failed"));
        } finally {
            setSaving(false);
        }
    }

    return <CardFrame title={title}>
        <Note>{i18n.t("post_template_scope")}</Note>
        <Stack direction={{xs: "column", sm: "row"}} spacing={1.5}>
            {METADATA.map(key => (
                <Box key={key} sx={{flex: 1, minWidth: 0}}>
                    <TextField fullWidth size="small" label={label(key)} disabled={saving}
                               value={values[key]} onChange={e => override(key, e.target.value)}
                               error={invalidOverride(key, overrides[key])}/>
                    {key in overrides
                        ? <Button size="small" disabled={saving} onClick={() => override(key)}
                                  aria-label={i18n.t("post_template_auto_field", {name: label(key)})}>
                            {i18n.t("post_template_restore_auto")}
                        </Button>
                        : <Typography variant="caption" color="text.secondary">
                            {i18n.t("post_template_auto")}
                        </Typography>}
                </Box>
            ))}
        </Stack>
        <TextField select size="small" label={i18n.t("post_template_format")}
                   value={board} disabled={saving}
                   onChange={e => setChoice(Number(e.target.value))}>
            {formats.map((name, index) => <MenuItem key={name} value={index + 1}>{name}</MenuItem>)}
        </TextField>
        <Stack direction={{xs: "column", sm: "row"}} spacing={1.5}>
            <TextField multiline minRows={9} maxRows={16} fullWidth key={board}
                       label={i18n.t("post_template_body")} value={template} inputRef={input}
                       disabled={saving} onChange={e => changed(e.target.value)}
                       placeholder={defaults[board]} sx={{flex: 1, minWidth: 0}}/>
            <Box sx={{flex: 1, minWidth: 0, bgcolor: "action.hover", borderRadius: 1,
                      p: 1.5, maxHeight: 400, overflow: "auto"}}>
                <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                    {i18n.t("post_template_preview")}
                </Typography>
                <Typography component="pre" sx={{whiteSpace: "pre-wrap", overflowWrap: "anywhere"}}>
                    {editor.board !== board ? i18n.t("loading")
                        : preview?.trim() ? preview : i18n.t("post_template_empty")}
                </Typography>
            </Box>
        </Stack>
        <Note>{i18n.t("post_template_hint")}</Note>
        <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">
            {COMMON.map(key => chip(key, label(key)))}
        </Stack>
        <Box sx={{display: "grid", gap: 1.5, gridTemplateColumns: {
            xs: "1fr", sm: "repeat(2, minmax(0, 1fr))",
        }}}>
            {[1, 2].map(team => (
                <SideFields key={board + "-" + team} team={team} board={board}
                            groups={groups} slots={editor.board === board ? editor.slots : 0}
                            chip={chip} disabled={saving}/>
            ))}
        </Box>
        <Note>{i18n.t("post_template_order")}</Note>
        {invalid && <Alert severity="error">{i18n.t("post_template_invalid", {
            format: formats[Number(invalid[0]) - 1], max: editor.maxLength})}</Alert>}
        {invalidMetadata &&
            <Alert severity="error">{i18n.t("post_template_metadata_invalid")}</Alert>}
        <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
            <Button disabled={saving} onClick={() => changed(defaults[board])}>
                {i18n.t("post_template_reset")}
            </Button>
            <Box sx={{flex: 1}}/>
            {draft && <Button disabled={saving} onClick={() => setDraft(null)}>
                {i18n.t("post_template_cancel")}
            </Button>}
            <Button variant="contained" onClick={save} disabled={!draft || saving || !!invalid
                || invalidMetadata}>
                {i18n.t("post_template_save")}
            </Button>
        </Stack>
    </CardFrame>;
}

// Team fields belong to a side. Individual fields use that side's actual
// roster slot, regardless of whether earlier players have been entered.
function SideFields({team, board, groups, slots, chip, disabled}: {
    team: number;
    board: number;
    groups: PostEditor["groups"];
    slots: number;
    chip: (key: string, text: string, group?: string) => React.ReactNode;
    disabled: boolean;
}) {
    const [selected, setSelected] = React.useState(1);
    const singles = board === 1;
    const crew = board === 3;
    const side = (singles ? "p" : "team") + team;
    const heading = singles ? team + "P" : i18n.t("score_team", {team});
    const kind = crew ? "member" : "player";
    const group = singles ? "single" : crew ? "crew" : "team";
    const count = crew ? Math.min(9, Math.max(1, slots)) : Math.min(99, Math.max(2, slots));
    const slot = Math.min(selected, count);
    const person = (n: number) => i18n.t("post_member", {team, n});
    const keyOf = (n: number, field: string) => side + "." + kind + n + "." + field;
    return (
        <Stack spacing={1.25} sx={{border: 1, borderColor: "divider", borderRadius: 1, p: 1.5}}>
            <Typography variant="subtitle2">{heading}</Typography>
            <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">
                {groups[group].map(field => chip(side + "." + field,
                    label(singles ? "p_" + field : field), heading))}
            </Stack>
            {!singles && (count <= 3 ? (
                <Box sx={{display: "grid", gridTemplateColumns: "minmax(0, 1fr) auto",
                          alignItems: "center", gap: 1}}>
                    {groups[kind].map(field => (
                        <React.Fragment key={field}>
                            <Note>{label("p_" + field)}</Note>
                            <Stack direction="row" spacing={0.5}>
                                {Array.from({length: count}, (_, i) => chip(
                                    keyOf(i + 1, field), i18n.t("post_slot", {n: i + 1}),
                                    heading + " " + label("p_" + field)))}
                            </Stack>
                        </React.Fragment>
                    ))}
                </Box>
            ) : (
                <>
                    <TextField select size="small" value={slot} disabled={disabled}
                               label={i18n.t("post_selected_member", {team})}
                               onChange={e => setSelected(Number(e.target.value))}>
                        {Array.from({length: count}, (_, i) =>
                            <MenuItem key={i} value={i + 1}>{person(i + 1)}</MenuItem>)}
                    </TextField>
                    <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">
                        {groups[kind].map(field => chip(keyOf(slot, field),
                            label("p_" + field), person(slot)))}
                    </Stack>
                </>
            ))}
        </Stack>
    );
}
