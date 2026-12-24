// The plugin stores true for hidden fields. Both panels check visible ones.
export const FIELDS = ["name", "team", "role", "icon", "note", "twitter"] as const;
export type Field = typeof FIELDS[number];
export type MutedFields = Partial<Record<Field, boolean>>;
