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
import {useFreshPlayers} from "../playerDb";
import {filterPlayers, playerLabel} from "../playerFilter";
import {useStateField} from "../PanelShell/useStateField";
import {useStateChoice} from "../PanelShell/useStateChoice";
import {usePanelShell} from "../PanelShell/context";
import {FIELDS, MutedFields} from "./displayFields";
import {matchingProfiles, Profile, profileFields, profileName} from "./profiles";

// One caster slot of the Commentary page (ADR-005 S4b): the Qt panel's
// card (removed in S4c) -- name (caster roster and player DB suggestions) |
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

// What the name fields suggest. A context, not a prop of the cards: it comes
// in after the page is shown (the roster, then the player database), and only
// a name field whose list is open reads it, so no card renders again.
export interface NameSuggestionLists {
    players: AutonaPlayerDbEntry[];
    profiles: Profile[];
}

const NO_SUGGESTIONS: NameSuggestionLists = {players: [], profiles: []};

export const NameSuggestions =
    React.createContext<NameSuggestionLists>(NO_SUGGESTIONS);

interface CasterCardProps {
    slot: string;
    index: number;
    caster: Caster;
    muted?: MutedFields;
    options: CommentaryOptions;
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

function StateText({label, value, send}: {
    label: string;
    value: string;
    send: (value: string) => unknown;
}) {
    // The controls are for fields with suggestions.
    const {pick, replace, ...field} = useStateField(value, send);
    return (
        <TextField
            size="small"
            label={label}
            {...field}
            sx={{minWidth: 0}}
        />
    );
}

type Suggestion = Profile | AutonaPlayerDbEntry;

export function ProfileLabel({profile}: {profile: Profile}) {
    const other = profile.preferred === "ja" ? profile.nameEn : profile.nameJa;
    const detail = [profile.team, profile.role, profile.twitter && `@${profile.twitter}`]
        .filter(Boolean).join(" · ");
    return (
        <Box sx={{minWidth: 0, overflowWrap: "anywhere"}}>
            <Typography variant="body2" sx={{fontWeight: "medium"}}>
                {profileName(profile)}{other && ` / ${other}`}
            </Typography>
            {detail && <Typography variant="caption" color="text.secondary">
                {detail}
            </Typography>}
        </Box>
    );
}

function NameField({value, send, onPick, onProfile}: {
    value: string;
    send: (value: string) => unknown;
    onPick: (player: AutonaPlayerDbEntry) => Promise<unknown>;
    onProfile: (profile: Profile) => Promise<unknown>;
}) {
    const {pick, replace, ...field} = useStateField(value, send);
    const [focused, setFocused] = React.useState(false);
    useFreshPlayers(focused);
    const [open, setOpen] = React.useState(false);
    const {players, profiles} = open
        ? React.use(NameSuggestions) : NO_SUGGESTIONS;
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
                : "nameJa" in row ? profileName(row) : playerLabel(row)}
            getOptionKey={(row) => typeof row === "string" ? row
                : "nameJa" in row ? `caster-${row.id}` : `player-${playerLabel(row)}`}
            slotProps={{popper: {placement: "bottom-start",
                sx: {minWidth: "min(280px, calc(100vw - 24px))"}}}}
            renderOption={({key, ...props}, row) => (
                <li key={key} {...props}>
                    {"nameJa" in row ? (
                        <Stack direction="row" spacing={1} alignItems="center">
                            <ContactsOutlined fontSize="small" color="primary"
                                              titleAccess={i18n.t("commentary_roster")}/>
                            <ProfileLabel profile={row}/>
                        </Stack>
                    ) : playerLabel(row)}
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
                // A player from the DB fills the whole caster (core's
                // ApplyPlayerData): the name shows the tag at once. Enter on
                // typed text ("createOption") is the IME's, not a send.
                if (reason !== "selectOption" || !player
                        || typeof player === "string") {
                    return;
                }
                if (event.type === "keydown"
                        && highlightedBy.current !== "keyboard") {
                    return;
                }
                if ("nameJa" in player) {
                    replace(profileName(player), onProfile(player));
                } else {
                    replace((player.gamerTag ?? "").trim(), onPick(player));
                }
            }}
            renderInput={(params) => (
                <TextField
                    {...params}
                    label={i18n.t("commentary_name")}
                    onFocus={() => {
                        setFocused(true);
                        field.onFocus();
                    }}
                    onBlur={() => {
                        setFocused(false);
                        field.onBlur();
                    }}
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
    // Until it is first opened the select has the chosen icon's row alone
    // (what it shows closed): the forty or so of each of twelve cards were
    // made at every render of the page and never drawn.
    const [listed, setListed] = React.useState(false);
    const rows = listed ? icons : icons.filter(({id}) => id === value);
    return (
        <TextField
            select
            size="small"
            label={i18n.t("commentary_icon")}
            value={value}
            onChange={(event) => choose(event.target.value)}
            slotProps={{select: {
                onOpen: () => setListed(true),
                MenuProps: {slotProps: {paper: {sx: {maxHeight: 400}}}},
            }}}
            sx={{minWidth: 0}}
        >
            <MenuItem value="">{i18n.t("commentary_icon_none")}</MenuItem>
            {rows.map((option) => (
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
    slot, index, caster, options, displayLocked, sendFields, pickPlayer, drag,
    muted = {},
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
    // A spare cell on the last row takes the stream control. Even hiding
    // one field then saves a row, without shrinking the input targets.
    const visible = FIELDS.filter((field) => !muted[field]).length;
    const inline = visible % 2 === 1;
    const display = (
        <FormControlLabel
            sx={{m: 0, justifySelf: "end"}}
            control={
                <Checkbox
                    size="small"
                    checked={shown}
                    disabled={displayLocked && !shown}
                    onChange={(event) => chooseShown(event.target.checked)}
                />
            }
            label={i18n.t("commentary_display")}
        />
    );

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
                    flexDirection: "column",
                    alignItems: "center",
                    cursor: "grab",
                    color: "text.secondary",
                }}
            >
                {inline && <Typography variant="caption">{slot}</Typography>}
                <DragIndicator fontSize="small"/>
            </Box>
            <Box sx={{flex: 1, minWidth: 0, display: "grid", gap: 1,
                      alignItems: "center", gridTemplateColumns: visible === FIELDS.length
                          ? `minmax(0, 1fr) ${NARROW}px` : "repeat(2, minmax(0, 1fr))"}}>
                {!inline && (
                    <Stack direction="row" alignItems="center" justifyContent="space-between"
                           sx={{gridColumn: "1 / -1"}}>
                        <Typography variant="body2" color="text.secondary">
                            {slot}
                        </Typography>
                        {display}
                    </Stack>
                )}
                {!muted.name && (
                    <NameField
                        value={caster.name || ""}
                        send={sendName}
                        onPick={onPick}
                        onProfile={(profile) => sendFields(slot, profileFields(profile))}
                    />
                )}
                {!muted.team && (
                    <StateText
                        label={i18n.t("commentary_team")}
                        value={caster.team || ""}
                        send={sendTeam}
                    />
                )}
                {!muted.role && (
                    <RoleField
                        value={caster.role || ""}
                        send={sendRole}
                        roles={options.roles}
                    />
                )}
                {!muted.icon && <IconField icons={options.icons} value={icon} choose={chooseIcon}/>}
                {!muted.note && (
                    <StateText
                        label={i18n.t("commentary_note")}
                        value={caster.note || ""}
                        send={sendNote}
                    />
                )}
                {!muted.twitter && (
                    <StateText
                        label={i18n.t("commentary_twitter")}
                        value={caster.twitter || ""}
                        send={sendTwitter}
                    />
                )}
                {inline && display}
            </Box>
        </Card>
    );
}

export default React.memo(CasterCard);
