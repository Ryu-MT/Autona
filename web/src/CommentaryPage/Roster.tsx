import React from "react";
import {
    Alert, Autocomplete, Box, Button, Dialog, DialogActions, DialogContent,
    DialogTitle, FormControlLabel, FormLabel, List, ListItemButton, MenuItem,
    Radio, RadioGroup, Stack, TextField, Typography,
} from "@mui/material";
import {Add, ContactsOutlined, EditOutlined} from "@mui/icons-material";
import {apiErrorStatus, apiPost, apiPut} from "../api";
import i18n from "../i18n/config";
import {getWithRetry, WRITE_OPTIONS} from "../PanelShell/requests";
import {showSnackbar} from "../ScoreboardPage/Feedback";
import {
    Caster, CommentaryOptions, EMPTY_CASTER, IconField, ProfileLabel,
} from "./CasterCard";
import {
    fromCaster, matchingProfiles, Profile, ProfileDraft, profileFields, profileName, readProfile, RosterRow,
} from "./profiles";

const URL = "/api/v1/commentary/roster";

interface Props {
    options: CommentaryOptions;
    casters?: Record<string, Caster>;
    profiles: Profile[];
    singleName: boolean;
    onChange: (profiles: Profile[]) => void;
}

function Editor({draft, change, options, casters, singleName}: Pick<Props, "options" | "casters" | "singleName"> & {
    draft: ProfileDraft;
    change: (next: ProfileDraft) => void;
}) {
    const sources = options.slots.filter((slot) => casters?.[slot]?.name);
    const text = (key: "nameJa" | "nameEn" | "team" | "twitter" | "note", label?: string) => (
        <TextField
            size="small" fullWidth value={draft[key]}
            label={i18n.t(label || `commentary_${key}`)}
            slotProps={{htmlInput: {maxLength: key === "note" ? 4096 : 256}}}
            onChange={(event) => change({...draft, [key]: event.target.value})}
        />
    );
    const columns = {display: "grid", gap: 2,
        gridTemplateColumns: {xs: "1fr", sm: "repeat(2, minmax(0, 1fr))"}};
    return (
        <Stack spacing={2}>
            {!draft.id && casters && sources.length > 0 && (
                <TextField
                    size="small" select value="" label={i18n.t("commentary_roster_copy")}
                    onChange={(event) => change(fromCaster(casters[event.target.value]))}
                >
                    {sources.map((slot) => (
                        <MenuItem key={slot} value={slot}>
                            {slot} · {casters[slot].name}
                        </MenuItem>
                    ))}
                </TextField>
            )}
            {singleName ? text(draft.preferred === "ja" ? "nameJa" : "nameEn", "commentary_name") : (
                <>
                    <Typography variant="body2" color="text.secondary">
                        {i18n.t("commentary_roster_names")}
                    </Typography>
                    <Box sx={columns}>
                        {text("nameJa", "commentary_name_ja")}
                        {text("nameEn", "commentary_name_en")}
                    </Box>
                </>
            )}
            {!singleName && draft.nameJa.trim() && draft.nameEn.trim() && (
                <Stack direction="row" alignItems="center" flexWrap="wrap" columnGap={2}>
                    <FormLabel id="caster-preferred">{i18n.t("commentary_preferred")}</FormLabel>
                    <RadioGroup row aria-labelledby="caster-preferred" value={draft.preferred}
                                onChange={(_, lang) => change({...draft,
                                    preferred: lang === "ja" ? "ja" : "en"})}>
                        <FormControlLabel value="ja" control={<Radio size="small"/>}
                                          label={i18n.t("commentary_name_ja")}/>
                        <FormControlLabel value="en" control={<Radio size="small"/>}
                                          label={i18n.t("commentary_name_en")}/>
                    </RadioGroup>
                </Stack>
            )}
            <Box sx={columns}>
                {text("team")}
                {text("twitter")}
                <Autocomplete freeSolo openOnFocus size="small" options={options.roles}
                              inputValue={draft.role} value={null}
                              onInputChange={(_, role, reason) => {
                                  if (reason !== "reset") change({...draft, role});
                              }}
                              renderInput={(params) => (
                                  <TextField {...params} label={i18n.t("commentary_role")}/>
                              )}/>
                <IconField icons={options.icons} value={draft.icon}
                           choose={(icon) => change({...draft, icon})}/>
            </Box>
            {text("note")}
        </Stack>
    );
}

// This is a separate draft: edits and deletion here never touch the live cards.
export default function Roster({profiles, onChange, options, casters, singleName}: Props) {
    const [open, setOpen] = React.useState(false);
    const [query, setQuery] = React.useState("");
    const [draft, setDraft] = React.useState<ProfileDraft | null>(null);
    const [deleting, setDeleting] = React.useState<Profile | null>(null);
    const [busy, setBusy] = React.useState(false);
    const [error, setError] = React.useState("");
    const [load, setLoad] = React.useState(0);
    const [status, setStatus] = React.useState("loading");

    // Unlike the public slot options, the roster needs a token over LAN.
    // A failed read must leave manual entry and player suggestions usable.
    React.useEffect(() => {
        let live = true;
        setStatus("loading");
        getWithRetry<{data: RosterRow[]}>(URL, () => live).then(({data}) => {
            if (live) {
                onChange(data.map(readProfile));
                setStatus("ready");
            }
        }, (reason) => {
            if (live) {
                const code = apiErrorStatus(reason);
                setStatus(code === 401 || code === 403
                    ? "commentary_token_required" : "commentary_roster_unavailable");
            }
        });
        return () => { live = false; };
    }, [load, onChange]);

    const back = () => {
        setError("");
        if (deleting) {
            setDeleting(null);
        } else if (draft) {
            setDraft(null);
        } else {
            setQuery("");
            setOpen(false);
        }
    };
    const save = async () => {
        if (!draft || busy) {
            return;
        }
        const preferred = !draft.nameJa.trim() ? "en" :
            !draft.nameEn.trim() ? "ja" : draft.preferred;
        setBusy(true);
        setError("");
        try {
            const body = deleting
                ? await apiPost(URL + ":delete", {id: deleting.id, confirm: true}, WRITE_OPTIONS)
                : await apiPut(URL, singleName ? {id: draft.id, ...profileFields(draft)}
                                              : {...draft, preferred}, WRITE_OPTIONS);
            onChange(JSON.parse(body).data.map(readProfile));
            showSnackbar(i18n.t(deleting ? "commentary_roster_deleted" :
                "commentary_roster_saved"), "success");
            setDraft(null);
            setDeleting(null);
            setQuery("");
        } catch (reason) {
            const code = apiErrorStatus(reason);
            setError(code === 401 || code === 403 ? "commentary_token_required"
                : code === 404 ? "commentary_roster_gone" : "commentary_roster_failed");
        } finally {
            setBusy(false);
        }
    };
    const rows = open && !draft ? matchingProfiles(profiles, query) : [];
    return (
        <>
            <Button size="small" startIcon={<ContactsOutlined/>}
                    onClick={() => setOpen(true)} sx={{flexShrink: 0}}>
                {i18n.t("commentary_roster")}
            </Button>
            <Dialog fullWidth maxWidth="sm" open={open} onClose={busy ? undefined : back}>
                <DialogTitle>
                    {i18n.t(deleting ? "commentary_roster_delete" : draft?.id
                        ? "commentary_roster_edit" : draft
                            ? "commentary_roster_add" : "commentary_roster_title")}
                </DialogTitle>
                <DialogContent dividers inert={busy}>
                    {error && <Alert severity="error" sx={{mb: 2}}>{i18n.t(error)}</Alert>}
                    {draft && deleting ? (
                        <Typography sx={{overflowWrap: "anywhere"}}>
                            {i18n.t("commentary_roster_confirm", {name: profileName(deleting)})}
                        </Typography>
                    ) : draft ? (
                        <Editor draft={draft} change={setDraft} options={options} casters={casters}
                                singleName={singleName}/>
                    ) : status === "loading" ? (
                        <Typography>{i18n.t("commentary_loading")}</Typography>
                    ) : status !== "ready" ? (
                        <Alert severity="warning" action={
                            <Button color="inherit" onClick={() => setLoad(load + 1)}>
                                {i18n.t("commentary_reload")}
                            </Button>
                        }>{i18n.t(status)}</Alert>
                    ) : (
                        <Stack spacing={2}>
                            <Typography variant="body2" color="text.secondary">
                                {i18n.t("commentary_roster_hint")}
                            </Typography>
                            <Stack direction={{xs: "column", sm: "row"}} spacing={1}>
                                <TextField fullWidth size="small" value={query}
                                           label={i18n.t(singleName ? "commentary_single_search" :
                                               "commentary_roster_search")}
                                           onChange={(event) => setQuery(event.target.value)}/>
                                <Button variant="contained" startIcon={<Add/>}
                                        sx={{flexShrink: 0}}
                                        onClick={() => setDraft(fromCaster(EMPTY_CASTER))}>
                                    {i18n.t("commentary_roster_add")}
                                </Button>
                            </Stack>
                            {rows.length ? (
                                <List disablePadding component="div">
                                    {rows.map((profile) => (
                                        <ListItemButton key={profile.id} divider
                                                        sx={{justifyContent: "space-between", gap: 1,
                                                             minHeight: 44}}
                                                        onClick={() => setDraft(profile)}>
                                            <ProfileLabel profile={profile}/>
                                            <EditOutlined fontSize="small" color="action"
                                                          titleAccess={i18n.t("commentary_roster_edit")}/>
                                        </ListItemButton>
                                    ))}
                                </List>
                            ) : (
                                <Typography variant="body2" color="text.secondary">
                                    {i18n.t(profiles.length ? "commentary_roster_no_match"
                                        : "commentary_roster_empty")}
                                </Typography>
                            )}
                        </Stack>
                    )}
                </DialogContent>
                <DialogActions sx={{flexWrap: "wrap"}}>
                    {draft?.id && !deleting && (
                        <Button color="error" sx={{mr: "auto"}} disabled={busy}
                                onClick={() => {
                                    setError("");
                                    setDeleting(profiles.find((row) => row.id === draft.id) ?? null);
                                }}>
                            {i18n.t("commentary_roster_delete")}
                        </Button>
                    )}
                    <Button onClick={back} disabled={busy}>
                        {i18n.t(draft ? "commentary_roster_cancel" : "close")}
                    </Button>
                    {draft && (
                        <Button variant="contained" color={deleting ? "error" : "primary"}
                                loading={busy}
                                disabled={!deleting && !draft.nameJa.trim() && !draft.nameEn.trim()}
                                onClick={save}>
                            {i18n.t(deleting ? "commentary_roster_delete" : "commentary_roster_save")}
                        </Button>
                    )}
                </DialogActions>
            </Dialog>
        </>
    );
}
