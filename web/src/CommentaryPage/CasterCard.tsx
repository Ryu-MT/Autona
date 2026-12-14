import React from "react";
import {
    Autocomplete,
    Box,
    Card,
    Checkbox,
    FormControlLabel,
    ListItemIcon,
    MenuItem,
    Stack,
    TextField,
    Typography,
} from "@mui/material";
import {ContactsOutlined, DragIndicator} from "@mui/icons-material";
import i18n from "../i18n/config";
import {BASE_URL} from "../env";
import {AutonaPlayerDbEntry} from "../backendDataTypes";
import {filterPlayers, playerLabel} from "../playerFilter";
import {useStateField} from "../PanelShell/useStateField";
import {useStateChoice} from "../PanelShell/useStateChoice";
import {usePanelShell} from "../PanelShell/context";
import {matchingProfiles, Profile, profileFields} from "./profiles";

// One caster slot of the Commentary page (ADR-005 S4b): the Qt panel's
// card (removed in S4c) -- name (roster and player suggestions) |
// team, role (suggestions, free text) | icon, comment | Twitter, and
// "show on stream". The card edits slot `slot`; a drag moves the casters
// between slots, so the card at a position always edits that position.

// commentary.{slot} (core/CommentaryModel.DefaultSlot).
export interface Caster {
    name: string;
    team: string;
    twitter: string;
    role: string;
    icon: string;
    note: string;
    display: number;
}

export const EMPTY_CASTER: Caster = {
    name: "", team: "", twitter: "", role: "", icon: "", note: "", display: 0,
};

// GET /api/v1/commentary/options (core's constants).
export interface CommentaryOptions {
    roles: string[];
    icons: {id: string; label: string}[];
    slots: string[];
    maxDisplay: number;
}

export type CasterFields = Partial<Omit<Caster, "display">> & {display?: boolean};

export interface CardDrag {
    onGripStart: (slot: string, event: React.DragEvent<HTMLElement>) => void;
    onEnd: () => void;
    onOver: (index: number, event: React.DragEvent<HTMLElement>) => void;
    onDrop: (index: number, event: React.DragEvent<HTMLElement>) => void;
}

interface CasterCardProps {
    slot: string;
    index: number;
    caster: Caster;
    options: CommentaryOptions;
    players: AutonaPlayerDbEntry[];
    profiles: Profile[];
    // MAX_DISPLAY casters are shown: an unshown one cannot be.
    displayLocked: boolean;
    sendFields: (slot: string, fields: CasterFields) => Promise<unknown>;
    pickPlayer: (slot: string, player: AutonaPlayerDbEntry) => Promise<unknown>;
    drag: CardDrag;
}

const NARROW = 128;

type InputChange = React.ChangeEvent<HTMLInputElement>;

function useFieldSender(
    slot: string,
    field: keyof Caster,
    sendFields: CasterCardProps["sendFields"],
) {
    return React.useCallback(
        (value: string) => sendFields(slot, {[field]: value}),
        [slot, field, sendFields]);
}

function StateText({label, value, send, width}: {
    label: string;
    value: string;
    send: (value: string) => unknown;
    width?: number;
}) {
    // The controls are for fields with suggestions.
    const {pick, replace, ...field} = useStateField(value, send);
    return (
        <TextField
            size="small"
            label={label}
            {...field}
            sx={width ? {width, flexShrink: 0} : {flex: 1, minWidth: 0}}
        />
    );
}

type Suggestion = Profile | AutonaPlayerDbEntry;

export function ProfileLabel({profile}: {profile: Profile}) {
    const detail = [profile.team, profile.role, profile.twitter && `@${profile.twitter}`]
        .filter(Boolean).join(" · ");
    return (
        <Box sx={{minWidth: 0, overflowWrap: "anywhere"}}>
            <Typography variant="body2" sx={{fontWeight: "medium"}}>
                {profile.name}
            </Typography>
            {detail && <Typography variant="caption" color="text.secondary">
                {detail}
            </Typography>}
        </Box>
    );
}

function NameField({value, send, players, profiles, onPick, onProfile}: {
    value: string;
    send: (value: string) => unknown;
    players: AutonaPlayerDbEntry[];
    profiles: Profile[];
    onPick: (player: AutonaPlayerDbEntry) => Promise<unknown>;
    onProfile: (profile: Profile) => Promise<unknown>;
}) {
    const {pick, replace, ...field} = useStateField(value, send);
    const [open, setOpen] = React.useState(false);
    // Avoid copying the whole player database for all twelve cards.
    const suggestions = React.useMemo<Suggestion[]>(() => {
        if (!open) {
            return [];
        }
        const matches = matchingProfiles(profiles, field.value).slice(0, 50);
        const filtered = filterPlayers(players, {
            inputValue: field.value, getOptionLabel: playerLabel,
        });
        return [...matches, ...filtered];
    }, [open, field.value, profiles, players]);
    // How the candidate Enter would take got highlighted. Only one the
    // keyboard moved to is taken: the mouse highlights whatever it passes
    // over on its way, and Enter then filled the whole caster (team,
    // Twitter, comment) with a player nobody chose. A click still picks.
    const highlightedBy = React.useRef<string | null>(null);
    return (
        <Autocomplete<Suggestion, false, true, true>
            freeSolo
            disableClearable
            // The app's text box rule (src/ui_layout.py
            // attach_popup_on_focus): the candidates show on focus.
            openOnFocus
            open={open}
            onOpen={() => setOpen(true)}
            onClose={() => setOpen(false)}
            size="small"
            sx={{flex: 1, minWidth: 0}}
            options={suggestions}
            filterOptions={(rows) => rows}
            getOptionLabel={(row) => typeof row === "string" ? row
                : "gamerTag" in row ? playerLabel(row) : row.name}
            getOptionKey={(row) => typeof row === "string" ? row
                : "gamerTag" in row ? "player-" + playerLabel(row) : "caster-" + row.id}
            slotProps={{popper: {placement: "bottom-start",
                sx: {minWidth: "min(280px, calc(100vw - 24px))"}}}}
            renderOption={({key, ...props}, row) => (
                <li key={key} {...props}>
                    {"gamerTag" in row ? playerLabel(row) : (
                        <Stack direction="row" spacing={1} alignItems="center">
                            <ContactsOutlined fontSize="small" color="primary"
                                              titleAccess={i18n.t("commentary_roster")}/>
                            <ProfileLabel profile={row}/>
                        </Stack>
                    )}
                </li>
            )}
            // Nothing stays selected: the field is text, a pick fills it.
            value={null as unknown as Suggestion}
            inputValue={field.value}
            onInputChange={(event, _text, reason) => {
                if (reason === "input" && event) {
                    field.onChange(event as InputChange);
                }
            }}
            onHighlightChange={(_event, _player, reason) => {
                highlightedBy.current = reason;
            }}
            onChange={(event, player, reason) => {
                // Only a pick replaces unsent typing. Enter may confirm an IME conversion.
                if (reason !== "selectOption" || !player
                        || typeof player === "string") {
                    return;
                }
                if (event.type === "keydown"
                        && highlightedBy.current !== "keyboard") {
                    return;
                }
                if ("gamerTag" in player) {
                    replace((player.gamerTag ?? "").trim(), onPick(player));
                } else {
                    replace(player.name, onProfile(player));
                }
            }}
            renderInput={(params) => (
                <TextField
                    {...params}
                    label={i18n.t("commentary_name")}
                    onFocus={field.onFocus}
                    onBlur={field.onBlur}
                    onCompositionStart={field.onCompositionStart}
                    onCompositionEnd={field.onCompositionEnd}
                />
            )}
        />
    );
}

function RoleField({value, send, roles}: {
    value: string;
    send: (value: string) => unknown;
    roles: string[];
}) {
    const {pick, replace, ...field} = useStateField(value, send);
    return (
        <Autocomplete<string, false, true, true>
            freeSolo
            disableClearable
            openOnFocus
            size="small"
            sx={{flex: 1, minWidth: 0}}
            options={roles}
            value={null as unknown as string}
            inputValue={field.value}
            onInputChange={(event, _text, reason) => {
                if (reason === "input" && event) {
                    field.onChange(event as InputChange);
                }
            }}
            onChange={(_event, role, reason) => {
                if (reason === "selectOption" && typeof role === "string") {
                    pick(role);
                }
            }}
            renderInput={(params) => (
                <TextField
                    {...params}
                    label={i18n.t("commentary_role")}
                    onFocus={field.onFocus}
                    onBlur={field.onBlur}
                    onCompositionStart={field.onCompositionStart}
                    onCompositionEnd={field.onCompositionEnd}
                />
            )}
        />
    );
}

function iconLabel(icon: {id: string; label: string}): string {
    // Translated by stem, else core's own label (a new icon still shows).
    return i18n.t(`commentary_icon_${icon.id}`, {defaultValue: icon.label});
}

export function IconField({icons, value, choose}: {
    icons: CommentaryOptions["icons"];
    value: string;
    choose: (value: string) => void;
}) {
    return (
        <TextField
            select
            size="small"
            fullWidth
            label={i18n.t("commentary_icon")}
            value={value}
            onChange={(event) => choose(event.target.value)}
            slotProps={{select: {MenuProps: {slotProps: {paper: {sx: {maxHeight: 400}}}}}}}
            sx={{minWidth: 0}}
        >
            <MenuItem value="">{i18n.t("commentary_icon_none")}</MenuItem>
            {icons.map((option) => (
                <MenuItem key={option.id} value={option.id}>
                    <ListItemIcon sx={{minWidth: 24}}>
                        <img
                            src={`${BASE_URL}/assets/icons/commentary/${encodeURIComponent(option.id)}.svg`}
                            alt="" width={16} height={16}
                        />
                    </ListItemIcon>
                    {iconLabel(option)}
                </MenuItem>
            ))}
        </TextField>
    );
}

function CasterCard({
    slot, index, caster, options, players, profiles, displayLocked, sendFields,
    pickPlayer, drag,
}: CasterCardProps) {
    // The shell's language: a memoized card still re-renders its labels
    // when it changes.
    usePanelShell();
    const sendName = useFieldSender(slot, "name", sendFields);
    const sendTeam = useFieldSender(slot, "team", sendFields);
    const sendRole = useFieldSender(slot, "role", sendFields);
    const sendNote = useFieldSender(slot, "note", sendFields);
    const sendTwitter = useFieldSender(slot, "twitter", sendFields);
    const onPick = React.useCallback(
        (player: AutonaPlayerDbEntry) => pickPlayer(slot, player),
        [slot, pickPlayer]);

    const [icon, chooseIcon] = useStateChoice(
        caster.icon || "",
        (next: string) => sendFields(slot, {icon: next}));
    const [shown, chooseShown] = useStateChoice(
        Boolean(caster.display),
        (next: boolean) => sendFields(slot, {display: next}));

    return (
        <Card
            variant="outlined"
            component="section"
            aria-label={i18n.t("commentary_slot", {slot})}
            data-caster-card={slot}
            onDragOver={(event) => drag.onOver(index, event)}
            onDrop={(event) => drag.onDrop(index, event)}
            sx={{
                display: "flex",
                gap: 0.5,
                p: 1,
                pl: 0.5,
                // On air: one step brighter, with a stronger border (the Qt
                // card's `onair` variant).
                bgcolor: shown ? "action.selected" : "background.paper",
                borderColor: shown ? "text.secondary" : "divider",
            }}
        >
            <Box
                component="span"
                draggable
                role="button"
                aria-label={i18n.t("commentary_drag")}
                title={i18n.t("commentary_drag")}
                onDragStart={(event) => drag.onGripStart(slot, event)}
                onDragEnd={drag.onEnd}
                sx={{
                    alignSelf: "center",
                    display: "flex",
                    cursor: "grab",
                    color: "text.secondary",
                }}
            >
                <DragIndicator fontSize="small"/>
            </Box>
            <Stack spacing={1} sx={{flex: 1, minWidth: 0}}>
                <Stack direction="row" alignItems="center" spacing={1}>
                    <Typography variant="body2" color="text.secondary">
                        {slot}
                    </Typography>
                    <Box sx={{flex: 1}}/>
                    <FormControlLabel
                        sx={{mr: 0}}
                        control={
                            <Checkbox
                                size="small"
                                checked={shown}
                                disabled={displayLocked && !shown}
                                onChange={(event) =>
                                    chooseShown(event.target.checked)}
                            />
                        }
                        label={i18n.t("commentary_display")}
                    />
                </Stack>
                <Stack direction="row" spacing={1}>
                    <NameField
                        value={caster.name || ""}
                        send={sendName}
                        players={players}
                        profiles={profiles}
                        onProfile={(profile) => sendFields(slot, profileFields(profile))}
                        onPick={onPick}
                    />
                    <StateText
                        label={i18n.t("commentary_team")}
                        value={caster.team || ""}
                        send={sendTeam}
                        width={NARROW}
                    />
                </Stack>
                <Stack direction="row" spacing={1}>
                    <RoleField
                        value={caster.role || ""}
                        send={sendRole}
                        roles={options.roles}
                    />
                    <Box sx={{width: NARROW, flexShrink: 0}}>
                        <IconField icons={options.icons} value={icon} choose={chooseIcon}/>
                    </Box>
                </Stack>
                <Stack direction="row" spacing={1}>
                    <StateText
                        label={i18n.t("commentary_note")}
                        value={caster.note || ""}
                        send={sendNote}
                    />
                    <StateText
                        label={i18n.t("commentary_twitter")}
                        value={caster.twitter || ""}
                        send={sendTwitter}
                        width={NARROW}
                    />
                </Stack>
            </Stack>
        </Card>
    );
}

export default React.memo(CasterCard);
