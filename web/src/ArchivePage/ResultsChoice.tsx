import React from "react";
import {useSelector} from "react-redux";
import {
    Alert,
    Button,
    FormControl,
    FormControlLabel,
    InputLabel,
    LinearProgress,
    MenuItem,
    Radio,
    RadioGroup,
    Select,
    Stack,
    TextField,
    Typography,
} from "@mui/material";
import i18n from "../i18n/config";
import {ReduxState} from "../redux/store";
import {DARK_TOKENS as tokens} from "../themes";
import {apiPost} from "../api";
import {MatchLogDay, PrepareSummary, dayText, sourceCounts} from "./archiveSets";
import {BASE, messageOf, getData} from "./archiveApi";

// The results a job splits its sets by: the new job's form and a job's
// reanalysis (JobForms) choose them the same way.

type ResultsMode = "none" | "startgg" | "matchlog" | "json";

// The results ready for the job (POST results:prepare, A5).
interface Prepared {
    results: object;
    summary: PrepareSummary;
}

// The preparation reaches start.gg: an event of many pages, each retried
// on a busy answer (the footer shows its pages). The server gives up after
// 120 s (StartGGDataProvider.ARCHIVE_FETCH_DEADLINE_SECS) and says so; the
// page waits a little longer, to hear it.
const PREPARE_TIMEOUT_MS = 150000;
// The match log's tournament picks: the whole day, or one name ("" is the
// records with no tournament name, which a Select cannot take as a value).
const WHOLE_DAY = "*";
const NAMED = "=";

// A start.gg event URL: the form TournamentService saves the tournament in
// (start.gg/tournament/<t>/event/<e>), which FetchEventResults takes.
const STARTGG_EVENT_URL = /start\.gg\/tournament\/[^/?#]+\/event\/[^/?#]+/;

// The loaded tournament's URL (the state's tournamentInfo.url, the URL set
// last) when it is a start.gg event; "" otherwise (none loaded, a Hivee
// event): the new job's results default to it.
function useLoadedEventUrl(): string {
    return useSelector((state: ReduxState) => {
        const url = (state.autonaState.autonaState as unknown as
            {tournamentInfo?: {url?: unknown}}).tournamentInfo?.url;
        return typeof url === "string" && STARTGG_EVENT_URL.test(url)
            ? url : "";
    });
}

async function prepareResults(body: object): Promise<Prepared> {
    const text = await apiPost(`${BASE}/results:prepare`, body,
                               {timeoutMs: PREPARE_TIMEOUT_MS});
    return (JSON.parse(text) as {data: Prepared}).data;
}

// The prepared results' summary: how many sets, where their characters
// came from (A5).
function PreparedSummary({prepared, mode}: {
    prepared: Prepared;
    mode: ResultsMode;
}) {
    const {summary} = prepared;
    const counts = sourceCounts(summary);
    return (
        <Alert severity="success" sx={{mt: 1}}
               data-testid="archive-results-summary">
            <Typography variant="body2" fontWeight={700}>
                {i18n.t("archive_results_summary", {count: summary.sets})}
            </Typography>
            {counts.length > 0 ? (
                <Typography variant="body2">
                    {i18n.t("archive_results_characters")}:{" "}
                    {counts.map(([key, n]) =>
                        `${i18n.t(`archive_char_source_${key}`)} ${n}`)
                        .join(" · ")}
                </Typography>
            ) : null}
            {mode === "startgg" ? (
                <Typography variant="body2">
                    {i18n.t("archive_results_records",
                            {count: summary.records})}
                </Typography>
            ) : null}
            {summary.sources.mains ? (
                <Typography variant="body2" sx={{color: tokens.textMuted}}>
                    {i18n.t("archive_results_estimate_note")}
                </Typography>
            ) : null}
        </Alert>
    );
}

// The results' choice of a job (A5): the kind (none, start.gg, Autona's
// match log, a JSON file), what that kind needs and the results prepared
// from it (POST results:prepare). The new job's form and the reanalysis of
// a job already analysed share it. Until the results are touched (a kind
// chosen, the URL typed, results asked for), they follow the loaded
// tournament: a start.gg event's URL ready to fetch, else none (a job split
// by the text on screen alone) -- or, where none cannot be chosen
// (`allowNone` false), start.gg with no URL yet. Once touched, what the
// owner picked stays.
interface ResultsChoice {
    mode: ResultsMode;
    url: string;
    fileError: string;
    days: MatchLogDay[] | null;
    daysError: string;
    date: string;
    tournament: string;
    prepared: Prepared | null;
    preparing: boolean;
    prepareError: string;
    choose: (next: ResultsMode) => void;
    typeUrl: (next: string) => void;
    pickDate: (next: string) => void;
    pickTournament: (next: string) => void;
    prepare: (body: object) => Promise<void>;
    onFile: (file: File | undefined) => Promise<void>;
}

export function useResultsChoice(readOnly: boolean,
                                 allowNone: boolean): ResultsChoice {
    const loadedUrl = useLoadedEventUrl();
    const unloaded: ResultsMode = allowNone ? "none" : "startgg";
    const [touched, setTouched] = React.useState(false);
    const [followed, setFollowed] = React.useState(loadedUrl);
    const [mode, setMode] = React.useState<ResultsMode>(
        loadedUrl ? "startgg" : unloaded);
    const [fileError, setFileError] = React.useState("");
    const [url, setUrl] = React.useState(loadedUrl);
    // Untouched, nothing is asked for or read yet: the loaded tournament
    // (it came with the state after the form opened, or changed) is taken
    // as it is.
    if (!touched && loadedUrl !== followed) {
        setFollowed(loadedUrl);
        setMode(loadedUrl ? "startgg" : unloaded);
        setUrl(loadedUrl);
    }
    const [days, setDays] = React.useState<MatchLogDay[] | null>(null);
    const [daysError, setDaysError] = React.useState("");
    const [date, setDate] = React.useState("");
    const [tournament, setTournament] = React.useState(WHOLE_DAY);
    const [prepared, setPrepared] = React.useState<Prepared | null>(null);
    const [preparing, setPreparing] = React.useState(false);
    const [prepareError, setPrepareError] = React.useState("");
    // The latest preparation asked: an earlier one's late answer, or one
    // the form stopped waiting for (another choice, unmounted), is dropped.
    const asked = React.useRef(0);
    // The latest list of days asked, the same way: one the form no longer
    // waits for (another choice, unmounted) is dropped.
    const daysAsked = React.useRef(0);

    React.useEffect(() => () => {
        asked.current += 1;
        daysAsked.current += 1;
    }, []);

    // The results no longer answer what is picked: they are asked again.
    const forget = () => {
        asked.current += 1;
        setPrepared(null);
        setPrepareError("");
        setPreparing(false);
    };
    const prepare = async (body: object) => {
        setTouched(true);
        asked.current += 1;
        const mine = asked.current;
        setPrepared(null);
        setPrepareError("");
        setPreparing(true);
        try {
            const answer = await prepareResults(body);
            if (asked.current === mine) {
                setPrepared(answer);
            }
        } catch (e) {
            if (asked.current === mine) {
                setPrepareError(messageOf(e));
            }
        } finally {
            if (asked.current === mine) {
                setPreparing(false);
            }
        }
    };
    const loadDays = async () => {
        daysAsked.current += 1;
        const mine = daysAsked.current;
        setDaysError("");
        try {
            const found = (await getData<{days: MatchLogDay[]}>(
                `${BASE}/match-logs`)).days;
            if (daysAsked.current !== mine) {
                return;
            }
            setDays(found);
            setDate(found[0]?.date ?? "");
            setTournament(WHOLE_DAY);
        } catch (e) {
            if (daysAsked.current === mine) {
                setDaysError(messageOf(e));
            }
        }
    };
    const choose = (next: ResultsMode) => {
        setTouched(true);
        daysAsked.current += 1;
        setMode(next);
        setFileError("");
        forget();
        if (next === "matchlog") {
            loadDays();
        }
    };
    const onFile = async (file: File | undefined) => {
        forget();
        // Another choice (or file) while this one is read drops it.
        const mine = asked.current;
        setFileError("");
        if (!file) {
            return;
        }
        let parsed: unknown;
        try {
            parsed = JSON.parse(await file.text());
            if (typeof parsed !== "object" || parsed === null) {
                throw new Error("object expected");
            }
        } catch (e) {
            if (asked.current === mine) {
                setFileError(i18n.t("archive_results_parse_error",
                                    {message: (e as Error).message}));
            }
            return;
        }
        if (asked.current !== mine) {
            return;
        }
        // Checked and given the characters it lacks (the players' mains);
        // the browser cannot (SHELL), and cannot start the job either.
        if (!readOnly) {
            await prepare({kind: "json", results: parsed});
        }
    };
    const typeUrl = (next: string) => {
        setTouched(true);
        setUrl(next);
        forget();
    };
    const pickDate = (next: string) => {
        setDate(next);
        setTournament(WHOLE_DAY);
        forget();
    };
    const pickTournament = (next: string) => {
        setTournament(next);
        forget();
    };
    return {mode, url, fileError, days, daysError, date, tournament, prepared,
            preparing, prepareError, choose, typeUrl, pickDate, pickTournament,
            prepare, onFile};
}

// The results' choice (useResultsChoice) as the new job's form and the
// reanalysis show it: the kinds (none only where it may be chosen), what
// the kind picked needs, and the results prepared or why not.
export function ResultsChoiceFields({choice, readOnly, allowNone}: {
    choice: ResultsChoice;
    readOnly: boolean;
    allowNone: boolean;
}) {
    const {mode, url, days, date, tournament, prepared, preparing} = choice;
    const day = days?.find((each) => each.date === date) ?? null;
    return (
        <FormControl>
            <Typography variant="caption"
                        sx={{color: tokens.textMuted}}>
                {i18n.t("archive_results")}
            </Typography>
            <RadioGroup row value={mode}
                        onChange={(e) =>
                            choice.choose(e.target.value as ResultsMode)}>
                {allowNone ? (
                    <FormControlLabel value="none" control={<Radio/>}
                                      label={i18n.t("archive_results_none")}/>
                ) : null}
                <FormControlLabel value="startgg" control={<Radio/>}
                                  label={i18n.t("archive_results_startgg")}/>
                <FormControlLabel value="matchlog" control={<Radio/>}
                                  label={i18n.t("archive_results_matchlog")}/>
                <FormControlLabel value="json" control={<Radio/>}
                                  label={i18n.t("archive_results_json")}/>
            </RadioGroup>
            {mode === "none" ? (
                <Alert severity="warning" sx={{mt: 1}}
                       data-testid="archive-results-none-note">
                    {i18n.t("archive_results_none_note")}
                </Alert>
            ) : null}
            {mode === "startgg" ? (
                <Stack direction="row" spacing={1} alignItems="center">
                    <TextField size="small" fullWidth value={url}
                               label={i18n.t("archive_results_startgg_url")}
                               onChange={(e) => choice.typeUrl(e.target.value)}/>
                    <Button variant="outlined"
                            disabled={readOnly || preparing
                                      || url.trim() === ""}
                            onClick={() => choice.prepare(
                                {kind: "startgg", url: url.trim()})}>
                        {i18n.t("archive_results_fetch")}
                    </Button>
                </Stack>
            ) : null}
            {mode === "matchlog" ? (
                days === null ? (
                    choice.daysError ? (
                        <Alert severity="error">
                            {i18n.t("archive_results_matchlog_failed",
                                    {message: choice.daysError})}
                        </Alert>
                    ) : <LinearProgress/>
                ) : days.length === 0 ? (
                    <Typography variant="body2"
                                data-testid="archive-matchlog-empty"
                                sx={{color: tokens.textMuted}}>
                        {i18n.t("archive_results_matchlog_empty")}
                    </Typography>
                ) : (
                    <Stack direction="row" spacing={1} alignItems="center">
                        <FormControl size="small" sx={{minWidth: 180}}>
                            <InputLabel id="archive-matchlog-date">
                                {i18n.t("archive_results_matchlog_date")}
                            </InputLabel>
                            <Select labelId="archive-matchlog-date"
                                    value={date}
                                    label={i18n.t("archive_results_matchlog_date")}
                                    onChange={(e) =>
                                        choice.pickDate(String(e.target.value))}>
                                {days.map((each) => (
                                    <MenuItem key={each.date} value={each.date}>
                                        {`${dayText(each.date)} (${each.records})`}
                                    </MenuItem>
                                ))}
                            </Select>
                        </FormControl>
                        <FormControl size="small" sx={{minWidth: 220}}>
                            <InputLabel id="archive-matchlog-tournament">
                                {i18n.t("archive_results_matchlog_tournament")}
                            </InputLabel>
                            <Select labelId="archive-matchlog-tournament"
                                    value={tournament}
                                    label={i18n.t("archive_results_matchlog_tournament")}
                                    onChange={(e) => choice.pickTournament(
                                        String(e.target.value))}>
                                <MenuItem value={WHOLE_DAY}>
                                    {`${i18n.t("archive_results_matchlog_all")} (${day?.records ?? 0})`}
                                </MenuItem>
                                {(day?.tournaments ?? []).map((each) => (
                                    <MenuItem key={each.name}
                                              value={NAMED + each.name}>
                                        {`${each.name
                                            || i18n.t("archive_results_matchlog_unnamed")} (${each.records})`}
                                    </MenuItem>
                                ))}
                            </Select>
                        </FormControl>
                        <Button variant="outlined"
                                disabled={readOnly || preparing || !date}
                                onClick={() => choice.prepare({
                                    kind: "matchlog", date,
                                    tournament: tournament === WHOLE_DAY
                                        ? null
                                        : tournament.slice(NAMED.length),
                                })}>
                            {i18n.t("archive_results_load")}
                        </Button>
                    </Stack>
                )
            ) : null}
            {mode === "startgg" && prepared === null && !preparing ? (
                <Typography variant="body2"
                            data-testid="archive-results-fetch-hint"
                            sx={{color: tokens.textMuted}}>
                    {i18n.t("archive_results_fetch_hint")}
                </Typography>
            ) : null}
            {mode === "json" ? (
                <input type="file" accept=".json,application/json"
                       aria-label={i18n.t("archive_results_pick")}
                       onChange={(e) => choice.onFile(e.target.files?.[0])}/>
            ) : null}
            {choice.fileError ? <Alert severity="error" sx={{mt: 1}}>
                {choice.fileError}
            </Alert> : null}
            {preparing ? (
                <Stack spacing={0.5} sx={{mt: 1}}
                       data-testid="archive-results-preparing">
                    <Typography variant="body2"
                                sx={{color: tokens.textMuted}}>
                        {i18n.t("archive_results_preparing")}
                    </Typography>
                    <LinearProgress/>
                </Stack>
            ) : null}
            {choice.prepareError ? <Alert severity="error" sx={{mt: 1}}>
                {choice.prepareError}
            </Alert> : null}
            {prepared !== null && mode !== "none" ? (
                <PreparedSummary prepared={prepared} mode={mode}/>
            ) : null}
        </FormControl>
    );
}
