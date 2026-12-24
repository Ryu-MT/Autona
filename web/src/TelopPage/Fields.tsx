import React from "react";
import {Stack, TextField} from "@mui/material";
import i18n from "../i18n/config";
import {SECONDS_MAX, TEXT_MAX} from "./types";

// The inputs of a telop, shared by the one typed on the spot and the list's
// dialog. The drafts are the caller's own: a state update never touches them.

export interface Draft {
    text: string;
    subText: string;
    // As typed: empty counts as 0.
    seconds: string;
}

export const EMPTY_DRAFT: Draft = {text: "", subText: "", seconds: "0"};

export function validSeconds(seconds: string): boolean {
    const value = Number(seconds);
    return Number.isInteger(value) && value >= 0 && value <= SECONDS_MAX;
}

export function validDraft(draft: Draft): boolean {
    return Boolean(draft.text.trim()) && validSeconds(draft.seconds);
}

export function draftBody(draft: Draft) {
    return {text: draft.text, subText: draft.subText, seconds: Number(draft.seconds)};
}

export default function Fields({draft, change}: {
    draft: Draft;
    change: (next: Draft) => void;
}) {
    return (
        <Stack spacing={2}>
            <TextField
                size="small" fullWidth value={draft.text}
                label={i18n.t("telop_text")}
                slotProps={{htmlInput: {maxLength: TEXT_MAX}}}
                onChange={(event) => change({...draft, text: event.target.value})}
            />
            <TextField
                size="small" fullWidth value={draft.subText}
                label={i18n.t("telop_sub_text")}
                slotProps={{htmlInput: {maxLength: TEXT_MAX}}}
                onChange={(event) => change({...draft, subText: event.target.value})}
            />
            <TextField
                size="small" type="number" value={draft.seconds}
                label={i18n.t("telop_seconds")}
                error={!validSeconds(draft.seconds)}
                helperText={i18n.t("telop_seconds_hint", {max: SECONDS_MAX})}
                slotProps={{htmlInput: {min: 0, max: SECONDS_MAX, step: 1}}}
                onChange={(event) => change({...draft, seconds: event.target.value})}
            />
        </Stack>
    );
}
