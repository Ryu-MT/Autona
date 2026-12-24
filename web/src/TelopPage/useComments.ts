import React from "react";
import {apiGetJson} from "../api";
import {CommentsData, CommentStatus, commentErrorKey} from "./commentTypes";

const POLL_MS = 2000;

// The comments, read again every POLL_MS while `active` (from this app: what
// asks YouTube is the server, at its own pace). The lists come only when they
// changed. `reread` reads at once, dropping an answer under way; `merge` takes
// a write's answer, which has the status without the lists.
export function useComments(active: boolean) {
    const [data, setData] = React.useState<CommentsData | null>(null);
    const [error, setError] = React.useState("");
    const [reads, setReads] = React.useState(0);
    // The version of the lists held.
    const version = React.useRef<number | null>(null);

    React.useEffect(() => {
        if (!active) {
            return undefined;
        }
        let live = true;
        let timer: ReturnType<typeof setTimeout> | undefined;
        const read = async () => {
            const query = version.current === null ? "" : `?version=${version.current}`;
            try {
                const {data: next} = await apiGetJson<{data: CommentsData}>(
                    `/api/v1/telop/comments${query}`);
                if (!live) {
                    return;
                }
                version.current = next.version;
                setData((held) => ({
                    ...next,
                    comments: next.comments ?? held?.comments ?? [],
                    candidates: next.candidates ?? held?.candidates ?? [],
                }));
                setError("");
            } catch (reason) {
                if (!live) {
                    return;
                }
                console.error(reason);
                setError(commentErrorKey(reason, "telop_comments_load_failed"));
            }
            timer = setTimeout(read, POLL_MS);
        };
        void read();
        return () => {
            live = false;
            clearTimeout(timer);
        };
    }, [active, reads]);

    const reread = React.useCallback(() => setReads((count) => count + 1), []);
    const merge = React.useCallback((status: CommentStatus) => {
        setData((held) => held && {...held, ...status});
        reread();
    }, [reread]);
    return {data, error, reread, merge};
}
