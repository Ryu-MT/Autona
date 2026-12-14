export type Fields = Record<string, string>;

export interface PostSettings {
    templates: Fields;
    overrides: Fields;
}

export interface PostEditor extends PostSettings {
    defaults: Fields;
    fields: Fields;
    maxLength: number;
    groups: Record<"single" | "team" | "player" | "crew" | "member", string[]>;
    slots: number;
}

export const METADATA = ["tournament.name", "event.name", "channel.url"];
export const COMMON = [...METADATA, "round", "phase", "pool", "match"];

function allowed(key: string, board: number, groups: PostEditor["groups"]) {
    if (COMMON.includes(key)) return true;
    const [side, field, detail, extra] = key.split(".");
    if (extra !== undefined) return false;
    if (board === 1) {
        return /^p[12]$/.test(side) && detail === undefined && groups.single.includes(field);
    }
    if (!/^team[12]$/.test(side)) return false;
    if (detail === undefined) return groups[board === 2 ? "team" : "crew"].includes(field);
    return board === 2
        ? /^player[1-9][0-9]?$/.test(field) && groups.player.includes(detail)
        : /^member[1-9]$/.test(field) && groups.member.includes(detail);
}

// Like core/PostTemplate.py, substitute once. A player's name may itself
// contain braces. Discard the label if all values on a line are absent.
export function previewPost(template: string, fields: Fields, board: number,
                            groups: PostEditor["groups"]): string | null {
    if (/\{\{\{|\}\}\}/.test(template) || Array.from(template).some(char =>
        (char < " " && char !== "\n" && char !== "\t") || char.charCodeAt(0) === 127)) return null;
    const lines: string[] = [];
    for (const line of template.split("\n")) {
        const pattern = /\{\{([a-zA-Z0-9_.]+)\}\}/g;
        if (/\{\{|\}\}/.test(line.replace(pattern, ""))) return null;
        const names = Array.from(line.matchAll(pattern), match => match[1]);
        if (names.some(name => !allowed(name, board, groups))) return null;
        if (!names.length || names.some(name => fields[name])) {
            lines.push(line.replace(pattern, (_, key) => fields[key] ?? ""));
        }
    }
    return lines.join("\n");
}

export function invalidOverride(key: string, value?: string): boolean {
    if (!value) return false;
    if (key !== "channel.url") return Array.from(value).length > 500;
    try {
        const url = new URL(value);
        return !["http:", "https:"].includes(url.protocol) || !!url.username
            || !!url.password || Array.from(value).length > 2048;
    } catch {
        return true;
    }
}
