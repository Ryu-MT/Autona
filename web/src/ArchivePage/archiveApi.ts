import i18n from "../i18n/config";
import {apiGetJson, apiPost, ApiError} from "../api";
import {Job} from "./archiveSets";

// The archive's requests, as the page and its parts send them.
export const BASE = "/api/v1/archive";

// The server's own (Japanese) refusal message when it sent one.
export function messageOf(error: unknown): string {
    return (error as ApiError | null)?.detail
        ?? i18n.t("archive_request_failed");
}

export async function getData<T>(path: string): Promise<T> {
    return (await apiGetJson<{data: T}>(path)).data;
}

export async function postJob(path: string, body: unknown): Promise<Job> {
    const text = await apiPost(path, body);
    return (JSON.parse(text) as {data: {job: Job}}).data.job;
}
