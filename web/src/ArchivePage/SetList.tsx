import React from "react";
import {
    Box,
    Button,
    Stack,
    ToggleButton,
    ToggleButtonGroup,
    Tooltip,
    Typography,
} from "@mui/material";
import i18n from "../i18n/config";
import {BASE_URL} from "../env";
import {DARK_TOKENS as tokens} from "../themes";
import {
    GameSkins,
    JobThumbs,
    SetFilter,
    SetsJson,
    formatDuration,
    rowText,
    scoreText,
    unusedText,
    isEstimate,
    setCharacters,
} from "./archiveSets";
import {framePath, thumbPath} from "./archivePreview";
import {ReviewedRow} from "./archiveReview";
import {TimeLink, SideIcons, EstimateBadge} from "./parts";

// The left column of a job's sets (SetsView): the list and its filter.

function SetListRow({row, jobId, source, sourceId, thumb, skinTables, selected,
                     onSelect}: {
    row: ReviewedRow;
    jobId: string;
    source?: string | null;
    sourceId?: string | null;
    // The set's thumbnail (A6), when it has one.
    thumb: string | null;
    // Each game's skins read so far (A6), by the game's codename.
    skinTables: Record<string, GameSkins>;
    selected: boolean;
    onSelect: () => void;
}) {
    const [noFrame, setNoFrame] = React.useState(false);
    const [noThumb, setNoThumb] = React.useState(false);
    // A thumbnail drawn again is tried again.
    React.useEffect(() => setNoThumb(false), [thumb]);
    const text = rowText(row, i18n.t("archive_no_match"));
    const score = scoreText(row);
    const shownThumb = thumb !== null && !noThumb ? thumb : null;
    const path = shownThumb ?? (row.thumb && !noFrame
        ? framePath(jobId, row.no) : null);
    const characters = setCharacters(row.set);
    const table = characters ? skinTables[characters.game] ?? null : null;
    return (
        // Enter picks the row (a button); on the selected one it is the
        // page's (confirm), as Space is (play / pause).
        <Box role="button" tabIndex={0} onClick={onSelect}
             onKeyDown={(event) => {
                 if (event.key === "Enter" && !selected) {
                     event.preventDefault();
                     onSelect();
                 }
             }}
             data-testid={`archive-set-${row.no}`}
             data-archive-set={row.no}
             data-confirmed={row.confirmed || undefined}
             aria-current={selected || undefined}
             sx={{display: "flex", gap: 1, p: 1, cursor: "pointer",
                  borderBottom: "1px solid", borderColor: "divider",
                  bgcolor: selected ? tokens.bgTertiary : "transparent",
                  "&:hover": {bgcolor: tokens.bgTertiary}}}>
            {/* The set's thumbnail, else its background frame (--thumbs),
                else a box. */}
            {path !== null ? (
                <Box component="img" alt="" loading="lazy"
                     src={`${BASE_URL}${path}`}
                     data-testid={shownThumb !== null
                         ? `archive-thumb-${row.no}` : `archive-frame-${row.no}`}
                     onError={() => (shownThumb !== null ? setNoThumb(true)
                                     : setNoFrame(true))}
                     sx={{width: 48, height: 27, flexShrink: 0,
                          objectFit: "cover", borderRadius: "2px"}}/>
            ) : (
                <Box data-testid={`archive-frame-none-${row.no}`}
                     sx={{width: 48, height: 27, flexShrink: 0,
                          bgcolor: tokens.bgQuaternary, borderRadius: "2px"}}/>
            )}
            <Box sx={{minWidth: 0, flex: 1}}>
                <Tooltip title={text} enterDelay={600}>
                    <Typography variant="body2"
                                sx={{display: "-webkit-box",
                                     WebkitLineClamp: 3,
                                     WebkitBoxOrient: "vertical",
                                     overflow: "hidden",
                                     wordBreak: "break-all"}}>
                        {text}
                    </Typography>
                </Tooltip>
                {characters !== null ? (
                    <Stack direction="row" spacing={0.5} alignItems="center"
                           data-testid={`archive-set-characters-${row.no}`}>
                        <SideIcons characters={characters} side="c1" size={20}
                                   skins={row.skins} table={table}/>
                        <Typography variant="caption"
                                    sx={{color: tokens.textMuted}}>
                            vs
                        </Typography>
                        <SideIcons characters={characters} side="c2" size={20}
                                   skins={row.skins} table={table}/>
                        {isEstimate(row.set) ? <EstimateBadge/> : null}
                    </Stack>
                ) : null}
                <Typography variant="caption" component="div"
                            sx={{color: tokens.textMuted}}>
                    #{row.no} · <TimeLink source={source} sourceId={sourceId}
                                          seconds={row.start}/>
                    {" · "}{formatDuration(row.end - row.start)}
                    {score ? ` · ${score}` : ""}
                    {row.confirmed ? (
                        <Box component="span"
                             sx={{color: tokens.positive, fontWeight: 700, ml: 1}}>
                            ✓ {i18n.t("archive_confirmed_badge")}
                        </Box>
                    ) : null}
                    {row.needs_review ? (
                        <Tooltip title={row.reason ?? ""}>
                            <Box component="span"
                                 sx={{color: "error.main", fontWeight: 700,
                                      ml: 1}}>
                                {i18n.t("archive_review_badge")}
                            </Box>
                        </Tooltip>
                    ) : null}
                </Typography>
            </Box>
        </Box>
    );
}

// The path of set `no`'s thumbnail when the job has one (A6).
export function thumbOf(jobId: string, thumbs: JobThumbs | null | undefined,
                        no: number): string | null {
    return thumbs?.files?.includes(no)
        ? thumbPath(jobId, no, thumbs.revision) : null;
}

export default function SetList({sets, rows, removed, jobId, source, thumbs, skinTables,
                                 filter, onFilter, selectedNo, onSelect, onRestore}: {
    sets: SetsJson;
    rows: ReviewedRow[];
    // The removed sets (A4), folded at the list's end.
    removed: ReviewedRow[];
    jobId: string;
    source?: string | null;
    thumbs: JobThumbs | null;
    skinTables: Record<string, GameSkins>;
    filter: SetFilter;
    onFilter: (filter: SetFilter) => void;
    selectedNo: number | null;
    onSelect: (no: number) => void;
    // Put a removed set back; absent where the review cannot be edited.
    onRestore?: (no: number) => void;
}) {
    const unused = sets.unused_sets ?? [];
    return (
        <Box sx={{display: "flex", flexDirection: "column", minHeight: 0,
                  minWidth: 0, borderRight: "1px solid",
                  borderColor: "divider"}}>
            <ToggleButtonGroup exclusive size="small" value={filter}
                               onChange={(_e, next) => next && onFilter(next)}
                               sx={{p: 1}}>
                <ToggleButton value="all">
                    {i18n.t("archive_filter_all")}
                </ToggleButton>
                <ToggleButton value="matched">
                    {i18n.t("archive_filter_matched")}
                </ToggleButton>
                <ToggleButton value="review">
                    {i18n.t("archive_filter_review")}
                </ToggleButton>
            </ToggleButtonGroup>
            <Box sx={{flex: 1, minHeight: 0, overflowY: "auto"}}>
                {rows.length === 0 ? (
                    <Typography variant="body2"
                                sx={{p: 2, color: tokens.textMuted}}>
                        {i18n.t("archive_no_sets")}
                    </Typography>
                ) : rows.map((row) => (
                    <SetListRow key={row.no} row={row} jobId={jobId}
                                source={source} sourceId={sets.source_id}
                                thumb={thumbOf(jobId, thumbs, row.no)}
                                skinTables={skinTables}
                                selected={row.no === selectedNo}
                                onSelect={() => onSelect(row.no)}/>
                ))}
                {unused.length > 0 ? (
                    <Box component="details" sx={{p: 1}}>
                        <Box component="summary" sx={{cursor: "pointer"}}>
                            {i18n.t("archive_unused")} ({unused.length})
                        </Box>
                        {unused.map((set, index) => (
                            <Typography key={index} variant="caption"
                                        component="div"
                                        sx={{color: tokens.textMuted}}>
                                {unusedText(set)}
                            </Typography>
                        ))}
                    </Box>
                ) : null}
                {removed.length > 0 ? (
                    <Box component="details" sx={{p: 1}}
                         data-testid="archive-removed">
                        <Box component="summary" sx={{cursor: "pointer"}}>
                            {i18n.t("archive_removed")} ({removed.length})
                        </Box>
                        {removed.map((row) => (
                            <Stack key={row.no} direction="row" spacing={1}
                                   alignItems="center"
                                   data-testid={`archive-removed-${row.no}`}>
                                <Typography variant="caption" component="div"
                                            sx={{color: tokens.textMuted,
                                                 flex: 1, minWidth: 0,
                                                 wordBreak: "break-all"}}>
                                    #{row.no} · <TimeLink source={source}
                                                          sourceId={sets.source_id}
                                                          seconds={row.start}/>
                                    {" · "}{rowText(row, i18n.t("archive_no_match"))}
                                </Typography>
                                {onRestore ? (
                                    <Button size="small"
                                            data-testid={`archive-restore-${row.no}`}
                                            onClick={() => onRestore(row.no)}>
                                        {i18n.t("archive_removed_restore")}
                                    </Button>
                                ) : null}
                            </Stack>
                        ))}
                    </Box>
                ) : null}
            </Box>
        </Box>
    );
}
