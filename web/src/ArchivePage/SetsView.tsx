import React from "react";
import {Box} from "@mui/material";
import i18n from "../i18n/config";
import {apiErrorStatus, apiPut} from "../api";
import {showSnackbar} from "../ScoreboardPage/Feedback";
import {copyTextOnceMade} from "../PanelShell/clipboard";
import {
    GameSkins,
    Job,
    SetFilter,
    SetResult,
    SetRow,
    SetsJson,
    filterSets,
    readGameSkins,
    setCharacters,
} from "./archiveSets";
import {
    PreviewPlayer,
    keyAction,
    keyTargetKind,
    nextReviewSet,
    setAfterRemoving,
    setNumber,
    stepSet,
    videoExtension,
    youtubeEmbedId,
} from "./archivePreview";
import {TimelineView, timelineRange, videoLength} from "./archiveTimeline";
import {
    EMPTY_REVIEW,
    Review,
    ReviewHistory,
    ReviewSaver,
    ReviewedRow,
    SaveState,
    canonical,
    candidates,
    confirmedCount,
    holders,
    keptRows,
    nextUnconfirmed,
    readReview,
    recordEdit,
    removedRows,
    reviewedRows,
    resultTitle,
    startHistory,
    stepHistory,
    withConfirmed,
    withEdge,
    withRangeReset,
    withRemoved,
    withRestored,
    withResult,
    withSkin,
} from "./archiveReview";
import Preview, {useSetPlayback} from "./Preview";
import {proposals, readTags} from "./archiveNames";
import Timeline from "./Timeline";
import {TemplateEntry} from "./archiveTemplates";
import {BASE, messageOf, getData} from "./archiveApi";
import SetList, {thumbOf} from "./SetList";
import SetDetails, {DetailEdits} from "./SetDetails";
import ExportBar from "./ExportBar";

// A job's sets: the list, the preview, the selected set and the timeline, and
// the review they edit.

const LIST_WIDTH = 380;
const DETAIL_WIDTH = 300;
// The set view's room around the set where it can be edited (seconds): an
// edge dragged out of the set has somewhere to go.
const SET_VIEW_MARGIN = 30;

// The saves a job's review left going when its view closed (the saver's
// dispose): a view opened on the job again reads the review after them, so
// its GET never overtakes the last PUT.
const pendingSaves = new Map<string, Promise<unknown>>();

// Why the chapters' text was not made (copyChapters).
type ChaptersStop = {kind: "unsaved" | "none"} | {kind: "api"; error: unknown};

// GET /jobs/<id>/chapters: the YouTube chapters of the confirmed sets.
interface ChaptersAnswer {
    chapters: {at: number; label: string}[];
    text: string;
    valid: boolean;
    problems: string[];
}

// The review screen of a job with sets (ADR-006 A3): the mock's grid -- the
// set list, the preview and the details over the timeline. Its keys work
// within it, not while typing (archivePreview.keyAction). A finished job's
// review (A4) is read with it and, in the desktop's window, edited there:
// each change is saved (ReviewSaver: one PUT of the whole review after the
// edits stop) and the export saves what is pending first. A removed set is
// out of the list, the timeline, the keys and the counts: it is in the
// list's fold of removed sets, which puts it back.
export default function SetsView({job, sets, setNo, onSetNo, readOnly, shell, onAct, templates,
                                  onTemplates, hidden = false}: {
    job: Job;
    sets: SetsJson;
    setNo: number | null;
    onSetNo: (no: number) => void;
    readOnly: boolean;
    // The page's probe: the desktop's shared view (the plugin actions).
    shell: boolean;
    onAct: (action: string, body?: object) => Promise<void>;
    templates: TemplateEntry[] | null;
    onTemplates: () => void;
    // Under the templates' view: kept as it is, its video paused.
    hidden?: boolean;
}) {
    const [filter, setFilter] = React.useState<SetFilter>("all");
    const [view, setView] = React.useState<TimelineView>("all");
    const [time, setTime] = React.useState(0);
    const [duration, setDuration] = React.useState(0);
    const [playing, setPlaying] = React.useState(false);
    const [history, setHistory] = React.useState<ReviewHistory | null>(null);
    const review = history?.review ?? null;
    const dismissed = history?.dismissed;
    const [reviewError, setReviewError] = React.useState("");
    const [save, setSave] = React.useState<SaveState>({status: "idle"});
    const [starting, setStarting] = React.useState(false);
    // The preview's player (its <video>, or YouTube's embedded one), once
    // it can be driven.
    const playerRef = React.useRef<PreviewPlayer | null>(null);
    const root = React.useRef<HTMLDivElement>(null);
    const saver = React.useRef<ReviewSaver<Review> | null>(null);
    // A key moved the selection from a focused set row: the focus follows
    // (Enter on the next row confirms it, not picks the last one again).
    const followFocus = React.useRef(false);
    const done = job.state === "done";
    const editable = !readOnly && done && review !== null;

    const [matches, setMatches] = React.useState(new Map<number, SetResult>());
    React.useEffect(() => {
        let live = true;
        setMatches(new Map());
        if (done && !readOnly && sets.unused_sets?.length) {
            readTags(sets).catch(() => new Map<string, string[]>()).then((readings) => {
                if (live) {
                    setMatches(proposals(sets, readings));
                }
            });
        }
        return () => { live = false; };
    }, [sets, done, readOnly]);

    const {shown, removed} = React.useMemo(() => {
        const reviewed = reviewedRows(sets.sets, review ?? EMPTY_REVIEW);
        if (editable && matches.size) {
            const held = holders(reviewed, null);
            for (const r of reviewed) {
                const result = matches.get(r.no);
                if (result && !r.removed && !r.confirmed && !r.set && !r.setEdited
                    && !dismissed?.has(r.no) && !held.has(canonical(result))) {
                    r.set = result;
                    r.title = resultTitle(result);
                    r.proposed = true;
                    r.needs_review = true;
                }
            }
        }
        return {shown: {...sets, sets: keptRows(reviewed)},
                removed: removedRows(reviewed)};
    }, [sets, review, matches, dismissed, editable]);
    const rows = filterSets(shown.sets, filter) as ReviewedRow[];
    // A removed set is not selected (nor edited).
    const row = shown.sets.find((r) => r.no === setNo) ?? null;
    const playback = useSetPlayback(row, playerRef, setTime, playing, setPlaying);
    const original = row === null ? null
        : sets.sets.find((r) => r.no === setNo) ?? null;
    const videoEnd = typeof sets.duration === "number"
        && Number.isFinite(sets.duration) && sets.duration > 0
        ? sets.duration : null;

    // The skins of the games the job's results name (A6), by the game's
    // codename (GET /archive/characters): the colours a set's characters can
    // be drawn in. A game that cannot be read has none: no colour to pick.
    const [skinTables, setSkinTables] =
        React.useState<Record<string, GameSkins>>({});
    const gamesKey = React.useMemo(() => Array.from(new Set(
        candidates(sets).map((set) => setCharacters(set)?.game)
            .filter((game): game is string => Boolean(game)))).sort().join("\n"),
        [sets]);
    React.useEffect(() => {
        let live = true;
        gamesKey.split("\n").filter(Boolean).forEach((game) => {
            getData<{characters: unknown}>(
                `${BASE}/characters?game=${encodeURIComponent(game)}`).then(
                (data) => live && setSkinTables((now) => ({
                    ...now, [game]: readGameSkins(data.characters)})),
                () => undefined);
        });
        return () => {
            live = false;
        };
    }, [gamesKey]);

    // The job's review, saved as it changes (the saver is this job's: the
    // view is keyed by job). A save the server refuses (400: it no longer
    // fits the job's sets) is dropped and the server's review shown again.
    // Closing the view still sends what is waiting (pendingSaves).
    React.useEffect(() => {
        const path = `${BASE}/jobs/${encodeURIComponent(job.id)}/review`;
        let live = true;
        const made = new ReviewSaver<Review>(
            (value, options) => apiPut(path, {sets: value.sets}, options),
            (state) => {
                setSave(state);
                if (state.status === "error"
                    && apiErrorStatus(state.error) === 400) {
                    made.forget();
                    getData<{review: unknown}>(path).then((data) => {
                        // Not over an edit made since (it is being saved).
                        if (live && made.idle()) {
                            setHistory(startHistory(readReview(data.review)));
                        }
                    }, () => undefined);
                }
            });
        saver.current = made;
        return () => {
            live = false;
            const settled = made.dispose();
            pendingSaves.set(job.id, settled);
            settled.then(() => {
                if (pendingSaves.get(job.id) === settled) {
                    pendingSaves.delete(job.id);
                }
            });
            if (saver.current === made) {
                saver.current = null;
            }
        };
    }, [job.id]);
    React.useEffect(() => {
        setHistory(null);
        setReviewError("");
        if (!done) {
            return undefined;
        }
        let live = true;
        const path = `${BASE}/jobs/${encodeURIComponent(job.id)}/review`;
        // After the saves the job's last view left going.
        (pendingSaves.get(job.id) ?? Promise.resolve()).then(
            () => getData<{review: unknown}>(path)).then(
            (data) => live && setHistory(startHistory(readReview(data.review))),
            (e) => live && setReviewError(messageOf(e)));
        return () => {
            live = false;
        };
    }, [job.id, done]);

    // An operator may switch between the desktop and its browser tab.
    // Flush on leaving and pick up the other window's saves on return.
    // Never replace an edit pending locally or made during this read.
    React.useEffect(() => {
        if (!editable) {
            return;
        }
        let live = true;
        const flush = () => { void saver.current?.flush(); };
        const refresh = async () => {
            if (!saver.current?.idle()) {
                return;
            }
            try {
                const data = await getData<{review: unknown}>(
                    `${BASE}/jobs/${encodeURIComponent(job.id)}/review`);
                if (live && saver.current?.idle()) {
                    // A focus change alone keeps undo/redo. A different
                    // review starts its own history in this window.
                    const fresh = readReview(data.review);
                    if (canonical(fresh.sets) !== canonical(review?.sets)) {
                        setHistory(startHistory(fresh));
                    }
                }
            } catch {
                // A background refresh must not discard the visible review.
            }
        };
        window.addEventListener("blur", flush);
        window.addEventListener("focus", refresh);
        return () => {
            live = false;
            window.removeEventListener("blur", flush);
            window.removeEventListener("focus", refresh);
        };
    }, [job.id, editable, review]);
    // Leaving the page (a reload, the window closing) sends what is waiting,
    // in a request that outlives the page.
    React.useEffect(() => {
        const leave = () => saver.current?.sendOnUnload();
        window.addEventListener("beforeunload", leave);
        return () => window.removeEventListener("beforeunload", leave);
    }, []);

    // Opening the job (or coming back to it from the templates) hands the
    // keys to it (Space / arrows / N), without scrolling the page to it. A
    // hidden view's video does not play on (it would be heard).
    React.useEffect(() => {
        if (!hidden) {
            root.current?.focus({preventScroll: true});
            return;
        }
        try {
            playerRef.current?.pause();
        } catch {
            // A video that cannot play is not playing.
        }
    }, [hidden]);
    // Keep the selected set's row in view (after a filter reset too). Only a
    // set number goes into the selector.
    React.useEffect(() => {
        const number = setNumber(setNo);
        const follow = followFocus.current;
        followFocus.current = false;
        if (number !== null) {
            const element = root.current?.querySelector<HTMLElement>(
                `[data-archive-set="${number}"]`);
            element?.scrollIntoView?.({block: "nearest"});
            if (follow) {
                element?.focus({preventScroll: true});
            }
        }
    }, [setNo, filter]);

    const seek = (t: number) => {
        playback.sample.current = null;
        try {
            playerRef.current?.seek(t);
        } catch {
            // Not seekable yet: the time still shows where it was asked.
        }
        setTime(t);
    };
    // Selecting a different set lands on its edited IN. Another click in
    // that set seeks precisely. A set the filter hides (picked on the timeline) shows
    // all the sets again, so the list shows what is selected.
    const choose = (no: number | null, at?: number): number | null => {
        const next = shown.sets.find((r) => r.no === no);
        if (!next) {
            return null;
        }
        if (!rows.some((r) => r.no === next.no)) {
            setFilter("all");
        }
        onSetNo(next.no);
        seek(next.no === setNo && at !== undefined ? at : next.start);
        return next.no;
    };
    const togglePlay = () => {
        const player = playerRef.current;
        if (!player) {
            return;
        }
        try {
            if (player.paused()) {
                const t = player.currentTime();
                if (row && t !== null && (t < row.start || t >= row.end)) {
                    seek(row.start);
                }
                player.play();
            } else {
                player.pause();
            }
        } catch {
            // A video that cannot play: the preview says why.
        }
    };

    // A change of the selected set's review (or `set`'s): shown now, saved
    // soon.
    const applyHistory = (next: ReviewHistory) => {
        setHistory(next);
        if (next.review !== review) {
            saver.current?.push(next.review);
        }
    };
    const change = (make: (current: Review, set: SetRow) => Review,
                    set: SetRow | null = original,
                    options?: {dismiss?: boolean; gesture?: object}) => {
        if (!editable || !history || set === null) {
            return null;
        }
        const next = recordEdit(history, set.no, make(history.review, set), options);
        applyHistory(next);
        return next.review;
    };
    const step = (direction: "undo" | "redo") => {
        if (!editable || !history || !history[direction].length) {
            return;
        }
        const stack = history[direction];
        const no = stack[stack.length - 1].no;
        const next = stepHistory(history, direction);
        applyHistory(next);
        // Confirmation and removal can advance to another set. Reveal
        // the edited one again, including an undo of the last removal.
        const restored = reviewedRows(sets.sets, next.review).find((r) => r.no === no);
        if (restored?.removed) {
            if (setNo === no) {
                choose(setAfterRemoving(rows, no));
            }
        } else if (restored) {
            if (!filterSets([restored], filter).length) {
                setFilter("all");
            }
            if (setNo !== no || !row) {
                onSetNo(no);
                seek(restored.start);
            }
        }
        root.current?.focus({preventScroll: true});
    };
    // The position the preview is at: the player's own time when it has one.
    const position = () => {
        let current: number | null | undefined;
        try {
            current = playerRef.current?.currentTime();
        } catch {
            current = null;
        }
        return typeof current === "number" && Number.isFinite(current)
            ? current : time;
    };
    const setEdge = (edge: "start" | "end", t: number, gesture?: object) => {
        change((current, set) => withEdge(current, set, edge, t, videoEnd),
               original, {gesture});
    };
    const acceptProposal = (current: Review, set: SetRow) =>
        row?.proposed && row.set ? withResult(current, set, row.set) : current;
    // Confirm the selected set and go to the next one not confirmed; or
    // take a confirmation back (staying there) -> the set picked, or null.
    const confirm = (): number | null => {
        if (row === null) {
            return null;
        }
        const next = change((current, set) =>
            withConfirmed(acceptProposal(current, set), set, !row.confirmed));
        if (next !== null && !row.confirmed) {
            // A confirmed set no longer asks for review, so the "review"
            // filter drops it: the next one is looked for from its place
            // (it is kept in the rows searched), not from the top.
            const all = reviewedRows(sets.sets, next);
            const listed = new Set(filterSets(all, filter).map((r) => r.no));
            const picked = choose(nextUnconfirmed(
                all.filter((r) => listed.has(r.no) || r.no === row.no),
                row.no));
            if (picked === null && !listed.has(row.no)) {
                // The last one of the filter: all the sets are shown again
                // (the list shows what is selected) and the keys stay with
                // the view (the focused row is gone).
                setFilter("all");
                root.current?.focus({preventScroll: true});
            }
            return picked;
        }
        return null;
    };
    // Remove the selected set and go to the next listed one (else the one
    // before) -> the set picked, or null.
    const remove = (): number | null => {
        if (row === null || change(withRemoved) === null) {
            return null;
        }
        const picked = choose(setAfterRemoving(rows, row.no));
        if (picked === null) {
            // None left: the keys stay with the view (the focused row or
            // button is gone).
            root.current?.focus({preventScroll: true});
        }
        return picked;
    };
    // Put removed set `no` back: not confirmed, the worker's range and
    // result (none when another set holds it now).
    const restore = (no: number) => {
        change((current, set) => withRestored(current, sets.sets, set),
               sets.sets.find((r) => r.no === no) ?? null);
    };
    // The export and the thumbnails take the review the server has, and a
    // reanalysis keeps what of it fits the new sets: what is not saved yet
    // goes first.
    const afterSaving = async (action: string, body?: object) => {
        setStarting(true);
        try {
            if (await (saver.current?.flush() ?? Promise.resolve(true))) {
                await onAct(action, body);
            }
        } finally {
            setStarting(false);
        }
    };

    // Copy the YouTube chapters of the confirmed sets. The clipboard is asked
    // in the click itself with the text still to come (copyTextOnceMade);
    // meanwhile what is not saved yet goes first (GET .../chapters reads the
    // server's review). Too few (or too long) chapters are copied all the
    // same, with a warning.
    const copyChapters = () => {
        setStarting(true);
        // Why the text was not made (else the clipboard refused it).
        const made: {stop: ChaptersStop | null; answer: ChaptersAnswer | null}
            = {stop: null, answer: null};
        const text = (async () => {
            if (!await (saver.current?.flush() ?? Promise.resolve(true))) {
                made.stop = {kind: "unsaved"};
                throw new Error("the review was not saved");
            }
            let data: ChaptersAnswer;
            try {
                data = await getData<ChaptersAnswer>(
                    `${BASE}/jobs/${encodeURIComponent(job.id)}/chapters`
                    + `?opening=${encodeURIComponent(i18n.t("archive_chapters_opening"))}`);
            } catch (e) {
                made.stop = {kind: "api", error: e};
                throw e;
            }
            if (!data.text) {
                made.stop = {kind: "none"};
                throw new Error("no chapter");
            }
            made.answer = data;
            return data.text;
        })();
        return copyTextOnceMade(text).then(() => {
            const problems = made.answer?.problems ?? [];
            if (made.answer?.valid) {
                showSnackbar(i18n.t("archive_chapters_copied"), "success");
            } else {
                showSnackbar(i18n.t(problems.includes("too_few")
                    || !problems.includes("too_long")
                    ? "archive_chapters_copied_invalid"
                    : "archive_chapters_copied_too_long"), "warning");
            }
        }, () => {
            const stop = made.stop;
            if (stop === null) {
                showSnackbar(i18n.t("archive_chapters_copy_failed"), "error");
            } else if (stop.kind === "none") {
                showSnackbar(i18n.t("archive_chapters_none"), "info");
            } else if (stop.kind === "api") {
                showSnackbar(messageOf(stop.error), "error");
            }
            // Not saved: the save's own error is shown (as afterSaving).
        }).finally(() => setStarting(false));
    };

    const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
        const action = keyAction({
            key: event.key, ctrlKey: event.ctrlKey, altKey: event.altKey,
            metaKey: event.metaKey, shiftKey: event.shiftKey,
            repeat: event.repeat, defaultPrevented: event.defaultPrevented,
            isComposing: event.nativeEvent.isComposing,
        }, keyTargetKind(event.target));
        if (action === null) {
            return;
        }
        if (action === "undo" || action === "redo") {
            if (editable && history?.[action].length) {
                event.preventDefault();
                step(action);
            }
            return;
        }
        const editing = action === "setIn" || action === "setOut"
            || action === "confirm" || action === "remove";
        // The review's keys only where it can be edited, on a selected set:
        // else Enter keeps its own meaning.
        if (editing && (!editable || original === null)) {
            return;
        }
        event.preventDefault();
        const fromRow = Boolean(
            (event.target as HTMLElement | null)?.closest?.("[data-archive-set]"));
        let picked: number | null = null;
        if (action === "togglePlay") {
            togglePlay();
        } else if (action === "previousSet") {
            picked = choose(stepSet(rows, setNo, -1));
        } else if (action === "nextSet") {
            picked = choose(stepSet(rows, setNo, 1));
        } else if (action === "nextReview") {
            picked = choose(nextReviewSet(rows, setNo));
        } else if (action === "setIn") {
            setEdge("start", position());
        } else if (action === "setOut") {
            setEdge("end", position());
        } else if (action === "remove") {
            picked = remove();
        } else {
            picked = confirm();
        }
        // The focus follows a set the key picked from a row. A key that left
        // the selection where it was (the last row, nothing more to confirm)
        // has nothing to follow: a later pick by the mouse must not take it.
        followFocus.current = fromRow && picked !== null && picked !== setNo;
    };
    const edit: DetailEdits | undefined = editable ? {
        jobId: job.id,
        onOut: (t) => setEdge("end", t),
        onListen: (t, until) => {
            seek(t);
            playback.sample.current = until;
            playerRef.current?.play();
        },
        onEdge: (edge) => setEdge(edge, position()),
        onResetRange: () => change(withRangeReset),
        onAssign: (result) => change((current, set) => withResult(current, set, result),
                                     original, {dismiss: !result}),
        onConfirm: confirm,
        onRemove: remove,
        onSkin: (side, codename, skin) => change((current, set) =>
            withSkin(acceptProposal(current, set), set, side, codename, skin)),
        candidates: candidates(sets),
        held: holders(shown.sets.filter((r) => !r.proposed), setNo),
    } : undefined;
    const shownView = row === null ? "all" : view;
    return (
        <Box ref={root} tabIndex={-1} onKeyDown={onKeyDown}
             data-testid="archive-review"
             sx={{flex: 1, minHeight: 0, display: "flex",
                  flexDirection: "column", outline: "none"}}>
            {done ? (
                <ExportBar jobId={job.id} shell={shell} exported={job.export ?? null} total={shown.sets.length}
                           confirmed={confirmedCount(shown.sets)}
                           canExport={editable} readOnly={readOnly}
                           onUndo={editable && history?.undo.length ? () => step("undo") : undefined}
                           onRedo={editable && history?.redo.length ? () => step("redo") : undefined}
                           starting={starting} save={save}
                           reviewError={reviewError}
                           onExport={() => afterSaving("export")}
                           onChapters={copyChapters}
                           onCancel={() => onAct("cancel")}
                           templates={templates} event={sets.event}
                           analysisTemplate={sets.template}
                           onTemplates={onTemplates}
                           thumbs={job.thumbs ?? null}
                           onThumbs={() => afterSaving("thumbs")}
                           hasResults={job.has_results === true}
                           cached={job.analysis_cached === true}
                           onRedetect={() => afterSaving("reanalyze", {redetect: true})}
                           onReanalyze={(results) =>
                               afterSaving("reanalyze", {results})}/>
            ) : null}
            <Box sx={{flex: 1, minHeight: 0, display: "grid",
                      gridTemplateColumns:
                          `${LIST_WIDTH}px minmax(0, 1fr) ${DETAIL_WIDTH}px`,
                      gridTemplateRows: "minmax(0, 1fr) auto"}}>
                <SetList sets={shown} rows={rows} removed={removed}
                         jobId={job.id}
                         source={job.source} thumbs={job.thumbs ?? null}
                         skinTables={skinTables}
                         filter={filter}
                         onFilter={setFilter} selectedNo={setNo}
                         onSelect={(no) => choose(no)}
                         onRestore={editable ? restore : undefined}/>
                <Preview jobId={job.id}
                         extension={videoExtension(job.source, sets.source)}
                         row={row} source={job.source}
                         youtubeId={youtubeEmbedId(job.source, sets.source_id)}
                         playerRef={playerRef} time={time}
                         duration={Number.isFinite(duration) && duration > 0
                             ? duration : videoLength(sets)}
                         playing={playing} editable={editable}
                         onTogglePlay={togglePlay}
                         onPrevious={() => choose(stepSet(rows, setNo, -1))}
                         onNext={() => choose(stepSet(rows, setNo, 1))}
                         onTime={playback.onTime} onDuration={setDuration}
                         onPlaying={playback.onPlaying}/>
                <Box sx={{overflowY: "auto", minHeight: 0, borderLeft: "1px solid",
                          borderColor: "divider"}}>
                    <SetDetails row={row} original={original} sets={shown}
                                source={job.source} onSeek={seek} edit={edit}
                                skinTables={skinTables}
                                thumb={row === null ? null
                                    : thumbOf(job.id, job.thumbs, row.no)}/>
                </Box>
                <Box sx={{gridColumn: "1 / -1", minWidth: 0}}>
                    <Timeline sets={shown} rows={rows} selected={row}
                              view={shownView} onView={setView} time={time}
                              onSeek={seek} onPick={(no, t) => choose(no, t)}
                              onEdge={editable ? setEdge : undefined}
                              range={timelineRange(shown, shownView, row,
                                                   editable ? SET_VIEW_MARGIN : 0)}/>
                </Box>
            </Box>
        </Box>
    );
}
