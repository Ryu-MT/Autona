import {archiveEditorHeaders} from "../archiveEditor";
import {BASE_URL} from "../env";

// ArchiveWorker.Preview returns independent WebM segments starting at zero.
// Putting them at their original offsets keeps the native video controls,
// timeline and review edits on the same clock, including after a long seek.
const SECONDS = 6;
const TYPE = 'video/webm; codecs="vp8, opus"';

export async function previewBytes(jobId: string, start: number,
                                   kind: "audio" | "video", signal: AbortSignal) {
    const path = `/api/v1/archive/jobs/${encodeURIComponent(jobId)}/preview`
        + `?kind=${kind}&start=${start.toFixed(3)}`;
    const response = await fetch(BASE_URL + path, {
        signal, headers: archiveEditorHeaders(path), redirect: "error",
    });
    if (!response.ok) {
        throw new Error("Archive preview unavailable");
    }
    return response.arrayBuffer();
}

export function canStreamPreview(): boolean {
    return typeof MediaSource !== "undefined" && MediaSource.isTypeSupported(TYPE);
}

export function streamPreview(video: HTMLVideoElement, jobId: string,
                              duration: number, start: number, failed: () => void) {
    const media = new MediaSource();
    const url = URL.createObjectURL(media);
    const request = new AbortController();
    const loaded = new Set<number>();
    let buffer: SourceBuffer | undefined;
    let loading = false;
    const last = Math.ceil(duration / SECONDS) - 1;
    const position = () => Math.min(last, Math.floor(video.currentTime / SECONDS));

    // Serialize requests even when scrubbing. After each response the newest
    // position wins. Pausing stops prefetches, leaving just the current piece.
    const pump = async () => {
        if (media.readyState === "closed" || loading || buffer?.updating || request.signal.aborted) {
            return;
        }
        const current = position();
        try {
            if (buffer && loaded.size >= 8) {
                // Keep the current segment and its neighbours. Each removal
                // is asynchronous and ends in another updateend.
                const old = [...loaded].find((i) => Math.abs(i - current) > 1);
                if (old !== undefined) {
                    loaded.delete(old);
                    buffer.remove(old * SECONDS, (old + 1) * SECONDS);
                    return;
                }
            }
            let index = current;
            if (loaded.has(current)) {
                if (current === last && media.readyState === "open") {
                    media.endOfStream();
                }
                if (video.paused || current === last || loaded.has(current + 1)
                    || (current + 1) * SECONDS - video.currentTime > 4) {
                    return;
                }
                index++;
            }
            loading = true;
            const data = await previewBytes(jobId, index * SECONDS, "video", request.signal);
            loading = false;
            if (request.signal.aborted) {
                return;
            }
            if (position() !== current && position() !== index) {
                void pump();
                return;
            }
            if (!buffer) {
                // MSE requires the exact track list. FFmpeg's WebM header
                // contains the A_OPUS CodecID only for recordings with audio.
                const header = new TextDecoder().decode(data.slice(0, 4096));
                buffer = media.addSourceBuffer(header.includes("A_OPUS")
                    ? TYPE : 'video/webm; codecs="vp8"');
                buffer.addEventListener("updateend", pump);
                buffer.addEventListener("error", failed);
            }
            buffer.timestampOffset = index * SECONDS;
            buffer.appendBuffer(data);
            loaded.add(index);
        } catch {
            if (!request.signal.aborted) {
                failed();
            }
        }
    };
    const open = () => {
        try {
            media.duration = duration;
            void pump();
        } catch {
            failed();
        }
    };
    media.addEventListener("sourceopen", open, {once: true});
    const events = ["seeking", "play", "timeupdate", "waiting"];
    events.forEach((name) => video.addEventListener(name, pump));
    video.src = url;
    if (start > 0) {
        video.currentTime = start;
    }
    return () => {
        request.abort();
        events.forEach((name) => video.removeEventListener(name, pump));
        media.removeEventListener("sourceopen", open);
        buffer?.removeEventListener("updateend", pump);
        buffer?.removeEventListener("error", failed);
        URL.revokeObjectURL(url);
    };
}
