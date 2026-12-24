import {apiErrorStatus} from "../api";

// The telop's data (GET /api/v1/telop and the state's `telop`).

export const TEXT_MAX = 200;
export const SECONDS_MAX = 600;

export const POSITIONS = ["bottom-left", "bottom-center", "bottom-right",
                          "top-left", "top-center", "top-right"] as const;
export const SIZES = ["small", "medium", "large"] as const;
export const ANIMATIONS = ["slide", "fade", "none"] as const;

export interface TelopStyle {
    position: string;
    size: string;
    animation: string;
    backgroundColor: string;
    accentColor: string;
    textColor: string;
}

export const DEFAULT_STYLE: TelopStyle = {
    position: "bottom-center",
    size: "medium",
    animation: "slide",
    backgroundColor: "#1a2440",
    accentColor: "#e8b923",
    textColor: "#ffffff",
};

export interface TelopItem {
    id: string;
    text: string;
    subText: string;
    seconds: number;
}

export interface TelopState {
    visible: boolean;
    id: string;
    text: string;
    subText: string;
    seconds: number;
    shownAt: number;
    // Moves when the registered ones change, whoever changed them.
    listRevision: number;
    // "youtube" while a YouTube comment is shown, in commentStyle.
    source?: string;
    style?: Partial<TelopStyle>;
    commentStyle?: Partial<TelopStyle>;
}

export interface TelopData {
    items: TelopItem[];
    style: TelopStyle;
    current: TelopState;
    onAir: boolean;
    now: number;
}

// The same rule as the server's and the overlay's: the server does not clear
// a telop whose time is up, its readers treat it as off air.
export function onAir(telop: TelopState | undefined, now: number): boolean {
    if (!telop?.visible) {
        return false;
    }
    return !(telop.seconds > 0) || now < telop.shownAt + telop.seconds * 1000;
}

// The message's key for a refused or failed request.
export function errorKey(reason: unknown, fallback: string): string {
    const status = apiErrorStatus(reason);
    if (status === 401 || status === 403) {
        return "commentary_token_required";
    }
    if (status === 404) {
        return "telop_gone";
    }
    if (status === 409) {
        return "telop_limit";
    }
    return fallback;
}
