import {BASE_URL} from "../env";
import {SetResult, SetRow, SetsJson} from "./archiveSets";
import {gameNames} from "./archiveTimeline";

// The same local dictionary as the overlays. Only load it for Japanese tags
// in jobs with unresolved sets. Never send player names to a translation API.
interface Reader {
    init(analyzer: unknown): Promise<void>;
    convert(text: string, options: {to: string; romajiSystem: string}): Promise<string>;
}

const include = BASE_URL + "/layout/include/";
let dictionary: Promise<Reader> | undefined;

// These scripts also ship in user-editable layout folders. Pin both LF and
// CRLF copies before executing them in the desktop page.
function loadScript(file: string, integrity: string): Promise<void> {
    return new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = include + file;
        script.integrity = integrity;
        script.crossOrigin = "anonymous";
        script.onload = () => { script.remove(); resolve(); };
        script.onerror = () => { script.remove(); reject(new Error(file)); };
        document.head.appendChild(script);
    });
}

async function initReader(): Promise<Reader> {
    await Promise.all([
        loadScript("kuroshiro.min.js",
            "sha384-HZgkmxVjBpa9l+m11y1IDzWKOf6zV5yo6uVeBFUXd075GrIKu+RN5kgKAY+R3FnH "
            + "sha384-i0fCgQX2L7yc7QngiOa1uCpsr11LT0znqyCpGi9XWIr9w+M5RQ8Re6hZomt4U4DN"),
        loadScript("kuroshiro-analyzer-kuromoji.min.js",
            "sha384-k6NTQiIyDWMriJRpsaiGnNLK1rFuy2nc0g+u4NYhB+VQ5+kMVE3Y4adfrJXtS6xl "
            + "sha384-NOit6gdHi5KYKpNeXLjskpn7d2o9z+7yU2g2Ea5KBWsU9gb7CVKF4C5C7llA9X9m"),
    ]);
    const lib = window as unknown as {
        Kuroshiro: {default: new () => Reader};
        KuromojiAnalyzer: new (options: {dictPath: string}) => unknown;
    };
    const reader = new lib.Kuroshiro.default();
    // Kuromoji joins paths like file names: an absolute URL loses its
    // second slash and repeats the host in the request path.
    await reader.init(new lib.KuromojiAnalyzer({dictPath: "/layout/include/kuromoji"}));
    return reader;
}

function tag(value: unknown): string {
    return typeof value === "string"
        ? value.normalize("NFKC").split(/\s+\|\s+/).pop()!.trim() : "";
}

function fold(value: string): string {
    return value.toLowerCase().replace(/\s+/g, "")
        .replace(/[ァ-ヶ]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 96));
}

function parts(value: unknown): string[] {
    const name = tag(value);
    return name.includes("/") ? [name, ...name.split("/").map((p) => p.trim())].filter(Boolean)
        : [name].filter(Boolean);
}

type Readings = Map<string, string[]>;

export async function readTags(sets: SetsJson): Promise<Readings> {
    const tags = new Set<string>();
    for (const result of sets.unused_sets ?? []) {
        for (const part of [...parts(result.p1), ...parts(result.p2)]) {
            if (/[ぁ-ヿ一-龯]/.test(part)) {
                tags.add(part);
            }
        }
    }
    const readings: Readings = new Map();
    // No pair to compare, or no Latin spelling on screen: skip the
    // dictionary entirely. Literal names and slash aliases need no reader.
    if (!tags.size || !sets.sets.some((row) => {
        if (row.set) {
            return false;
        }
        const names = scoreboard(sets, row);
        return names.length === 2 && names.some((name) => /[a-z]/.test(name));
    })) {
        return readings;
    }
    dictionary ??= initReader().catch((error) => {
        dictionary = undefined;
        throw error;
    });
    const reader = await dictionary;
    for (const name of Array.from(tags)) {
        const values: string[] = [];
        for (const romajiSystem of ["hepburn", "nippon"]) {
            try {
                values.push(await reader.convert(name, {to: "romaji", romajiSystem}));
            } catch {
                // An unreadable tag still has its literal and slash aliases.
            }
        }
        readings.set(name, values);
    }
    return readings;
}

function aliases(name: unknown, readings: Readings): Set<string> {
    return new Set(parts(name).flatMap((p) => [p, ...(readings.get(p) ?? [])])
        .map(fold).filter(Boolean));
}

function scoreboard(sets: SetsJson, row: SetRow): string[] {
    const counts = new Set<string>();
    for (const span of row.game_spans ?? []) {
        const names = gameNames(sets, span);
        for (const [name, share] of Object.entries(names ?? {})) {
            if (share >= 0.5) {
                counts.add(fold(tag(name)));
            }
        }
    }
    if (!counts.size) {
        for (const name of row.seen_names?.length ? row.seen_names : row.labels ?? []) {
            counts.add(fold(tag(name)));
        }
    }
    counts.delete("");
    return Array.from(counts);
}

// A proposal, never a rewrite of the worker's result. Both names must agree
// in the same orientation or reversed. Reject ambiguous rematches, shared
// aliases, inconsistent scores and a result claimed by two video blocks.
export function proposals(sets: SetsJson, readings: Readings): Map<number, SetResult> {
    const options = (sets.unused_sets ?? []).map((result) => ({
        result, a: aliases(result.p1, readings), b: aliases(result.p2, readings),
    }));
    const claims = new Map<SetResult, number[]>();
    for (const row of sets.sets) {
        if (row.set || !options.length) {
            continue;
        }
        const names = scoreboard(sets, row);
        if (names.length !== 2) {
            continue;
        }
        const [x, y] = names;
        const games = row.games ?? row.game_spans?.length;
        const matches = options.filter(({result: {s1, s2}, a, b}) =>
            (!games || typeof s1 !== "number" || typeof s2 !== "number" || games === s1 + s2)
            && ((a.has(x) && b.has(y)) !== (a.has(y) && b.has(x))));
        if (matches.length === 1) {
            const result = matches[0].result;
            const rows = claims.get(result) ?? [];
            rows.push(row.no);
            claims.set(result, rows);
        }
    }
    const found = new Map<number, SetResult>();
    claims.forEach((numbers, result) => {
        if (numbers.length === 1) {
            found.set(numbers[0], result);
        }
    });
    return found;
}
