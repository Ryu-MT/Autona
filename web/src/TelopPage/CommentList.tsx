import React from "react";
import {Box, Button, Card, CardContent, Link, Stack, Typography} from "@mui/material";
import i18n from "../i18n/config";
import {TelopComment, watchUrl} from "./commentTypes";

// A list of YouTube comments, the newest at the bottom, in a box of its own
// height: what is above and below it stays where it is.
//
// No row moves under a finger: while the pointer is on the list, for TOUCH_MS
// after a touch, and while it is scrolled back, the rows drawn stay the ones
// they were. What came or was dropped meanwhile waits, and "to the latest" is
// offered beside the title, where it covers no row; one deleted is marked in
// its place. Let go at the bottom, the list takes in what waited and follows
// again.

// Where YouTube's own logo goes once there is one: the name as text for now
// (its logo is not to be redrawn or altered). A link to the stream.
export function YouTubeMark({videoId}: {videoId: string}) {
    return videoId ? (
        <Link href={watchUrl(videoId)} target="_blank" rel="noopener noreferrer">
            YouTube
        </Link>
    ) : <>YouTube</>;
}

// This near the bottom counts as at it.
const NEAR_PX = 8;
const TOUCH_MS = 1000;
// A press this soon after the rows moved was aimed at another one.
const MOVED_MS = 400;

function CommentList({title, videoId, comments, older = false, height, empty, actions}: {
    title: string;
    videoId: string;
    comments: TelopComment[];
    // There are some before the first of `comments`.
    older?: boolean;
    height: number;
    empty: string;
    actions: (comment: TelopComment, gone: boolean) => React.ReactNode;
}) {
    const box = React.useRef<HTMLDivElement>(null);
    const following = React.useRef(true);
    const held = React.useRef(false);
    const release = React.useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
    // The scroll position last seen: at another one, it was scrolled.
    const seen = React.useRef(0);
    const movedAt = React.useRef(-MOVED_MS);
    const pressedEarly = React.useRef(false);
    const latest = React.useRef({comments, older});
    // What is drawn: the latest, or an earlier one while the list is held.
    const [drawn, setDrawn] = React.useState(latest.current);
    const before = React.useRef(drawn);
    const [behind, setBehind] = React.useState(false);

    // Nothing has a size while the tab is not shown.
    const settle = React.useCallback(() => {
        const element = box.current;
        if (!element || element.clientHeight === 0) {
            return;
        }
        const top = element.scrollTop;
        element.scrollTop = following.current
            ? element.scrollHeight - element.clientHeight : seen.current;
        seen.current = element.scrollTop;
        if (seen.current !== top) {
            movedAt.current = performance.now();
        }
    }, []);
    const adopt = React.useCallback(() => {
        const element = box.current;
        if (element && element.clientHeight > 0 && element.scrollTop !== seen.current) {
            seen.current = element.scrollTop;
            following.current = element.scrollHeight - element.scrollTop
                - element.clientHeight <= NEAR_PX;
            setBehind(!following.current);
        }
        if (following.current && !held.current) {
            setDrawn(latest.current);
        }
    }, []);

    React.useLayoutEffect(() => {
        latest.current = {comments, older};
        adopt();
    }, [comments, older, adopt]);
    React.useLayoutEffect(() => {
        // Added at the end, they move no other.
        if (before.current.comments.some(({id}, index) => drawn.comments[index]?.id !== id)) {
            movedAt.current = performance.now();
        }
        before.current = drawn;
        settle();
    }, [drawn, settle]);

    // The tab shown again, or the window made narrower.
    React.useEffect(() => {
        const element = box.current;
        if (!element || typeof ResizeObserver === "undefined") {
            return undefined;
        }
        const observer = new ResizeObserver(settle);
        observer.observe(element);
        return () => observer.disconnect();
    }, [settle]);
    React.useEffect(() => () => clearTimeout(release.current), []);

    const hold = () => {
        clearTimeout(release.current);
        held.current = true;
    };
    const letGo = (after: number) => {
        clearTimeout(release.current);
        const free = () => {
            held.current = false;
            adopt();
        };
        if (after) {
            release.current = setTimeout(free, after);
        } else {
            free();
        }
    };
    const toLatest = () => {
        following.current = true;
        setBehind(false);
        setDrawn(latest.current);
        settle();
    };
    const early = () => performance.now() - movedAt.current < MOVED_MS;

    const now = new Set(comments.map(({id}) => id));
    const then = new Set(drawn.comments.map(({id}) => id));
    const added = comments.filter(({id}) => !then.has(id)).length;
    // Not among the latest: deleted, unless newer ones pushed it out.
    const gone = (comment: TelopComment) => !now.has(comment.id)
        && !(older && comment.videoId === comments[0]?.videoId
             && Date.parse(comment.publishedAt) <= Date.parse(comments[0].publishedAt));

    return (
        <Card variant="outlined" component="section" aria-label={title}>
            <CardContent>
                <Stack spacing={1}>
                    <Stack direction="row" alignItems="center" spacing={1}>
                        {/* One height, whatever the button says: the list
                            below stays where it is. */}
                        <Box sx={{flex: 1, minWidth: 0}}>
                            <Typography variant="subtitle1" component="h2" noWrap>
                                {title}
                            </Typography>
                            <Typography variant="body2" component="div">
                                <YouTubeMark videoId={videoId}/>
                            </Typography>
                        </Box>
                        <Button size="small" variant="contained" onClick={toLatest}
                                sx={{flexShrink: 0, whiteSpace: "nowrap",
                                     visibility: behind || added ? "visible" : "hidden"}}>
                            {added ? i18n.t("telop_comments_latest_new", {added})
                                : i18n.t("telop_comments_latest")}
                        </Button>
                    </Stack>
                    {/* A touch's own events: its pointer is gone once it scrolls.
                        A pen's leaves before its click. */}
                    <Box ref={box} onScroll={adopt} data-testid="comment-box"
                         onPointerEnter={({pointerType}) => {
                             if (pointerType !== "touch") {
                                 hold();
                             }
                         }}
                         onPointerLeave={({pointerType}) => {
                             if (pointerType !== "touch") {
                                 letGo(pointerType === "pen" ? TOUCH_MS : 0);
                             }
                         }}
                         onTouchStart={hold}
                         onTouchEnd={({touches}) => {
                             if (touches.length === 0) {
                                 letGo(TOUCH_MS);
                             }
                         }}
                         onTouchCancel={() => letGo(TOUCH_MS)}
                         onPointerDownCapture={() => {
                             pressedEarly.current = early();
                         }}
                         onClickCapture={(event) => {
                             if (pressedEarly.current || early()) {
                                 event.preventDefault();
                                 event.stopPropagation();
                             }
                             pressedEarly.current = false;
                         }}
                         sx={{position: "relative", height, overflowY: "auto",
                              overflowAnchor: "none", border: 1, borderColor: "divider"}}>
                        {drawn.comments.length === 0 ? (
                            <Typography variant="body2" color="text.secondary" sx={{p: 1}}>
                                {empty}
                            </Typography>
                        ) : (
                            <Box component="ul" sx={{listStyle: "none", m: 0, p: 0}}>
                                {drawn.older && (
                                    <Typography component="li" variant="caption"
                                                color="text.secondary"
                                                sx={{display: "block", px: 1, py: 0.5,
                                                     textAlign: "center"}}>
                                        {i18n.t("telop_comments_older")}
                                    </Typography>
                                )}
                                {drawn.comments.map((comment, index) => (
                                    <React.Fragment key={comment.id}>
                                        {comment.afterPause && !drawn.comments[index - 1]?.afterPause && (
                                            <Box component="li" role="separator"
                                                 sx={{px: 1, py: 0.5, textAlign: "center",
                                                      typography: "caption",
                                                      color: "warning.contrastText",
                                                      bgcolor: "warning.main"}}>
                                                {i18n.t("telop_comments_while_paused")}
                                            </Box>
                                        )}
                                        <Row comment={comment} gone={gone(comment)}
                                             actions={actions}/>
                                    </React.Fragment>
                                ))}
                            </Box>
                        )}
                    </Box>
                </Stack>
            </CardContent>
        </Card>
    );
}

function Row({comment, gone, actions}: {
    comment: TelopComment;
    gone: boolean;
    actions: (comment: TelopComment, gone: boolean) => React.ReactNode;
}) {
    const at = new Date(comment.publishedAt);
    return (
        <Box component="li" data-id={comment.id}
             sx={{p: 1, borderBottom: 1, borderBottomColor: "divider",
                  overflowWrap: "anywhere",
                  ...(comment.afterPause && {borderLeft: 4, borderLeftColor: "warning.main"})}}>
            <Box sx={{position: "relative"}}>
                {/* Deleted, it says so at the height it had. */}
                <Box sx={gone ? {visibility: "hidden"} : undefined}>
                    <Typography variant="caption" color="text.secondary" component="p">
                        {comment.author}
                        {" · "}
                        {at.toLocaleTimeString(i18n.language, {hour: "2-digit", minute: "2-digit"})}
                        {" · "}
                        <YouTubeMark videoId={comment.videoId}/>
                    </Typography>
                    <Typography variant="body1">{comment.text}</Typography>
                </Box>
                {gone && (
                    <Typography variant="body2" color="text.secondary"
                                sx={{position: "absolute", top: 0, left: 0}}>
                        {i18n.t("telop_comments_deleted")}
                    </Typography>
                )}
            </Box>
            <Stack direction="row" flexWrap="wrap" sx={{gap: 1, mt: 0.5}}>
                {actions(comment, gone)}
            </Stack>
        </Box>
    );
}

export default React.memo(CommentList);
