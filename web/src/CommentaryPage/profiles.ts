import type {Caster} from "./CasterCard";

// The roster stores aliases and a preferred spelling. Only the chosen name
// and the five other profile fields ever go into a live slot.
export type ProfileDraft = Omit<Caster, "name" | "display"> & {
    id?: string;
    nameJa: string;
    nameEn: string;
    preferred: "ja" | "en";
};
export type Profile = ProfileDraft & {id: string};

export function fromCaster(caster: Omit<Caster, "display">): ProfileDraft {
    const {name, team, twitter, role, icon, note} = caster;
    const japanese = !name || /[ぁ-ヿ㐀-鿿]/.test(name.normalize("NFKC"));
    return {
        nameJa: japanese ? name : "", nameEn: japanese ? "" : name,
        preferred: japanese ? "ja" : "en", team, twitter, role, icon, note,
    };
}

// Keep single-name records readable without a migration. A dual record's
// compatibility field `name` is derived, so never copy it into an edit.
export type RosterRow = {id: string} & Omit<Caster, "display"> & Partial<ProfileDraft>;
export function readProfile(row: RosterRow): Profile {
    const {id, nameJa, nameEn, preferred, team, twitter, role, icon, note} = row;
    if (preferred && nameJa !== undefined && nameEn !== undefined) {
        return {id, nameJa, nameEn, preferred, team, twitter, role, icon, note};
    }
    return {id, ...fromCaster(row)};
}

export function profileName(profile: ProfileDraft): string {
    return profile.preferred === "ja" ? profile.nameJa : profile.nameEn;
}

export function profileFields(profile: ProfileDraft) {
    const {team, twitter, role, icon, note} = profile;
    return {name: profileName(profile), team, twitter, role, icon, note};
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
    return profiles.filter(({nameJa, nameEn}) =>
        fold(nameJa).includes(needle) || fold(nameEn).includes(needle));
}
