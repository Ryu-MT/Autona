import React from "react";
import {
    Alert, Box, Button, Card, CardContent, Chip, Dialog, DialogActions,
    DialogContent, DialogTitle, IconButton, Stack, Typography,
} from "@mui/material";
import {
    Add, ArrowDownward, ArrowUpward, DeleteOutline, EditOutlined,
} from "@mui/icons-material";
import i18n from "../i18n/config";
import Fields, {Draft, draftBody, EMPTY_DRAFT, validDraft} from "./Fields";
import {errorKey, TelopItem} from "./types";

// The registered telops: show in one click, add / edit in a dialog, move,
// delete after a confirmation. Editing here never changes what is on air.

type Editing = {id?: string; draft: Draft};

interface Props {
    items: TelopItem[];
    // The id of the telop on air ("" for none, or for one typed on the spot).
    onAirId: string;
    status: "loading" | "ready" | string;
    reload: () => void;
    show: (id: string) => void;
    // These reject when the write failed.
    save: (body: {id?: string; text: string; subText: string; seconds: number}) => Promise<void>;
    remove: (id: string) => Promise<void>;
    reorder: (order: string[]) => Promise<void>;
}

export default function ItemList(
    {items, onAirId, status, reload, show, save, remove, reorder}: Props) {
    const [editing, setEditing] = React.useState<Editing | null>(null);
    const [deleting, setDeleting] = React.useState<TelopItem | null>(null);
    const [busy, setBusy] = React.useState(false);
    const [moving, setMoving] = React.useState(false);
    const [error, setError] = React.useState("");

    const open = (next: Editing | null, target: TelopItem | null = null) => {
        setError("");
        setEditing(next);
        setDeleting(target);
    };
    const submit = async () => {
        if (busy) {
            return;
        }
        setBusy(true);
        setError("");
        try {
            if (deleting) {
                await remove(deleting.id);
            } else if (editing) {
                await save({...(editing.id ? {id: editing.id} : {}),
                            ...draftBody(editing.draft)});
            }
            setEditing(null);
            setDeleting(null);
        } catch (reason) {
            setError(errorKey(reason, "telop_save_failed"));
        } finally {
            setBusy(false);
        }
    };
    const move = async (index: number, by: number) => {
        const order = items.map((item) => item.id);
        [order[index], order[index + by]] = [order[index + by], order[index]];
        // One move at a time: the next is made from the list it left.
        setMoving(true);
        try {
            await reorder(order);
        } catch {
            // Told by the page's snackbar.
        } finally {
            setMoving(false);
        }
    };
    const title = i18n.t("telop_list_title");

    return (
        <Card variant="outlined" component="section" aria-label={title}>
            <CardContent>
                <Stack spacing={1}>
                    <Stack direction="row" alignItems="center" justifyContent="space-between">
                        <Typography variant="subtitle1" component="h2">
                            {title}
                        </Typography>
                        <Button size="small" startIcon={<Add/>}
                                disabled={status !== "ready"}
                                onClick={() => open({draft: EMPTY_DRAFT})}>
                            {i18n.t("telop_add")}
                        </Button>
                    </Stack>
                    {status === "loading" ? (
                        <Typography>{i18n.t("commentary_loading")}</Typography>
                    ) : status !== "ready" ? (
                        <Alert severity="warning" action={
                            <Button color="inherit" onClick={reload}>
                                {i18n.t("commentary_reload")}
                            </Button>
                        }>{i18n.t(status)}</Alert>
                    ) : items.length === 0 ? (
                        <Typography variant="body2" color="text.secondary">
                            {i18n.t("telop_list_empty")}
                        </Typography>
                    ) : (
                        <Box component="ul" sx={{listStyle: "none", m: 0, p: 0}}>
                            {items.map((item, index) => {
                                const live = item.id === onAirId;
                                const named = (key: string) => `${i18n.t(key)}: ${item.text}`;
                                return (
                                    <Stack key={item.id} component="li" direction="row"
                                           alignItems="center" flexWrap="wrap"
                                           aria-current={live || undefined}
                                           sx={{p: 1, gap: 1, borderBottom: 1, borderColor: "divider",
                                                bgcolor: live ? "action.selected" : undefined}}>
                                        <Button variant="contained" size="small"
                                                sx={{flexShrink: 0}}
                                                aria-label={named("telop_show")}
                                                onClick={() => show(item.id)}>
                                            {i18n.t("telop_show")}
                                        </Button>
                                        <Box sx={{flex: "1 1 120px", minWidth: 0,
                                                  overflowWrap: "anywhere"}}>
                                            <Typography variant="body1">{item.text}</Typography>
                                            {item.subText && (
                                                <Typography variant="body2">{item.subText}</Typography>
                                            )}
                                            <Typography variant="caption" color="text.secondary">
                                                {item.seconds > 0
                                                    ? i18n.t("telop_duration", {seconds: item.seconds})
                                                    : i18n.t("telop_until_hidden")}
                                            </Typography>
                                        </Box>
                                        {live && (
                                            <Chip size="small" color="error"
                                                  label={i18n.t("telop_live")}/>
                                        )}
                                        <Stack direction="row" flexShrink={0} ml="auto">
                                            <IconButton size="small" aria-label={named("telop_edit")}
                                                        onClick={() => open({id: item.id, draft: {
                                                            text: item.text, subText: item.subText,
                                                            seconds: String(item.seconds)}})}>
                                                <EditOutlined fontSize="small"/>
                                            </IconButton>
                                            <IconButton size="small" aria-label={named("telop_move_up")}
                                                        disabled={moving || index === 0}
                                                        onClick={() => move(index, -1)}>
                                                <ArrowUpward fontSize="small"/>
                                            </IconButton>
                                            <IconButton size="small" aria-label={named("telop_move_down")}
                                                        disabled={moving || index === items.length - 1}
                                                        onClick={() => move(index, 1)}>
                                                <ArrowDownward fontSize="small"/>
                                            </IconButton>
                                            <IconButton size="small" aria-label={named("telop_delete")}
                                                        onClick={() => open(null, item)}>
                                                <DeleteOutline fontSize="small"/>
                                            </IconButton>
                                        </Stack>
                                    </Stack>
                                );
                            })}
                        </Box>
                    )}
                </Stack>
            </CardContent>
            <Dialog fullWidth maxWidth="sm" open={Boolean(editing || deleting)}
                    onClose={busy ? undefined : () => open(null)}>
                <DialogTitle>
                    {i18n.t(deleting ? "telop_delete"
                        : editing?.id ? "telop_edit" : "telop_add")}
                </DialogTitle>
                <DialogContent dividers inert={busy}>
                    {error && <Alert severity="error" sx={{mb: 2}}>{i18n.t(error)}</Alert>}
                    {deleting ? (
                        <Typography sx={{overflowWrap: "anywhere"}}>
                            {i18n.t("telop_delete_confirm", {text: deleting.text})}
                        </Typography>
                    ) : editing && (
                        <Box sx={{pt: 1}}>
                            <Fields draft={editing.draft}
                                    change={(draft) => setEditing({...editing, draft})}/>
                        </Box>
                    )}
                </DialogContent>
                <DialogActions>
                    <Button onClick={() => open(null)} disabled={busy}>
                        {i18n.t("commentary_roster_cancel")}
                    </Button>
                    <Button variant="contained" color={deleting ? "error" : "primary"}
                            loading={busy}
                            disabled={!deleting && !(editing && validDraft(editing.draft))}
                            onClick={submit}>
                        {i18n.t(deleting ? "telop_delete" : "commentary_roster_save")}
                    </Button>
                </DialogActions>
            </Dialog>
        </Card>
    );
}
