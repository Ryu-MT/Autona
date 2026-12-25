import React from "react";
import {Box, Button, Link, Tooltip} from "@mui/material";
import i18n from "../i18n/config";
import {BASE_URL} from "../env";
import {DARK_TOKENS as tokens} from "../themes";
import {ConfirmDialog} from "../StreamPage/Dialogs";
import {
    GameSkins,
    SetCharacters,
    formatClock,
    youtubeLink,
    characterIcon,
    skinIcon,
} from "./archiveSets";
import {SetSkins, Side} from "./archiveReview";

// What more than one of the archive page's parts shows.

export function TimeLink({source, sourceId, seconds}: {source?: string | null;
                                                       sourceId?: string | null;
                                                       seconds: number}) {
    const text = formatClock(seconds);
    const href = youtubeLink(source, sourceId, seconds);
    return href === null ? <span>{text}</span> : (
        <Link href={href} target="_blank" rel="noreferrer" underline="hover">
            {text}
        </Link>
    );
}

// A character's icon (ADR-006 A5): its file in the game's folder, as the
// prepared results name it (or its colour's, A6); hidden when there is none
// or it does not load.
function CharacterIcon({game, codename, file, size}: {
    game: string;
    codename: string;
    file?: string;
    size: number;
}) {
    const [gone, setGone] = React.useState(false);
    const path = characterIcon(game, file);
    // Another colour's file is tried again.
    React.useEffect(() => setGone(false), [path]);
    return path === null || gone ? null : (
        <Box component="img" alt="" loading="lazy" src={`${BASE_URL}${path}`}
             data-testid={`archive-character-${codename}`}
             onError={() => setGone(true)}
             sx={{width: size, height: size, flexShrink: 0,
                  objectFit: "contain"}}/>
    );
}

// A side's characters, each in the colour the set's review chose (`skins`,
// its file in the game's `table`), else as the prepared results name it.
export function SideIcons({characters, side, size, skins, table}: {
    characters: SetCharacters | null;
    side: Side;
    size: number;
    skins?: SetSkins;
    table?: GameSkins | null;
}) {
    return characters === null ? null : (
        <>
            {characters[side].map((codename) => (
                <CharacterIcon key={codename} game={characters.game}
                               codename={codename}
                               file={skinIcon(characters, codename,
                                              skins?.[side]?.[codename], table)}
                               size={size}/>
            ))}
        </>
    );
}

// 推定: the characters are (partly) a player's main, not a record of the set.
export function EstimateBadge() {
    return (
        <Tooltip title={i18n.t("archive_results_estimate_note")}>
            <Box component="span" data-testid="archive-estimate"
                 sx={{color: tokens.gold, fontSize: "0.7rem", fontWeight: 700,
                      border: "1px solid", borderRadius: "2px", px: 0.5,
                      lineHeight: 1.4, flexShrink: 0}}>
                {i18n.t("archive_char_estimate")}
            </Box>
        </Tooltip>
    );
}

// Unlike re-splitting with replacement results, this runs detection and
// OCR again. Only explicit confirmation may discard the analysis cache.
export function RedetectButton({disabled, onRun}: {disabled: boolean; onRun: () => void}) {
    const [open, setOpen] = React.useState(false);
    return (
        <>
            <Button size="small" variant="outlined" disabled={disabled}
                    onClick={() => setOpen(true)}>
                {i18n.t("archive_redetect")}
            </Button>
            <ConfirmDialog open={open && !disabled}
                           title={i18n.t("archive_redetect_title")}
                           message={[i18n.t("archive_redetect_body"),
                                     i18n.t("archive_reanalyze_lost"),
                                     i18n.t("archive_reanalyze_interrupted")].join(" ")}
                           confirm={i18n.t("archive_redetect_run")}
                           onClose={() => setOpen(false)}
                           onConfirm={() => {
                               setOpen(false);
                               if (!disabled) {
                                   onRun();
                               }
                           }}/>
        </>
    );
}
