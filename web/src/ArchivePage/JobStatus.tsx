import React from "react";
import {Alert, Button, Stack, Typography} from "@mui/material";
import i18n from "../i18n/config";
import JobProgressView from "./JobProgressView";
import {Job} from "./archiveSets";
import {RedetectButton} from "./parts";

// A job that runs, and one that ended.

export function Progress({job, readOnly, onAct}: {
    job: Job;
    readOnly: boolean;
    onAct: (action: string) => void;
}) {
    const progress = job.progress;
    return (
        <JobProgressView
            line={progress
                ? `[${progress.index ?? 0}/${progress.count ?? 0}] ${progress.label ?? ""}`
                : null}
            overall={progress?.overall}
            eta={progress?.eta}
            logs={(job.logs ?? []).slice(-5)}
            readOnly={readOnly}
            onCancel={() => onAct("cancel")}/>
    );
}

export function Ended({job, readOnly, onAct, hasReview}: {
    job: Job;
    readOnly: boolean;
    hasReview: boolean;
    onAct: (action: string, body?: object) => void;
}) {
    if (job.state === "done" && hasReview) {
        return null;
    }
    const error = job.error;
    const message = error?.message
        ?? (job.state === "cancelled" || job.state === "done"
            ? "" : i18n.t("archive_failed_unknown"));
    return (
        <Stack spacing={1} sx={{p: 2}}>
            {message ? (
                <Alert severity="error">
                    {message}
                    {error?.hint ? (
                        <Typography variant="body2">{error.hint}</Typography>
                    ) : null}
                </Alert>
            ) : null}
            <Stack direction="row" spacing={1}>
                {job.state !== "done" ? (
                    <Button variant="outlined" disabled={readOnly}
                            onClick={() => onAct("resume")}>
                        {job.state === "error" ? i18n.t("archive_rerun")
                            : i18n.t("archive_resume")}
                    </Button>
                ) : null}
                {!readOnly ? (
                    <RedetectButton disabled={isBusy(job)}
                                    onRun={() => onAct("reanalyze", {redetect: true})}/>
                ) : null}
            </Stack>
        </Stack>
    );
}

// A job runs its analysis or its export (A4), or its thumbnails are drawn
// (A6): each is followed.
export function isBusy(job: Job): boolean {
    return job.state === "running" || job.export?.state === "running"
        || job.thumbs?.state === "running";
}
