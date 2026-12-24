import React from "react";
import {Alert, Button, IconButton, Stack, Typography} from "@mui/material";
import {DeleteOutline} from "@mui/icons-material";
import i18n from "../i18n/config";
import {apiDelete, apiErrorStatus, apiPatch, apiPost, apiPut} from "../api";
import {showSnackbar} from "../ScoreboardPage/Feedback";
import {useDocumentVisibility} from "../PanelShell/useDocumentVisibility";
import {useSerialRequests, WRITE_OPTIONS} from "../PanelShell/requests";
import {KeyCard, KeyFields, ReadingCard, SettingsCard} from "./CommentCards";
import CommentList from "./CommentList";
import {commentErrorKey, CommentSettingsPart, TelopComment} from "./commentTypes";
import {useComments} from "./useComments";

const PATH = "/api/v1/telop/comments";

// The YouTube comments' tab: kept while the other tab shows (`shown`: this
// one does), but nothing is read then. Nothing goes on air by itself: `show`
// is a press of a row's button.
export default function CommentsTab({shown, onAirSerial}: {
    shown: boolean;
    // The order of what goes on air and comes off, the page's own.
    onAirSerial: ReturnType<typeof useSerialRequests>;
}) {
    const {visible} = useDocumentVisibility();
    const {data, error, reread, merge} = useComments(shown && visible);
    const serial = useSerialRequests();

    // A failure is shown and passed on to the caller.
    const write = React.useCallback((request: () => Promise<string>, queue = serial) =>
        queue(request).then((text) => JSON.parse(text).data, (reason: unknown) => {
            console.error(reason);
            showSnackbar(i18n.t(commentErrorKey(reason)), "error");
            reread();
            throw reason;
        }), [serial, reread]);
    const change = React.useCallback(
        (request: () => Promise<string>) => write(request).then(merge), [write, merge]);
    const post = React.useCallback((path: string, body?: object) => {
        change(() => apiPost(`${PATH}${path}`, body, WRITE_OPTIONS)).catch(() => undefined);
    }, [change]);

    const start = React.useCallback((url: string) =>
        serial(() => apiPost(`${PATH}:start`, {url}, WRITE_OPTIONS)).then((text) => {
            merge(JSON.parse(text).data);
            return "";
        }, (reason: unknown) => {
            console.error(reason);
            if (apiErrorStatus(reason) === 400) {
                return "telop_comments_url_invalid";
            }
            const key = commentErrorKey(reason);
            showSnackbar(i18n.t(key), "error");
            return key;
        }), [serial, merge]);
    const saveKey = (key: string) => {
        change(() => apiPut(`${PATH}/key`, {key}, WRITE_OPTIONS)).catch(() => undefined);
    };
    const removeKey = () => {
        change(() => apiDelete(`${PATH}/key`, WRITE_OPTIONS)).catch(() => undefined);
    };
    const sendSettings = React.useCallback((part: CommentSettingsPart) =>
        change(() => apiPatch(`${PATH}/settings`, part, WRITE_OPTIONS)), [change]);

    const showButtons = React.useCallback((comment: TelopComment, gone: boolean) => (
        [true, false].map((withAuthor) => {
            const label = i18n.t(withAuthor ? "telop_comments_show_named"
                : "telop_comments_show_unnamed");
            return (
                <Button key={label} size="small" variant="contained" disabled={gone}
                        aria-label={`${label}: ${comment.text}`}
                        onClick={() => {
                            write(() => apiPost(`${PATH}:show`, {id: comment.id, withAuthor},
                                                WRITE_OPTIONS), onAirSerial)
                                .catch(() => undefined);
                        }}>
                    {label}
                </Button>
            );
        })), [write, onAirSerial]);
    const candidates = data?.candidates;
    const listActions = React.useCallback((comment: TelopComment, gone: boolean) => (
        <>
            {/* Its words stay when it is one: the row keeps its height. */}
            <Button size="small" variant="outlined"
                    disabled={gone || candidates?.some(({id}) => id === comment.id)}
                    aria-label={`${i18n.t("telop_comments_add")}: ${comment.text}`}
                    onClick={() => post("/candidates", {id: comment.id})}>
                {i18n.t("telop_comments_add")}
            </Button>
            {showButtons(comment, gone)}
        </>
    ), [candidates, post, showButtons]);
    const candidateActions = React.useCallback((comment: TelopComment, gone: boolean) => (
        <>
            {showButtons(comment, gone)}
            <IconButton size="small" sx={{ml: "auto"}} disabled={gone}
                        aria-label={`${i18n.t("telop_comments_remove")}: ${comment.text}`}
                        onClick={(event) => {
                            // A double click's second is the same one again.
                            if (event.detail <= 1) {
                                post("/candidates:delete", {id: comment.id});
                            }
                        }}>
                <DeleteOutline fontSize="small"/>
            </IconButton>
        </>
    ), [post, showButtons]);

    if (!data) {
        return error ? (
            <Alert severity="warning" action={
                <Button color="inherit" onClick={reread}>{i18n.t("commentary_reload")}</Button>
            }>{i18n.t(error)}</Alert>
        ) : shown ? <Typography>{i18n.t("commentary_loading")}</Typography> : null;
    }
    const keyProps = {data, save: saveKey, remove: removeKey};
    // Nothing to do yet but to register a key.
    const first = !data.keySet && data.status === "idle"
        && data.comments.length === 0 && data.candidates.length === 0;
    return (
        <Stack spacing={2}>
            {!data.keySet && <KeyCard {...keyProps}/>}
            {!first && (
                <>
                    <ReadingCard data={data} failed={error} start={start}
                                 act={(name) => post(`:${name}`)}/>
                    <CommentList title={i18n.t("telop_comments_candidates_title")}
                                 videoId={data.video.id} comments={data.candidates}
                                 height={240} empty={i18n.t("telop_comments_candidates_empty")}
                                 actions={candidateActions}/>
                    {/* Another stream is looked up: the list is still the
                        last one's. */}
                    <CommentList title={i18n.t("telop_comments_list_title")}
                                 videoId={data.comments[0]?.videoId ?? data.video.id}
                                 comments={data.comments} older={data.older}
                                 height={440} empty={i18n.t("telop_comments_list_empty")}
                                 actions={listActions}/>
                    <SettingsCard settings={data.settings} send={sendSettings}>
                        {data.keySet && <KeyFields {...keyProps}/>}
                    </SettingsCard>
                </>
            )}
        </Stack>
    );
}
