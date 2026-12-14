import React from "react";
import {Box, Button, Checkbox, FormControlLabel, MenuItem, Stack, TextField, Typography} from "@mui/material";
import {ExpandLess, ExpandMore, Tune} from "@mui/icons-material";
import i18n from "../i18n/config";
import {useShellAccess} from "../PanelShell/useShellAccess";
import {useStateChoice} from "../PanelShell/useStateChoice";
import {fromCaster, Profile, profileFields} from "./profiles";

export const FIELDS = ["name", "team", "role", "icon", "note", "twitter"] as const;
type Field = typeof FIELDS[number];
export type MutedFields = Partial<Record<Field, boolean>>;
type NameStyle = "profile" | "single" | Profile["preferred"];
export interface CommentaryDisplay {
    muted: MutedFields;
    nameStyle: NameStyle;
    cardCount: number;
}
export type DisplayChanges = MutedFields & {name_style?: NameStyle; card_count?: string};
type Save = (changes: DisplayChanges) => Promise<unknown>;

// A suggestion's first name and what the pick writes must agree. Override
// only the suggestion, never the saved profile or Autona's UI language.
export function forSuggestions(profiles: Profile[], style: NameStyle = "profile"): Profile[] {
    if (style === "profile") return profiles;
    if (style === "single") {
        return profiles.map(p => ({id: p.id, ...fromCaster(profileFields(p))}));
    }
    return profiles.map(profile => {
        const alias = style === "en" ? profile.nameEn : profile.nameJa;
        return alias.trim() ? {...profile, preferred: style} : profile;
    });
}

function MuteOption({field, muted, save, disabled}: {
    field: Field;
    muted: boolean;
    save: Save;
    disabled: boolean;
}) {
    const [checked, choose] = useStateChoice(muted,
        (next: boolean) => save({[field]: next}));
    return (
        <FormControlLabel
            sx={{m: 0, minWidth: 0}}
            disabled={disabled}
            control={<Checkbox size="small" sx={{p: 0.75}} checked={checked}
                               onChange={(event) => choose(event.target.checked)}/>}
            label={<Typography variant="body2">
                {i18n.t(field === "note" ? "commentary_mute_note" : `commentary_${field}`)}
            </Typography>}
        />
    );
}

// All panels follow the published switches. Only the desktop can write
// plugin settings, just as on the Plugins page.
export default function DisplaySettings({settings, save, max}: {
    settings: CommentaryDisplay;
    save: Save;
    max: number;
}) {
    const {access} = useShellAccess({withToken: false});
    const {muted, nameStyle = "profile", cardCount = max} = settings;
    const [style, chooseStyle] = useStateChoice(nameStyle,
        (next: NameStyle) => save({name_style: next}));
    const [cards, chooseCards] = useStateChoice(String(cardCount),
        (next: string) => save({card_count: next}));
    const [open, setOpen] = React.useState(false);
    const count = FIELDS.filter((field) => muted[field]).length;
    const editable = access === "shell";
    if (!editable && !count && cardCount === max && nameStyle === "profile") {
        return null;
    }
    return (
        <Box>
            <Stack direction="row" alignItems="center" justifyContent="space-between">
                <Button size="small" aria-expanded={open}
                        color="inherit"
                        startIcon={<Tune/>}
                        endIcon={open ? <ExpandLess/> : <ExpandMore/>}
                        onClick={() => setOpen(!open)}>
                    {i18n.t("commentary_settings")}
                </Button>
                <Typography variant="caption" color="text.secondary">
                    {[nameStyle !== "profile" && i18n.t(`commentary_style_${nameStyle}`),
                      count > 0 && i18n.t("commentary_muted_count", {count})]
                        .filter(Boolean).join(" · ")}
                </Typography>
            </Stack>
            {open && (
                <Box sx={{pt: 1.25, pb: 1}}>
                    <Stack direction="row" spacing={1} sx={{mb: 1}}>
                        <TextField select size="small" disabled={!editable}
                                   sx={{flex: 1, minWidth: 0}}
                                   label={i18n.t("commentary_card_count")} value={cards}
                                   onChange={(event) => chooseCards(event.target.value)}>
                            {Array.from({length: max - 3}, (_, i) => i + 4).map((n) => (
                                <MenuItem key={n} value={String(n)}>{n}</MenuItem>
                            ))}
                        </TextField>
                        <TextField select size="small" disabled={!editable}
                                   sx={{flex: 1.4, minWidth: 0}}
                                   label={i18n.t("commentary_name_style")} value={style}
                                   onChange={(event) => chooseStyle(event.target.value as NameStyle)}>
                            {["profile", "en", "ja", "single"].map((value) => (
                                <MenuItem key={value} value={value}>
                                    {i18n.t(`commentary_style_${value}`)}
                                </MenuItem>
                            ))}
                        </TextField>
                    </Stack>
                    <Stack direction="row" alignItems="center" justifyContent="space-between"
                           sx={{minHeight: 32}}>
                        <Typography variant="subtitle2">{i18n.t("commentary_mute")}</Typography>
                        {editable && count > 0 && (
                            <Button size="small" onClick={() => {
                                const reset = Object.fromEntries(FIELDS.map((key) => [key, false]));
                                save(reset).catch(() => undefined);
                            }}>
                                {i18n.t("commentary_unmute_all")}
                            </Button>
                        )}
                    </Stack>
                    <Typography variant="body2" color="text.secondary">
                        {i18n.t(editable ? "commentary_mute_hint" : "commentary_mute_desktop")}
                    </Typography>
                    <Box sx={{display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))"}}>
                        {FIELDS.map((field) => (
                            <MuteOption key={field} field={field} muted={Boolean(muted[field])}
                                        disabled={!editable} save={save}/>
                        ))}
                    </Box>
                </Box>
            )}
        </Box>
    );
}
