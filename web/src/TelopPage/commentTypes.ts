import {apiErrorCode, apiErrorStatus} from "../api";
import {TelopStyle} from "./types";

// The YouTube comments' data (GET /api/v1/telop/comments).

export interface TelopComment {
    id: string;
    videoId: string;
    author: string;
    text: string;
    publishedAt: string;
    // Written while the reading was paused, read once it was resumed.
    afterPause: boolean;
}

// The comments' own place and colors; the size and the animation are the
// telop's.
export type CommentStyle = {same: boolean}
    & Pick<TelopStyle, "position" | "backgroundColor" | "accentColor" | "textColor">;

export interface CommentSettings {
    hours: number;
    seconds: number;
    style: CommentStyle;
}

export type CommentSettingsPart = Partial<Omit<CommentSettings, "style">>
    & {style?: Partial<CommentStyle>};

export interface CommentStatus {
    version: number;
    status: "idle" | "starting" | "running" | "paused" | "ended" | "error";
    code: string;
    retrying: boolean;
    gap: boolean;
    video: {id: string; title: string};
    keySet: boolean;
    keySupported: boolean;
    settings: CommentSettings;
    interval: number;
    usedUnits: number;
    // There are comments before the first of the list.
    older: boolean;
}

export interface CommentsData extends CommentStatus {
    candidates: TelopComment[];
    comments: TelopComment[];
}

export const HOURS_MIN = 1;
export const HOURS_MAX = 24;
export const DEFAULT_SECONDS = 10;
// A Google project's day.
export const QUOTA_UNITS = 10000;

// The server's Interval() (core/TelopComments.py), for what is being typed.
export function intervalOf(hours: number): number {
    return Math.max(5, Math.ceil(2 * hours));
}

export function validHours(hours: string): boolean {
    const value = Number(hours);
    return hours.trim() !== "" && value >= HOURS_MIN && value <= HOURS_MAX
        && Number.isInteger(value * 2);
}

export function watchUrl(videoId: string): string {
    return `https://www.youtube.com/watch?v=${videoId}`;
}

// The message's key for a refused or failed request.
export function commentErrorKey(reason: unknown, fallback = "request_failed"): string {
    const status = apiErrorStatus(reason);
    if (status === 401 || status === 403) {
        return "commentary_token_required";
    }
    if (status === 404) {
        return "telop_comments_gone";
    }
    switch (apiErrorCode(reason)) {
        case "KEY_UNSUPPORTED": return "telop_comments_key_unsupported";
        case "NOT_READY": return "telop_comments_not_reading";
        case "CONFLICT": return "telop_comments_candidates_full";
        default: return fallback;
    }
}
