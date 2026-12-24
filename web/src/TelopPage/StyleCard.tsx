import React from "react";
import {Card, CardContent, MenuItem, Stack, TextField, Typography} from "@mui/material";
import i18n from "../i18n/config";
import {ColorRow} from "../CommentaryPage/SideCards";
import {useStateChoice} from "../PanelShell/useStateChoice";
import {ANIMATIONS, POSITIONS, SIZES, TelopStyle} from "./types";

// The look of the telop: saved and applied to what is on air as it is changed.

type Send = (part: Partial<TelopStyle>) => Promise<unknown>;

export function Choice({name, value, options, send}: {
    name: "position" | "size" | "animation";
    value: string;
    options: readonly string[];
    send: Send;
}) {
    const [chosen, choose] = useStateChoice(value, (next) => send({[name]: next}));
    return (
        <TextField
            select size="small" fullWidth value={chosen}
            label={i18n.t(`telop_${name}`)}
            onChange={(event) => choose(event.target.value)}
        >
            {options.map((option) => (
                <MenuItem key={option} value={option}>
                    {i18n.t(`telop_${name}_${option.replace("-", "_")}`)}
                </MenuItem>
            ))}
        </TextField>
    );
}

export default function StyleCard({style, send}: {style: TelopStyle; send: Send}) {
    const title = i18n.t("telop_style_title");
    return (
        <Card variant="outlined" component="section" aria-label={title}>
            <CardContent>
                <Stack spacing={2}>
                    <Typography variant="subtitle1" component="h2">
                        {title}
                    </Typography>
                    <Choice name="position" value={style.position} options={POSITIONS} send={send}/>
                    <Choice name="size" value={style.size} options={SIZES} send={send}/>
                    <Choice name="animation" value={style.animation} options={ANIMATIONS} send={send}/>
                    <ColorRow label={i18n.t("telop_color_background")} value={style.backgroundColor}
                              send={(color) => send({backgroundColor: color})}/>
                    <ColorRow label={i18n.t("telop_color_accent")} value={style.accentColor}
                              send={(color) => send({accentColor: color})}/>
                    <ColorRow label={i18n.t("telop_color_text")} value={style.textColor}
                              send={(color) => send({textColor: color})}/>
                </Stack>
            </CardContent>
        </Card>
    );
}
