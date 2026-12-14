import type {Caster} from "./CasterCard";

export type ProfileDraft = Omit<Caster, "display"> & {id?: string};
export type Profile = ProfileDraft & {id: string};

// Never copy "display" into the roster or its record id onto the overlay.
export function profileFields({name, team, twitter, role, icon, note}: ProfileDraft) {
    return {name, team, twitter, role, icon, note};
}

function fold(text: string): string {
    // Match half-width kana, hiragana input and either Latin case, while
    // keeping the spelling the operator saved for display.
    return text.normalize("NFKC").toLowerCase().trim().replace(/[ぁ-ゖ]/g,
        (ch) => String.fromCharCode(ch.charCodeAt(0) + 0x60));
}

export function matchingProfiles(profiles: Profile[], query: string): Profile[] {
    const needle = fold(query);
    if (!needle) {
        return profiles;
    }
    return profiles.filter(({name}) => fold(name).includes(needle));
}
