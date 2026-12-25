import React from "react";
import {
    Autocomplete,
    Box,
    Button,
    ListItemIcon,
    MenuItem,
    Stack,
    TextField,
    Typography,
} from "@mui/material";
import i18n from "../i18n/config";
import {BASE_URL} from "../env";
import {DARK_TOKENS as tokens} from "../themes";
import {
    GameSkins,
    SetCharacters,
    SetResult,
    SetRow,
    SetsJson,
    formatClock,
    formatDuration,
    rowText,
    scoreText,
    unusedText,
    nameMatchText,
    correctedText,
    characterIcon,
    isEstimate,
    setCharacters,
} from "./archiveSets";
import {bestShare, gameNames} from "./archiveTimeline";
import {ReviewedRow, SetSkins, Side, canonical, sameResult} from "./archiveReview";
import CommentaryOut from "./CommentaryOut";
import {TimeLink, SideIcons, EstimateBadge} from "./parts";

// The right column of a job's sets (SetsView): the selected set.

const SKIN_ICON = 24;

// The colours `side`'s characters are drawn in on the set's thumbnail (A6):
// a select for each character with more than one skin in the game's files
// (`table`), showing their icons; disabled without `onSkin` (the review
// cannot be edited). None while the game's skins are not read.
function SkinSelects({characters, side, skins, table, onSkin}: {
    characters: SetCharacters;
    side: Side;
    skins: SetSkins;
    table: GameSkins | null;
    onSkin?: (side: Side, codename: string, skin: number) => void;
}) {
    const pickable = characters[side].filter(
        (codename) => (table?.[codename]?.length ?? 0) > 1);
    if (table === null || pickable.length === 0) {
        return null;
    }
    return (
        <Box sx={{display: "flex", flexWrap: "wrap", gap: 0.5, mt: 0.5}}>
            {pickable.map((codename) => {
                const options = table[codename];
                const chosen = skins[side]?.[codename] ?? 0;
                return (
                    <TextField key={codename} select size="small"
                               label={i18n.t("top8_color")}
                               data-testid={`archive-skin-${side}-${codename}`}
                               disabled={!onSkin}
                               value={options.some((row) => row.skin === chosen)
                                   ? String(chosen) : ""}
                               onChange={(event) => onSkin?.(
                                   side, codename, Number(event.target.value))}
                               sx={{width: 104}}>
                        {options.map((row, index) => {
                            const path = characterIcon(characters.game, row.icon);
                            return (
                                <MenuItem key={row.skin} value={String(row.skin)}>
                                    <ListItemIcon sx={{minWidth: SKIN_ICON + 8}}>
                                        {path !== null ? (
                                            <img alt="" src={`${BASE_URL}${path}`}
                                                 width={SKIN_ICON}
                                                 height={SKIN_ICON}/>
                                        ) : null}
                                    </ListItemIcon>
                                    {index + 1}
                                </MenuItem>
                            );
                        })}
                    </TextField>
                );
            })}
        </Box>
    );
}

// A line of the details that seeks the preview to `seconds` when clicked
// (the mock's game rows). Its time is the YouTube link as every time shown
// is (D6), which opens YouTube instead of seeking.
function SeekRow({seconds, source, sourceId, onSeek, columns, children,
                  testId}: {
    seconds: number;
    source?: string | null;
    sourceId?: string | null;
    onSeek: (t: number) => void;
    columns: string;
    children?: React.ReactNode;
    testId?: string;
}) {
    return (
        <Box onClick={() => onSeek(seconds)} title={i18n.t("archive_detail_seek")}
             data-testid={testId}
             sx={{display: "grid", gridTemplateColumns: columns, gap: 1,
                  alignItems: "center", py: 0.25, px: 0.5, mx: -0.5,
                  borderRadius: 1, cursor: "pointer",
                  fontVariantNumeric: "tabular-nums",
                  "&:hover": {bgcolor: tokens.bgTertiary}}}>
            <span onClick={(event) => {
                // A link opens YouTube; plain text (a local file) seeks.
                if ((event.target as HTMLElement).closest("a")) {
                    event.stopPropagation();
                }
            }}>
                <TimeLink source={source} sourceId={sourceId}
                          seconds={seconds}/>
            </span>
            {children}
        </Box>
    );
}

function Note({color, children}: {color: string; children: React.ReactNode}) {
    return (
        <Box sx={{display: "flex", gap: 1, p: 1, borderRadius: 1,
                  bgcolor: tokens.bgSecondary, fontSize: "0.8rem"}}>
            <Box component="i" sx={{flexShrink: 0, width: 8, height: 8, mt: 0.6,
                                    borderRadius: "50%", bgcolor: color}}/>
            <span>{children}</span>
        </Box>
    );
}

function Field({label, children}: {label: string; children: React.ReactNode}) {
    return (
        <Typography variant="caption" component="div"
                    sx={{color: tokens.textMuted, mt: 1}}>
            {label}
            <Box sx={{color: tokens.textPrimary, fontSize: "0.85rem", mt: 0.25}}>
                {children}
            </Box>
        </Typography>
    );
}

// What the details edit (A4), where the review can be edited: IN / OUT at
// the current position or back to the worker's, the result given (one of
// the job's, each to one set: the others' are disabled), confirmed, the
// set removed, or a character's colour on its thumbnail (A6).
export interface DetailEdits {
    jobId: string;
    onOut: (time: number) => void;
    onListen: (time: number, until: number) => void;
    onEdge: (edge: "start" | "end") => void;
    onResetRange: () => void;
    onAssign: (result: SetResult | null) => void;
    onConfirm: () => void;
    onRemove: () => void;
    onSkin: (side: Side, codename: string, skin: number) => void;
    candidates: SetResult[];
    // canonical(result) -> the set that holds it.
    held: Map<string, number>;
}

function searchName(name: string | null | undefined): string {
    return (name ?? "").normalize("NFKC").toLowerCase()
        .replace(/[ァ-ヶ]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 96));
}

function AssignSelect({row, edit}: {row: ReviewedRow; edit: DetailEdits}) {
    // Use stable indices into the full list, including when two rounds
    // have identical labels. -1 is the explicit "no result" choice.
    const index = row.set ? edit.candidates.findIndex(
        (c) => sameResult(c, row.set)) : -1;
    const holder = (i: number) => i < 0 ? undefined
        : edit.held.get(canonical(edit.candidates[i]));
    return (
        <Autocomplete<number, false, true>
            key={row.no} data-testid="archive-assign" size="small" fullWidth
            sx={{mt: 1}} value={index} disableClearable selectOnFocus
            options={[-1, ...edit.candidates.map((_, i) => i)]}
            getOptionKey={(i) => i}
            getOptionDisabled={(i) => holder(i) !== undefined}
            getOptionLabel={(i) => {
                if (i < 0) {
                    return i18n.t("archive_detail_assign_none");
                }
                const no = holder(i);
                return unusedText(edit.candidates[i]) + (no === undefined ? ""
                    : " " + i18n.t("archive_detail_assign_taken", {no}));
            }}
            filterOptions={(options, {inputValue}) => {
                const words = searchName(inputValue).split(/\s+/).filter(Boolean);
                if (!words.length) {
                    return options;
                }
                return options.filter((i) => {
                    if (i < 0) {
                        return false;
                    }
                    const {p1, p2} = edit.candidates[i];
                    const names = [searchName(p1), searchName(p2)];
                    return words.every((word) => names.some((s) => s.includes(word)));
                });
            }}
            noOptionsText={i18n.t("archive_search_empty")}
            onChange={(_, i) => edit.onAssign(i < 0 ? null : edit.candidates[i])}
            renderInput={(params) => (
                <TextField {...params} label={i18n.t("archive_detail_assign")}
                           helperText={i18n.t("archive_search_help")}/>
            )}/>
    );
}

function DetailThumb({path}: {path: string}) {
    const [gone, setGone] = React.useState(false);
    React.useEffect(() => setGone(false), [path]);
    return gone ? null : (
        <Box component="img" alt="" src={`${BASE_URL}${path}`}
             data-testid="archive-detail-thumb"
             onError={() => setGone(true)}
             sx={{width: "100%", aspectRatio: "16 / 9", objectFit: "contain",
                  borderRadius: 1, bgcolor: tokens.bgSecondary, mt: 0.5}}/>
    );
}

// The selected set as reviewed (`original`: as the worker found it). Read
// only without `edit` (a job not done, this PC's browser).
export default function SetDetails({row, original, sets, source, thumb, skinTables, onSeek,
                                    edit}: {
    row: ReviewedRow | null;
    original: SetRow | null;
    sets: SetsJson;
    source?: string | null;
    // The set's thumbnail (A6), when it has one.
    thumb?: string | null;
    skinTables: Record<string, GameSkins>;
    onSeek: (t: number) => void;
    edit?: DetailEdits;
}) {
    if (row === null) {
        return (
            <Typography sx={{p: 2, color: tokens.textMuted}}>
                {i18n.t("archive_detail_pick")}
            </Typography>
        );
    }
    const result = row.set ?? null;
    const players = result?.p1 && result?.p2
        ? `${result.p1} vs ${result.p2}` : null;
    const heading = players ?? (row.needs_review
        ? i18n.t("archive_detail_review_block")
        : rowText(row, i18n.t("archive_no_match")));
    const sub = result
        ? [sets.event, result.round].filter(Boolean).join(" · ")
        : i18n.t("archive_no_match");
    const score = scoreText(row);
    const total = typeof result?.s1 === "number" && typeof result?.s2 === "number"
        ? result.s1 + result.s2 : null;
    const corrected = correctedText(row.corrected_games);
    const correctedGames = new Set(Array.isArray(row.corrected_games)
        ? row.corrected_games : []);
    const games = row.game_spans ?? [];
    const characters = setCharacters(result);
    const table = characters ? skinTables[characters.game] ?? null : null;
    return (
        <Stack spacing={0.5} sx={{p: 2}} data-testid="archive-details">
            <Typography variant="caption" sx={{color: tokens.textMuted}}>
                {i18n.t("archive_details")} #{row.no}
            </Typography>
            <Typography variant="subtitle1" fontWeight={700}
                        sx={{wordBreak: "break-word"}}>
                {heading}
            </Typography>
            {sub ? (
                <Typography variant="body2" sx={{color: tokens.textSecondary}}>
                    {sub}
                </Typography>
            ) : null}
            {thumb ? <DetailThumb path={thumb}/> : null}
            {edit ? (
                <Stack direction="row" spacing={1}>
                    <Button size="small" data-testid="archive-confirm"
                            variant={row.confirmed ? "outlined" : "contained"}
                            onClick={edit.onConfirm}>
                        {row.confirmed ? i18n.t("archive_detail_unconfirm")
                            : i18n.t("archive_detail_confirm")}
                    </Button>
                    {/* No confirmation: the removed sets' fold puts it back. */}
                    <Button size="small" color="error" variant="text"
                            data-testid="archive-remove"
                            onClick={edit.onRemove}>
                        {i18n.t("archive_detail_remove")}
                    </Button>
                </Stack>
            ) : row.confirmed ? (
                <Typography variant="body2" sx={{color: tokens.positive}}>
                    ✓ {i18n.t("archive_confirmed_badge")}
                </Typography>
            ) : null}
            {row.proposed ? (
                <Note color={tokens.gold}>{i18n.t("archive_name_proposal")}</Note>
            ) : null}
            {edit ? <AssignSelect row={row} edit={edit}/> : null}
            {row.title && !row.setEdited ? (
                <Field label={i18n.t("archive_detail_title")}>
                    <Box sx={{wordBreak: "break-word"}}>{row.title}</Box>
                </Field>
            ) : null}
            {corrected ? (
                <Note color={tokens.negative}>
                    {i18n.t("archive_detail_corrected")}: {corrected}
                </Note>
            ) : null}
            {row.reason && !row.confirmed ? (
                <Note color={tokens.gold}>
                    {i18n.t("archive_detail_reason")}: {row.reason}
                </Note>
            ) : null}
            <Field label={i18n.t("archive_detail_bounds")}>
                {([["IN", row.start], ["OUT", row.end]] as [string, number][])
                    .map(([edge, seconds]) => (
                        <SeekRow key={edge} seconds={seconds} source={source}
                                 sourceId={sets.source_id} onSeek={onSeek}
                                 columns="34px 1fr">
                            <Box component="span"
                                 sx={{order: -1, color: tokens.textMuted}}>
                                {edge}
                            </Box>
                        </SeekRow>
                    ))}
                {row.rangeEdited && original ? (
                    <Box data-testid="archive-detected-range"
                         sx={{color: tokens.textMuted, fontSize: "0.75rem"}}>
                        {i18n.t("archive_detail_detected", {
                            start: formatClock(original.start),
                            end: formatClock(original.end)})}
                    </Box>
                ) : null}
                {edit ? (
                    <Stack direction="row" spacing={0.5} sx={{mt: 0.5}}>
                        <Button size="small" variant="outlined"
                                onClick={() => edit.onEdge("start")}>
                            {i18n.t("archive_detail_set_in")}
                        </Button>
                        <Button size="small" variant="outlined"
                                onClick={() => edit.onEdge("end")}>
                            {i18n.t("archive_detail_set_out")}
                        </Button>
                        {row.rangeEdited ? (
                            <Button size="small" onClick={edit.onResetRange}>
                                {i18n.t("archive_detail_reset_range")}
                            </Button>
                        ) : null}
                    </Stack>
                ) : null}
                {edit ? (
                    <CommentaryOut key={`${row.no}-${row.end}`} row={row} sets={sets}
                                   jobId={edit.jobId} onApply={edit.onOut}
                                   onListen={edit.onListen}/>
                ) : null}
            </Field>
            <Field label={i18n.t("archive_detail_result")}>
                <Box component="dl" sx={{m: 0, display: "grid", gap: "2px 8px",
                                         gridTemplateColumns: "88px 1fr",
                                         "& dt": {color: tokens.textMuted},
                                         "& dd": {m: 0}}}>
                    {score ? (
                        <>
                            <dt>{i18n.t("archive_detail_score")}</dt>
                            <dd>{`${result?.p1 ?? ""} ${score} ${result?.p2 ?? ""}`.trim()}</dd>
                        </>
                    ) : null}
                    {result?.c1 || result?.c2 ? (
                        <>
                            <dt>{i18n.t("archive_detail_characters")}</dt>
                            <dd data-testid="archive-detail-characters">
                                {(["c1", "c2"] as const).map((side) => (
                                    <React.Fragment key={side}>
                                        <Box sx={{display: "flex", gap: 0.5,
                                                  alignItems: "center"}}>
                                            <SideIcons characters={characters}
                                                       side={side} size={24}
                                                       skins={row.skins}
                                                       table={table}/>
                                            <span>{result?.[side] || "—"}</span>
                                        </Box>
                                        {characters !== null ? (
                                            <SkinSelects characters={characters}
                                                         side={side}
                                                         skins={row.skins}
                                                         table={table}
                                                         onSkin={edit?.onSkin}/>
                                        ) : null}
                                    </React.Fragment>
                                ))}
                                {isEstimate(result) ? <EstimateBadge/> : null}
                            </dd>
                        </>
                    ) : null}
                    <dt>{i18n.t("archive_detail_games")}</dt>
                    <dd>
                        {row.games ?? games.length}
                        {total !== null ? (
                            <Box component="span"
                                 sx={{ml: 1, color: total === (row.games ?? games.length)
                                     ? tokens.positive : tokens.negative}}>
                                {total === (row.games ?? games.length)
                                    ? `✓ ${i18n.t("archive_detail_score_match")}`
                                    : `! ${i18n.t("archive_detail_score_mismatch")}`}
                            </Box>
                        ) : null}
                    </dd>
                    <dt>{i18n.t("archive_detail_name_match")}</dt>
                    <dd>{nameMatchText(row.name_match)}</dd>
                    <dt>{i18n.t("archive_detail_length")}</dt>
                    <dd>{formatDuration(row.end - row.start)}</dd>
                </Box>
            </Field>
            {games.length > 0 ? (
                <Field label={i18n.t("archive_detail_game_list")}>
                    {games.map((game, index) => {
                        const share = bestShare(gameNames(sets, game));
                        const start = Number(game?.[0]);
                        const end = Number(game?.[1]);
                        return (
                            <SeekRow key={index} seconds={start} source={source}
                                     sourceId={sets.source_id} onSeek={onSeek}
                                     columns="64px 12px 1fr 40px"
                                     testId={`archive-detail-game-${index + 1}`}>
                                <Box component="span"
                                     title={correctedGames.has(index + 1)
                                         ? i18n.t("archive_legend_corrected")
                                         : undefined}
                                     sx={{color: tokens.negative}}>
                                    {correctedGames.has(index + 1) ? "●" : ""}
                                </Box>
                                <Box title={`OCR ${Math.round(share * 100)}%`}
                                     sx={{height: 5, borderRadius: 3,
                                          bgcolor: tokens.bgQuaternary,
                                          overflow: "hidden"}}>
                                    <Box sx={{height: "100%",
                                              width: `${Math.round(share * 100)}%`,
                                              bgcolor: "#2a78d6"}}/>
                                </Box>
                                <Box component="span"
                                     sx={{color: tokens.textMuted,
                                          textAlign: "right"}}>
                                    {formatDuration(end - start)}
                                </Box>
                            </SeekRow>
                        );
                    })}
                </Field>
            ) : null}
        </Stack>
    );
}
