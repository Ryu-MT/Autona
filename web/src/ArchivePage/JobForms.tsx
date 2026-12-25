import React from "react";
import {
    Alert,
    Box,
    Button,
    IconButton,
    InputAdornment,
    Stack,
    TextField,
    Typography,
} from "@mui/material";
import FolderOpen from "@mui/icons-material/FolderOpen";
import i18n from "../i18n/config";
import {DARK_TOKENS as tokens} from "../themes";
import {apiPatch} from "../api";
import {ArchiveStatus, Job} from "./archiveSets";
import {httpPluginsApi} from "../PluginsPage/pluginsApi";
import {PickResult} from "../PluginsPage/pluginTypes";
import {pickErrorText} from "../PluginsPage/RunView";
import {TemplateLine} from "./Templates";
import {TemplateEntry} from "./archiveTemplates";
import {BASE, messageOf, postJob} from "./archiveApi";
import {useResultsChoice, ResultsChoiceFields} from "./ResultsChoice";

// What starts a job, and what splits a finished one's sets again.

// The containers ArchiveJobService._VIDEO_SUFFIXES recognises, including
// recordings the embedded player cannot preview.
const VIDEO_EXTENSIONS = [
    "mp4", "m4v", "webm", "mkv", "mov", "ts", "m2ts", "mts", "flv",
    "avi", "wmv", "mpg", "mpeg", "3gp", "ogv",
];

export function NewJobForm({status, readOnly, shell, onStatus, onStarted, onFailed,
                            templates, onTemplates}: {
    status: ArchiveStatus;
    readOnly: boolean;
    shell: boolean;
    onStatus: (status: ArchiveStatus) => void;
    onStarted: (job: Job) => void;
    onFailed: () => void;
    templates: TemplateEntry[] | null;
    onTemplates: () => void;
}) {
    const choice = useResultsChoice(readOnly, true);
    const {mode, prepared, preparing} = choice;
    // Editing the displayed file name replaces the pick with typed input.
    const [source, setSource] = React.useState<string | PickResult>("");
    const [picking, setPicking] = React.useState(false);
    const jobSource = typeof source === "string" ? source.trim()
        : {pick: source.id};
    const [event, setEvent] = React.useState("");
    const [error, setError] = React.useState("");
    const [busy, setBusy] = React.useState(false);
    const [editing, setEditing] = React.useState(false);
    const [workDir, setWorkDir] = React.useState(status.work_dir ?? "");
    const pickVideo = async () => {
        setPicking(true);
        try {
            const picked = await httpPluginsApi.pickFile(VIDEO_EXTENSIONS);
            if (picked) {
                setSource(picked);
                setError("");
            }
        } catch (e) {
            const text = pickErrorText(e);
            if (text) {
                setError(text);
            }
        } finally {
            setPicking(false);
        }
    };
    const saveWorkDir = async () => {
        try {
            const text = await apiPatch(`${BASE}/settings`,
                                        {work_dir: workDir});
            onStatus((JSON.parse(text) as {data: ArchiveStatus}).data);
            setEditing(false);
            setError("");
        } catch (e) {
            setError(messageOf(e));
        }
    };
    const start = async () => {
        setBusy(true);
        setError("");
        try {
            onStarted(await postJob(`${BASE}/jobs`, {
                source: jobSource,
                results: mode === "none" ? null : prepared?.results ?? null,
                event: event.trim() === "" ? null : event.trim(),
            }));
        } catch (e) {
            setError(messageOf(e));
            // A failed start may still have left a (failed) job folder.
            onFailed();
        } finally {
            setBusy(false);
        }
    };
    const ready = jobSource !== "" && !picking
        && (mode === "none" || (prepared !== null && !preparing));
    // The event the worker names the sets with: the one typed, else the
    // results' (vodsplit run: --event, else the results' "event").
    const resultsEvent = mode === "none" ? null
        : (prepared?.results as {event?: unknown} | undefined)?.event;
    const effectiveEvent = event.trim() !== "" ? event.trim()
        : typeof resultsEvent === "string" ? resultsEvent : null;
    const browse = (
        <InputAdornment position="end">
            <IconButton edge="end" size="small" onClick={pickVideo}
                        disabled={!shell || busy || picking}
                        title={i18n.t("plugins_pick_file")}
                        aria-label={i18n.t("plugins_pick_file")}>
                <FolderOpen fontSize="small"/>
            </IconButton>
        </InputAdornment>
    );
    return (
        <Stack spacing={2} sx={{p: 2, maxWidth: 720}}>
            <TextField size="small" fullWidth
                       label={i18n.t("archive_source")}
                       value={typeof source === "string" ? source
                           : source.name ?? i18n.t("plugins_pick_chosen")}
                       onFocus={(e) => {
                           if (typeof source !== "string") {
                               e.target.select();
                           }
                       }}
                       onChange={(e) => setSource(e.target.value.replace(
                           /^\s*"([^"]*)"\s*$/, "$1"))}
                       slotProps={{input: {endAdornment: browse}}}/>
            <ResultsChoiceFields choice={choice} readOnly={readOnly}
                                 allowNone/>
            <Box>
                <TextField size="small" fullWidth value={event}
                           label={i18n.t("archive_event")}
                           onChange={(e) => setEvent(e.target.value)}/>
                <TemplateLine entries={templates} event={effectiveEvent}
                              label={i18n.t("archive_tpl_job_line")}
                              onEdit={onTemplates}/>
            </Box>
            <Stack direction="row" spacing={1} alignItems="center">
                {editing ? (
                    <>
                        <TextField size="small" fullWidth value={workDir}
                                   label={i18n.t("archive_work_dir")}
                                   onChange={(e) => setWorkDir(e.target.value)}/>
                        <Button onClick={saveWorkDir} disabled={readOnly}>
                            {i18n.t("archive_save")}
                        </Button>
                    </>
                ) : (
                    <>
                        <Typography variant="body2" sx={{flex: 1,
                                    wordBreak: "break-all"}}>
                            {i18n.t("archive_work_dir")}: {status.work_dir}
                        </Typography>
                        <Button disabled={readOnly} onClick={() => {
                            setWorkDir(status.work_dir ?? "");
                            setEditing(true);
                        }}>
                            {i18n.t("archive_edit")}
                        </Button>
                    </>
                )}
            </Stack>
            {error ? <Alert severity="error">{error}</Alert> : null}
            <Box>
                <Button variant="contained" disabled={!ready || busy || readOnly}
                        onClick={start}>
                    {i18n.t("archive_start")}
                </Button>
            </Box>
        </Stack>
    );
}

// Results given to a job already analysed -- one made without them, split by
// the text on screen alone, or one whose results are replaced -- and its
// sets split again with them (POST :reanalyze): the results chosen as a new
// job's are (none is not a choice), what the run changes said before it is
// asked for. In the review screen itself, not a dialog.
export function ReanalyzePanel({hasResults, cached, readOnly, busy, onRun, onClose}: {
    hasResults: boolean;
    // The job's analysis_cached: the run reuses the worker's analysis.
    cached: boolean;
    readOnly: boolean;
    busy: boolean;
    onRun: (results: object) => void;
    onClose: () => void;
}) {
    const choice = useResultsChoice(readOnly, false);
    const {prepared, preparing} = choice;
    return (
        <Stack spacing={1} data-testid="archive-reanalyze"
               sx={{p: 1.5, border: "1px solid", borderColor: "divider",
                    borderRadius: 1}}>
            <Typography variant="body2" fontWeight={700}>
                {i18n.t(hasResults ? "archive_reanalyze_replace"
                    : "archive_reanalyze_add")}
            </Typography>
            <Typography variant="body2" sx={{color: tokens.textMuted}}>
                {i18n.t(hasResults ? "archive_reanalyze_body_results"
                    : "archive_reanalyze_body_none")}
            </Typography>
            <ResultsChoiceFields choice={choice} readOnly={readOnly}
                                 allowNone={false}/>
            <Alert severity="warning" data-testid="archive-reanalyze-note">
                <Typography variant="body2">
                    {i18n.t("archive_reanalyze_lost")}
                </Typography>
                <Typography variant="body2"
                            data-testid="archive-reanalyze-interrupted">
                    {i18n.t("archive_reanalyze_interrupted")}
                </Typography>
                <Typography variant="body2"
                            data-testid="archive-reanalyze-cache">
                    {i18n.t(cached ? "archive_reanalyze_cached"
                        : "archive_reanalyze_uncached")}
                </Typography>
            </Alert>
            <Stack direction="row" spacing={1}>
                <Button variant="contained" size="small"
                        data-testid="archive-reanalyze-run"
                        disabled={readOnly || busy || preparing
                                  || prepared === null}
                        onClick={() => prepared && onRun(prepared.results)}>
                    {i18n.t("archive_reanalyze_run")}
                </Button>
                <Button size="small" onClick={onClose}>
                    {i18n.t("archive_close")}
                </Button>
            </Stack>
        </Stack>
    );
}
