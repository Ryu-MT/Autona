import {SetRow, SetsJson} from "./archiveSets";

// Only extend OUT. Respect the next kept set's reviewed IN, even when
// the list is filtered. Leave a short margin before the next programme.
export function tailLimit(row: SetRow, sets: SetsJson): number {
    let limit = Math.min(row.end + 8, sets.duration ?? Infinity);
    for (const other of sets.sets) {
        if (other.no !== row.no && other.start >= row.start) {
            limit = Math.min(limit, other.start - 0.25);
        }
    }
    return Math.floor(limit * 100) / 100;
}

interface Sample {
    time: number;
    rms: number;
}

// Look for the first sustained drop in the mixed audio. Compare to the
// surrounding material, not one absolute dB threshold: streams vary in
// loudness. Missing, silent or flat audio is not evidence of a pause.
export function quietOut(samples: Sample[], end: number): number | null {
    const levels = samples.map((s) => s.rms).sort((a, b) => a - b);
    const reference = levels[Math.floor(levels.length * 0.8)];
    if (!(reference > 0.001)) {
        return null;
    }
    let since: number | null = null;
    let previous = -Infinity;
    for (const {time, rms} of samples) {
        if (time - previous > 0.15 || rms > reference * 0.25) {
            since = null;
        }
        previous = time;
        if (time < end || rms > reference * 0.25) {
            continue;
        }
        since ??= time;
        if (time - since >= 0.45) {
            return Math.round((since + 0.3) * 100) / 100;
        }
    }
    return null;
}

// A separate, silent player for the local job video (also the worker's
// local download for YouTube). Range seeking keeps multi-hour recordings
// out of memory. Do not touch the controls or volume of the real preview.
export async function scanTail(src: string, end: number, limit: number,
                               signal: AbortSignal): Promise<number | null> {
    const audio = new Audio();
    const context = new AudioContext();
    let timer: number | undefined;
    let timeout: number | undefined;
    try {
        audio.crossOrigin = "anonymous";
        audio.preload = "metadata";
        const analyser = context.createAnalyser();
        analyser.fftSize = 4096;
        const silent = context.createGain();
        silent.gain.value = 0;
        context.createMediaElementSource(audio).connect(analyser);
        analyser.connect(silent).connect(context.destination);
        const buffer = new Float32Array(analyser.fftSize);
        const samples: Sample[] = [];
        return await new Promise<number | null>((resolve, reject) => {
            const failed = () => reject(new Error("Audio unavailable"));
            const finish = () => resolve(quietOut(samples, end));
            audio.onerror = failed;
            audio.onended = finish;
            timeout = window.setTimeout(failed, 15000);
            signal.addEventListener("abort", failed, {once: true});
            const start = Math.max(0, end - 1);
            audio.src = src;
            audio.currentTime = start;
            context.resume().catch(failed);
            audio.play().catch(failed);
            timer = window.setInterval(() => {
                const time = audio.currentTime;
                if (time >= limit) {
                    finish();
                    return;
                }
                if (audio.seeking || audio.readyState < 2 || time < start + 0.15
                    || time <= (samples.at(-1)?.time ?? -1)) {
                    return;
                }
                analyser.getFloatTimeDomainData(buffer);
                let power = 0;
                for (let i = 0; i < buffer.length; i++) {
                    power += buffer[i] ** 2;
                }
                samples.push({time, rms: Math.sqrt(power / buffer.length)});
                if (time >= end + 0.45) {
                    const found = quietOut(samples, end);
                    if (found !== null) {
                        resolve(found);
                    }
                }
            }, 50);
        });
    } finally {
        window.clearInterval(timer);
        window.clearTimeout(timeout);
        audio.onerror = audio.onended = null;
        audio.pause();
        audio.removeAttribute("src");
        audio.load();
        void context.close();
    }
}
