import React from "react";
import {Button, Stack, Typography} from "@mui/material";
import i18n from "../i18n/config";
import {BASE_URL} from "../env";
import {videoPath} from "./archivePreview";
import {scanTail, tailLimit} from "./archiveAudio";
import {formatClock, SetRow, SetsJson} from "./archiveSets";

export default function CommentaryOut({jobId, row, sets, onApply, onListen}: {
    jobId: string;
    row: SetRow;
    sets: SetsJson;
    onApply: (time: number) => void;
    onListen: (time: number) => void;
}) {
    const [status, setStatus] = React.useState<"idle" | "busy" | "none" | "failed" | number>("idle");
    const scan = React.useRef<AbortController | null>(null);
    const limit = tailLimit(row, sets);
    const room = limit - row.end;
    React.useEffect(() => () => scan.current?.abort(), []);
    if (room < 0.5) {
        return null;
    }
    const find = async () => {
        const request = new AbortController();
        scan.current = request;
        setStatus("busy");
        try {
            const time = await scanTail(BASE_URL + videoPath(jobId), row.end, limit, request.signal);
            if (!request.signal.aborted) {
                setStatus(time ?? "none");
            }
        } catch {
            if (!request.signal.aborted) {
                setStatus("failed");
            }
        }
    };
    const suggested = typeof status === "number" && status <= limit ? status : null;
    const extra = Math.min(2, room);
    return (
        <Stack spacing={0.5} sx={{mt: 1}} data-testid="archive-commentary">
            <Stack direction="row" spacing={0.5}>
                <Button size="small" disabled={status === "busy"} onClick={find}>
                    {i18n.t(status === "busy" ? "archive_tail_busy" : "archive_tail_scan")}
                </Button>
                <Button size="small" onClick={() => onApply(Math.min(limit, row.end + extra))}>
                    {i18n.t("archive_tail_extend", {seconds: Number(extra.toFixed(2))})}
                </Button>
            </Stack>
            <Typography variant="caption" role="status">
                {suggested !== null ? i18n.t("archive_tail_suggestion", {
                    time: formatClock(suggested),
                    seconds: (suggested - row.end).toFixed(2),
                }) : status === "failed" ? i18n.t("archive_tail_failed")
                    : status === "none" ? i18n.t("archive_tail_none")
                        : i18n.t("archive_tail_help")}
            </Typography>
            {suggested !== null ? (
                <Stack direction="row" spacing={1}>
                    <Button size="small" onClick={() => onListen(Math.max(row.start, suggested - 3))}>
                        {i18n.t("archive_tail_listen")}
                    </Button>
                    <Button size="small" variant="outlined" onClick={() => onApply(suggested)}>
                        {i18n.t("archive_tail_apply")}
                    </Button>
                </Stack>
            ) : null}
        </Stack>
    );
}
