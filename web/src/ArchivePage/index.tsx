import React from "react";
import {
    Alert,
    Box,
    Button,
    Chip,
    FormControl,
    InputLabel,
    MenuItem,
    Select,
    Stack,
    Typography,
} from "@mui/material";
import Refresh from "@mui/icons-material/Refresh";
import i18n from "../i18n/config";
import {BASE_URL} from "../env";
import {ApiError} from "../api";
import {FeedbackProvider} from "../ScoreboardPage/Feedback";
import {
    ArchiveStatus,
    Job,
    JobSummary,
    SetsJson,
    summarize,
    sourceName,
} from "./archiveSets";
import {browserPageUrl, jobFromQuery} from "./archivePreview";
import {useShellAccess} from "../PanelShell/useShellAccess";
import Templates from "./Templates";
import {Template, TemplateEntry} from "./archiveTemplates";
import WorkerInstall, {WorkerChips} from "./WorkerInstall";
import {BASE, messageOf, getData, postJob} from "./archiveApi";
import SetsView from "./SetsView";
import {NewJobForm} from "./JobForms";
import {Progress, Ended, isBusy} from "./JobStatus";

// The Archive Clipper page (ADR-006 A1), /web/app/archive: starts a worker
// job on a VOD, shows its progress and the sets it found. State is the
// page's own (nothing of it in Redux / StateManager, ADR-006 D6; the
// results' choice -- the new job's form, a job's reanalysis -- only reads the
// loaded tournament's URL, tournamentInfo.url, for its default); a running
// job (or its
// export) is polled every second through GET /api/v1/archive/jobs/<id>. A
// job with sets shows the mock's review screen (A3): the set list, the
// preview of the job's video (its own, or a YouTube job's in YouTube's
// embedded player: D7), the set's details and the timeline. A
// finished job's review is edited there (A4: IN / OUT, the result given,
// confirmed; saved to its review.json as it changes), its confirmed sets
// exported to clips and its sets split again with results (a job made
// without them: ReanalyzePanel, then followed as a run). ?job=<id> opens a
// job (the preview's "open in
// browser"). The title templates have their own view (A6: Templates, the
// header's button; the job view says which one the job's event takes): the
// job's view stays under it, hidden (the new job's form, the review, the
// selected set as they were), and the template edits not saved yet are the
// page's (they outlive the template view), and
// a finished job's confirmed sets get thumbnails (its thumbs/, shown in the
// set list and the details). The desktop can open an editable browser
// tab. Without its grant a browser only reads. With no usable worker
// the page is the worker's install card (A7:
// WorkerInstall); the header shows the worker's version and a newer one.

const POLL_MS = 1000;

interface Detail {
    job: Job;
    sets: SetsJson | null;
}

// The status could not be read (this page opened where the archive's reads
// are refused): nothing to show. No worker is the install card's.
function Unavailable() {
    return (
        <Box sx={{p: 3, maxWidth: 640}}>
            <Alert severity="info">
                <Typography fontWeight={700}>
                    {i18n.t("archive_unavailable_title")}
                </Typography>
                <Typography variant="body2">
                    {i18n.t("archive_unavailable_body")}
                </Typography>
            </Alert>
        </Box>
    );
}

function jobLabel(job: JobSummary): string {
    return `${job.created_at.replace("T", " ").slice(0, 16)}  ${sourceName(job.source)}`;
}

function ArchiveContent() {
    const [status, setStatus] = React.useState<ArchiveStatus | null>(null);
    const [statusFailed, setStatusFailed] = React.useState(false);
    const [jobs, setJobs] = React.useState<JobSummary[]>([]);
    // ?job=<id> opens that job (the preview's "open in browser").
    const [selected, setSelected] = React.useState<string | "new">(
        () => jobFromQuery(window.location.search) ?? "new");
    const [detail, setDetail] = React.useState<Detail | null>(null);
    const [setNo, setSetNo] = React.useState<number | null>(null);
    const [error, setError] = React.useState("");
    const [pollFailed, setPollFailed] = React.useState(false);
    const [refreshing, setRefreshing] = React.useState(false);
    // The job screen, or the title templates' (A6).
    const [view, setView] = React.useState<"jobs" | "templates">("jobs");
    const [templates, setTemplates] = React.useState<TemplateEntry[] | null>(null);
    const [templatesError, setTemplatesError] = React.useState("");
    // The template edits not saved yet, by id (Templates edits them): they
    // outlive the template view.
    const [templateDrafts, setTemplateDrafts] =
        React.useState<Record<string, Template>>({});
    // The worker's update card, opened from the header (A7).
    const [updating, setUpdating] = React.useState(false);
    // Only the server can confirm the browser's archive grant. It never
    // grants native dialogs, plugin access or worker installation.
    const {access} = useShellAccess({withToken: false});
    const shell = access === "shell";
    const readOnly = !shell && status?.browser_edit !== true;
    // The id the view shows right now: an async result for any other job is
    // stale and dropped.
    const selectedRef = React.useRef<string | "new">(selected);
    // A slow progress response must not undo a refresh, even for the
    // same job (including when the operator switches away and back).
    const detailRead = React.useRef(0);

    const select = React.useCallback((id: string | "new") => {
        ++detailRead.current;
        selectedRef.current = id;
        setError("");
        setPollFailed(false);
        setRefreshing(false);
        setSelected(id);
    }, []);

    // The templates (THIS_PC: readable in this PC's browser too) -> the list,
    // or null when it could not be read (said on the template view).
    const loadTemplates = React.useCallback(async () => {
        try {
            const data = await getData<{templates: TemplateEntry[]}>(
                `${BASE}/templates`);
            setTemplates(data.templates);
            setTemplatesError("");
            return data.templates;
        } catch (e) {
            setTemplatesError(messageOf(e));
            return null;
        }
    }, []);

    const loadJobs = React.useCallback(async () => {
        const data = await getData<{jobs: JobSummary[]}>(`${BASE}/jobs`);
        // Newest first (the list is shown in this order whatever the server's).
        setJobs([...data.jobs].sort((a, b) =>
            b.created_at.localeCompare(a.created_at)));
    }, []);

    const applyStatus = React.useCallback((data: ArchiveStatus) => {
        setStatus(data);
        if (data.available) {
            loadJobs().catch(() => undefined);
            loadTemplates();
            // A reload while a job runs shows its progress.
            if (data.running_job && selectedRef.current === "new") {
                select(data.running_job);
            }
        }
    }, [loadJobs, loadTemplates, select]);

    React.useEffect(() => {
        let live = true;
        getData<ArchiveStatus>(`${BASE}/status`).then((data) => {
            if (live) {
                applyStatus(data);
            }
        }, () => live && setStatusFailed(true));
        return () => {
            live = false;
        };
    }, [applyStatus]);

    // A worker installed (A7): the status probes it again.
    const reloadStatus = React.useCallback(() => {
        getData<ArchiveStatus>(`${BASE}/status?refresh=true`)
            .then(applyStatus, (e) => setError(messageOf(e)));
    }, [applyStatus]);

    // Ignore superseded errors as well as superseded successful reads.
    const loadDetail = React.useCallback(async (id: string) => {
        if (selectedRef.current !== id) {
            return null;
        }
        const read = ++detailRead.current;
        try {
            const data = await getData<Detail>(`${BASE}/jobs/${encodeURIComponent(id)}`);
            if (read !== detailRead.current) {
                return null;
            }
            setDetail(data);
            return data;
        } catch (e) {
            if (read !== detailRead.current) {
                return null;
            }
            throw e;
        }
    }, []);

    // Do not remount a review or start a worker just to read the job.
    const refreshJob = async () => {
        if (selected === "new" || selectedRef.current !== selected) {
            return;
        }
        setRefreshing(true);
        setError("");
        try {
            const data = await loadDetail(selected);
            if (data) {
                setPollFailed(false);
                loadJobs().catch(() => undefined);
            }
        } catch (e) {
            setPollFailed(true);
            setError(messageOf(e));
        } finally {
            if (selectedRef.current === selected) {
                setRefreshing(false);
            }
        }
    };

    // Open a job: fetch it once; the poll below takes over while it runs.
    React.useEffect(() => {
        setDetail(null);
        setSetNo(null);
        if (selected === "new") {
            return undefined;
        }
        let live = true;
        loadDetail(selected).catch((e) => live && setError(messageOf(e)));
        return () => {
            live = false;
        };
    }, [selected, loadDetail]);

    const running = !pollFailed && !refreshing && detail && isBusy(detail.job)
        ? detail.job.id : null;
    React.useEffect(() => {
        if (running === null) {
            return undefined;
        }
        // At most one outstanding poll. A slow request must be allowed
        // to finish before the next poll takes its place.
        let pending = false;
        let live = true;
        const timer = setInterval(async () => {
            if (pending) {
                return;
            }
            pending = true;
            try {
                const data = await loadDetail(running);
                if (live && data && !isBusy(data.job)) {
                    loadJobs().catch(() => undefined);
                }
            } catch (e) {
                if (live && selectedRef.current === running) {
                    setPollFailed(true);
                    setError(messageOf(e));
                }
            } finally {
                pending = false;
            }
        }, POLL_MS);
        return () => {
            live = false;
            clearInterval(timer);
        };
    }, [running, loadDetail, loadJobs]);

    const act = async (action: string, body: object = {}) => {
        if (detail === null) {
            return;
        }
        const id = detail.job.id;
        setError("");
        // "thumbs" draws the confirmed sets' thumbnails (A6); the others are
        // the job's own actions (:cancel, :resume, :export, and :reanalyze
        // with its results in `body`).
        const path = action === "thumbs" ? "/thumbs:generate" : `:${action}`;
        try {
            const job = await postJob(
                `${BASE}/jobs/${encodeURIComponent(id)}${path}`, body);
            if (selectedRef.current === id) {
                if (action === "cancel") {
                    // The worker may have already stopped or finished.
                    await refreshJob();
                    return;
                }
                ++detailRead.current;
                setPollFailed(false);
                if (job.state === "running") {
                    setSetNo(null);
                }
                // A resumed (or reanalysed) job runs: its sets (and the
                // preview's video, which the server no longer serves) go
                // until it ends, as GET says.
                setDetail({job, sets: job.state === "running"
                    ? null : detail.sets});
            }
            await loadJobs();
        } catch (e) {
            if (selectedRef.current === id) {
                if (action === "cancel" && (e as ApiError)?.reason === "not_running") {
                    await refreshJob();
                } else {
                    setError(messageOf(e));
                }
            }
        }
    };

    if (status === null) {
        return statusFailed ? <Unavailable/> : null;
    }
    if (!status.available) {
        return (
            <>
                {error ? <Alert severity="error" onClose={() => setError("")}>
                    {error}
                </Alert> : null}
                <WorkerInstall update={false} reason={status.reason}
                               readOnly={!shell} onInstalled={reloadStatus}/>
            </>
        );
    }

    const sets = detail?.sets ?? null;
    const summary = summarize(sets);
    return (
        <Box sx={{height: "100vh", display: "flex", flexDirection: "column",
                  minHeight: 0}}>
            <Stack direction="row" spacing={2} alignItems="center"
                   sx={{p: 1.5, borderBottom: "1px solid",
                        borderColor: "divider", flexWrap: "wrap"}}>
                <FormControl size="small" sx={{minWidth: 320}}>
                    <InputLabel>{i18n.t("archive_job")}</InputLabel>
                    <Select label={i18n.t("archive_job")}
                            value={selected === "new" ? "" : selected}
                            displayEmpty={false}
                            onChange={(e) => select(String(e.target.value))}>
                        {jobs.length === 0 ? (
                            <MenuItem value="" disabled>
                                {i18n.t("archive_no_jobs")}
                            </MenuItem>
                        ) : null}
                        {jobs.map((job) => {
                            // The list may still be catching up with a refresh.
                            const state = detail?.job.id === job.id ? detail.job.state : job.state;
                            return (
                                <MenuItem key={job.id} value={job.id} title={job.source}>
                                    {jobLabel(job)} ({i18n.t(`archive_state_${state}`,
                                                             {defaultValue: state})})
                                </MenuItem>
                            );
                        })}
                    </Select>
                </FormControl>
                {view === "jobs" && selected !== "new" ? (
                    <Button variant="outlined" startIcon={<Refresh/>}
                            title={i18n.t("archive_refresh_job_hint")}
                            disabled={refreshing} onClick={refreshJob}>
                        {i18n.t("archive_refresh_job")}
                    </Button>
                ) : null}
                <Button variant="outlined" onClick={() => {
                    setView("jobs");
                    select("new");
                }}>
                    {i18n.t("archive_new_job")}
                </Button>
                <Button variant={view === "templates" ? "contained" : "outlined"}
                        data-testid="archive-templates-button"
                        onClick={() => setView(
                            view === "templates" ? "jobs" : "templates")}>
                    {i18n.t("archive_templates")}
                </Button>
                {view === "jobs" && selected !== "new" && sets ? (
                    <Stack direction="row" spacing={1}>
                        <Chip label={`${i18n.t("archive_chip_sets")} ${summary.sets}`}/>
                        <Chip label={`${i18n.t("archive_chip_matched")} ${summary.matched}`}/>
                        <Chip label={`${i18n.t("archive_chip_review")} ${summary.review}`}
                              color={summary.review > 0 ? "error" : "default"}/>
                        <Chip label={`${i18n.t("archive_chip_games")} ${summary.games}`}/>
                    </Stack>
                ) : null}
                <Box sx={{flex: 1}}/>
                {shell ? (
                    <Button component="a" target="_blank" rel="noreferrer"
                            href={selected === "new" ? `${BASE_URL}/web/archive`
                                : browserPageUrl(BASE_URL, selected)}>
                        {i18n.t("archive_browser_edit")}
                    </Button>
                ) : null}
                <WorkerChips key={status.version ?? ""} version={status.version}
                             onUpdate={() => setUpdating(true)}/>
            </Stack>
            {updating ? (
                <WorkerInstall update readOnly={!shell}
                               onInstalled={reloadStatus}
                               onClose={() => setUpdating(false)}/>
            ) : null}
            {readOnly ? (
                <Alert severity="info" data-testid="archive-read-only">
                    {i18n.t("archive_read_only")}
                </Alert>
            ) : null}
            {error ? <Alert severity="error" onClose={() => setError("")}>
                {error}
            </Alert> : null}
            {view === "templates" ? (
                <Templates entries={templates} loadError={templatesError}
                           onReload={loadTemplates}
                           drafts={templateDrafts}
                           setDrafts={setTemplateDrafts} status={status}
                           onStatus={setStatus} readOnly={readOnly}
                           jobId={detail?.job.state === "done" && sets
                               ? detail.job.id : null}
                           sets={sets} setNo={setNo}
                           onBack={() => setView("jobs")}/>
            ) : null}
            {/* Hidden, not unmounted, under the templates' view: the form's
                input and the review screen are as they were on the way back. */}
            <Box data-testid="archive-jobs-view"
                 sx={{flex: 1, minHeight: 0, flexDirection: "column"}}
                 style={{display: view === "templates" ? "none" : "flex"}}>
                {selected === "new" ? (
                    <NewJobForm status={status} readOnly={readOnly} shell={shell}
                                templates={templates}
                                onTemplates={() => setView("templates")}
                                onStatus={setStatus}
                                onStarted={(job) => {
                                    setJobs((known) => [job, ...known]);
                                    // Left for another job meanwhile: stay
                                    // there.
                                    if (selectedRef.current === "new") {
                                        select(job.id);
                                    }
                                }}
                                onFailed={() => {
                                    loadJobs().catch(() => undefined);
                                }}/>
                ) : detail === null ? null : (
                    <Box sx={{flex: 1, minHeight: 0, display: "flex",
                              flexDirection: "column"}}>
                        {detail.job.state === "running"
                            ? <Progress job={detail.job} readOnly={readOnly || refreshing || pollFailed}
                                        onAct={act}/>
                            : <Ended key={detail.job.id} job={detail.job} readOnly={readOnly}
                                     hasReview={sets !== null}
                                     onAct={act}/>}
                        {(detail.job.warnings ?? []).length > 0 ? (
                            <Alert severity="warning" sx={{mx: 2}}>
                                {(detail.job.warnings ?? []).join(" / ")}
                            </Alert>
                        ) : null}
                        {sets ? (
                            <SetsView key={detail.job.id} job={detail.job} shell={shell}
                                      sets={sets} setNo={setNo}
                                      onSetNo={setSetNo} readOnly={readOnly}
                                      onAct={act} templates={templates}
                                      onTemplates={() => setView("templates")}
                                      hidden={view === "templates"}/>
                        ) : null}
                    </Box>
                )}
            </Box>
        </Box>
    );
}

export default function ArchivePage() {
    return (
        <FeedbackProvider>
            <ArchiveContent/>
        </FeedbackProvider>
    );
}
