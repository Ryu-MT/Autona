import React from "react";
import {
    Alert,
    Box,
    Button,
    ButtonGroup,
    Chip,
    LinearProgress,
    Stack,
    Tooltip,
    Typography,
} from "@mui/material";
import Redo from "@mui/icons-material/Redo";
import Undo from "@mui/icons-material/Undo";
import i18n from "../i18n/config";
import {DARK_TOKENS as tokens} from "../themes";
import {JobExport, JobThumbs} from "./archiveSets";
import PluginActionsMenu from "../PluginsPage/PluginActionsMenu";
import {SaveState} from "./archiveReview";
import {TemplateLine} from "./Templates";
import {TemplateEntry} from "./archiveTemplates";
import {messageOf} from "./archiveApi";
import {RedetectButton} from "./parts";
import {ReanalyzePanel} from "./JobForms";

// The bar over a job's sets (SetsView): the review's state, the clips, the
// chapters and the thumbnails.

// The thumbnails of the confirmed sets (A6): how far their drawing is, how
// it ended.
function ThumbsState({thumbs, closed, onClose}: {
    thumbs: JobThumbs | null;
    // The result closed by the user (a new drawing shows its own again).
    closed: boolean;
    onClose: () => void;
}) {
    if (thumbs === null || thumbs.state === null) {
        return null;
    }
    const failed = thumbs.failed ?? [];
    const failedText = failed.length > 0
        ? ` ${i18n.t("archive_thumbs_failed_sets",
                     {sets: failed.map((no) => `#${no}`).join(", ")})}` : "";
    if (thumbs.state === "running") {
        const finished = thumbs.done + failed.length;
        return (
            <Box data-testid="archive-thumbs-running">
                <Typography variant="body2">
                    {i18n.t("archive_thumbs_running",
                            {done: finished, total: thumbs.total})}
                </Typography>
                <LinearProgress variant="determinate"
                                value={thumbs.total > 0
                                    ? Math.round(finished / thumbs.total * 100)
                                    : 0}/>
            </Box>
        );
    }
    if (thumbs.state === "done") {
        if (closed) {
            return null;
        }
        return (
            <Alert severity={failed.length > 0 ? "warning" : "success"}
                   data-testid="archive-thumbs-result" onClose={onClose}>
                {i18n.t("archive_thumbs_done", {count: thumbs.done})}
                {failedText}
            </Alert>
        );
    }
    return (
        <Alert severity={thumbs.state === "cancelled" ? "info" : "error"}
               data-testid="archive-thumbs-result">
            {thumbs.state === "cancelled" ? i18n.t("archive_thumbs_cancelled")
                : i18n.t("archive_thumbs_failed")}
            {failedText}
        </Alert>
    );
}

// The review's save and the export (A4), over the review screen: how many
// sets are confirmed, whether the review is saved, the export of the
// confirmed ones (its progress, its stop, what it cut and where), the
// template the export names them with and the confirmed sets' thumbnails
// (A6); by the analysis' template, the sets split again with results
// (ReanalyzePanel, opened under it).
export default function ExportBar({jobId, shell, exported, total, confirmed, canExport, readOnly, starting,
                    onUndo, onRedo,
                    save, reviewError, onExport, onChapters, onCancel, templates, event,
                    analysisTemplate, onTemplates, thumbs, onThumbs,
                    hasResults, cached, onReanalyze, onRedetect}: {
    jobId: string;
    // The page's probe: the desktop's shared view.
    shell: boolean;
    exported: JobExport | null;
    total: number;
    confirmed: number;
    canExport: boolean;
    onUndo?: () => void;
    onRedo?: () => void;
    readOnly: boolean;
    starting: boolean;
    save: SaveState;
    reviewError: string;
    onExport: () => void;
    onChapters: () => void;
    onCancel: () => void;
    templates: TemplateEntry[] | null;
    event: string | null | undefined;
    // sets.json's: the template the analysis named the sets with.
    analysisTemplate: string | null | undefined;
    onTemplates: () => void;
    thumbs: JobThumbs | null;
    onThumbs: () => void;
    // The job's: made with results, and its analysis cache usable.
    hasResults: boolean;
    cached: boolean;
    onReanalyze: (results: object) => void;
    onRedetect: () => void;
}) {
    const [reanalyzing, setReanalyzing] = React.useState(false);
    // The "done" results the user closed: a new run's result shows again.
    const [exportClosed, setExportClosed] = React.useState(false);
    const [thumbsClosed, setThumbsClosed] = React.useState(false);
    const running = exported?.state === "running";
    const drawing = thumbs?.state === "running";
    React.useEffect(() => {
        if (running) {
            setExportClosed(false);
        }
    }, [running]);
    React.useEffect(() => {
        if (drawing) {
            setThumbsClosed(false);
        }
    }, [drawing]);
    // Not while the export or the thumbnails run (they read its sets).
    const busy = running || starting || thumbs?.state === "running";
    const saveText = save.status === "pending" || save.status === "saving"
        ? i18n.t("archive_review_saving")
        : save.status === "saved" ? i18n.t("archive_review_saved") : "";
    const progress = exported?.progress;
    const files = exported?.files ?? [];
    const failure = exported && (exported.state === "error"
                                 || exported.state === "failed")
        ? exported.error?.message ?? i18n.t("archive_export_failed_unknown")
        : null;
    return (
        <Stack spacing={1} data-testid="archive-export"
               sx={{px: 2, py: 1, borderBottom: "1px solid",
                    borderColor: "divider"}}>
            <Stack direction="row" spacing={1.5} alignItems="center"
                   sx={{flexWrap: "wrap"}}>
                {!readOnly ? (
                    <ButtonGroup size="small" variant="outlined">
                        <Button startIcon={<Undo/>} disabled={!onUndo}
                                title={i18n.t("undo") + " (Ctrl+Z)"}
                                onClick={onUndo}>
                            {i18n.t("undo")}
                        </Button>
                        <Button startIcon={<Redo/>} disabled={!onRedo}
                                title={i18n.t("redo") + " (Ctrl+Y / Ctrl+Shift+Z)"}
                                onClick={onRedo}>
                            {i18n.t("redo")}
                        </Button>
                    </ButtonGroup>
                ) : null}
                <Chip size="small" data-testid="archive-confirmed-count"
                      label={i18n.t("archive_export_count",
                                    {confirmed, total})}/>
                <Button variant="contained" size="small"
                        disabled={!canExport || confirmed === 0 || running
                                  || starting}
                        onClick={onExport}>
                    {i18n.t("archive_export")}
                </Button>
                <Button variant="outlined" size="small"
                        data-testid="archive-thumbs"
                        disabled={!canExport || confirmed === 0 || starting
                                  || thumbs?.state === "running"}
                        onClick={onThumbs}>
                    {i18n.t("archive_thumbs_make")}
                </Button>
                {/* The YouTube chapters of the whole stream, from the
                    confirmed sets (a span keeps the tooltip on a disabled
                    button). */}
                <Tooltip title={i18n.t(confirmed === 0
                    ? "archive_chapters_none" : "archive_chapters_hint")}>
                    <span>
                        <Button variant="outlined" size="small"
                                data-testid="archive-chapters"
                                disabled={confirmed === 0 || starting
                                          || reviewError !== ""}
                                onClick={onChapters}>
                            {i18n.t("archive_chapters_copy")}
                        </Button>
                    </span>
                </Tooltip>
                {/* The installed plugins' actions on the clips exported. */}
                {/* Waits until the export is done; the page's own probe says
                    whether this is the desktop's view. */}
                <PluginActionsMenu target="archive_export" size="small"
                                   shell={shell}
                                   context={exported?.state === "done"
                                       ? jobId : null}
                                   note={i18n.t("plugins_action_after_export")}/>
                <Typography variant="caption" data-testid="archive-save-state"
                            sx={{color: tokens.textMuted}}>
                    {saveText}
                </Typography>
            </Stack>
            <Stack direction="row" spacing={1} alignItems="center"
                   sx={{flexWrap: "wrap"}}>
                <TemplateLine entries={templates} event={event}
                              label={i18n.t("archive_tpl_export_line")}
                              onEdit={onTemplates}/>
                {analysisTemplate ? (
                    <Typography variant="caption"
                                data-testid="archive-analysis-template"
                                sx={{color: tokens.textMuted}}>
                        {i18n.t("archive_tpl_analysis",
                                {name: analysisTemplate})}
                    </Typography>
                ) : null}
                {!reanalyzing && !readOnly ? (
                    <RedetectButton disabled={!canExport || busy} onRun={onRedetect}/>
                ) : null}
                {reanalyzing ? null : (
                    <Button size="small" data-testid="archive-reanalyze-open"
                            variant={hasResults ? "text" : "outlined"}
                            color={hasResults ? "primary" : "warning"}
                            disabled={readOnly || busy}
                            onClick={() => setReanalyzing(true)}>
                        {i18n.t(hasResults ? "archive_reanalyze_replace"
                            : "archive_reanalyze_add")}
                    </Button>
                )}
            </Stack>
            {reanalyzing ? (
                <ReanalyzePanel hasResults={hasResults} cached={cached}
                                readOnly={readOnly} busy={busy}
                                onRun={onReanalyze}
                                onClose={() => setReanalyzing(false)}/>
            ) : null}
            <ThumbsState thumbs={thumbs} closed={thumbsClosed}
                         onClose={() => setThumbsClosed(true)}/>
            {reviewError ? (
                <Alert severity="warning">
                    {i18n.t("archive_review_load_failed", {message: reviewError})}
                </Alert>
            ) : null}
            {save.status === "error" ? (
                <Alert severity="error" data-testid="archive-save-error">
                    {i18n.t("archive_review_save_failed",
                            {message: messageOf(save.error)})}
                </Alert>
            ) : null}
            {running ? (
                <Stack direction="row" spacing={1.5} alignItems="center">
                    <Box sx={{flex: 1}}>
                        <Typography variant="body2">
                            {i18n.t("archive_export_running", {
                                percent: Math.round((progress?.overall ?? 0) * 100)})}
                        </Typography>
                        <LinearProgress variant="determinate"
                                        data-testid="archive-export-progress"
                                        value={Math.round((progress?.overall ?? 0) * 100)}/>
                    </Box>
                    <Button color="error" variant="outlined" size="small"
                            disabled={readOnly} onClick={onCancel}>
                        {i18n.t("archive_abort")}
                    </Button>
                </Stack>
            ) : null}
            {exported?.state === "done" && !exportClosed ? (
                <Alert severity="success" data-testid="archive-export-result"
                       onClose={() => setExportClosed(true)}>
                    <Typography variant="body2">
                        {i18n.t("archive_export_done", {count: Math.max(
                            0, (exported.clips ?? 0) - (exported.skipped ?? 0))})}
                        {exported.skipped
                            ? ` ${i18n.t("archive_export_skipped",
                                         {skipped: exported.skipped})}` : ""}
                    </Typography>
                    {exported.out_dir ? (
                        <Typography variant="body2"
                                    data-testid="archive-export-dir"
                                    sx={{wordBreak: "break-all"}}>
                            {i18n.t("archive_export_out_dir",
                                    {path: exported.out_dir})}
                        </Typography>
                    ) : null}
                    {files.length > 0 ? (
                        <Box component="details" sx={{mt: 0.5}}>
                            <Box component="summary" sx={{cursor: "pointer"}}>
                                {i18n.t("archive_export_files")} ({files.length})
                            </Box>
                            {files.map((clip) => (
                                <Typography key={`${clip.no}-${clip.file}`}
                                            variant="caption" component="div"
                                            sx={{wordBreak: "break-all"}}>
                                    #{clip.no} {clip.file}
                                </Typography>
                            ))}
                        </Box>
                    ) : null}
                </Alert>
            ) : null}
            {exported?.state === "cancelled" ? (
                <Alert severity="info">{i18n.t("archive_export_cancelled")}</Alert>
            ) : null}
            {failure !== null ? (
                <Alert severity="error" data-testid="archive-export-failure">
                    {failure}
                    {exported?.error?.hint ? (
                        <Typography variant="body2">{exported.error.hint}</Typography>
                    ) : null}
                </Alert>
            ) : null}
        </Stack>
    );
}
