import React from "react";
import {Button, Card, CardContent, Stack, Typography} from "@mui/material";
import i18n from "../i18n/config";
import {onAir, TelopState} from "./types";

// What is on air now, and taking it off. `offset` is the server's clock minus
// this one's (a page opened from another computer). `compact`: long texts are
// cut, for the page's own window, where the card stays above the list.
// `steady`: one height whatever is on air, so that the comments' rows below
// do not move under a finger when one is shown or its time is up.
export default function OnAirCard({telop, offset, hide, compact, steady}: {
    telop: TelopState | undefined;
    offset: number;
    hide: () => void;
    compact: boolean;
    steady: boolean;
}) {
    const [, tick] = React.useState(0);
    const now = Date.now() + offset;
    const live = onAir(telop, now);
    const timed = live && (telop?.seconds ?? 0) > 0;

    React.useEffect(() => {
        if (!timed) {
            return undefined;
        }
        const timer = setInterval(() => tick((count) => count + 1), 250);
        return () => clearInterval(timer);
    }, [timed, telop?.shownAt]);

    const remaining = timed && telop
        ? Math.min(telop.seconds,
                   Math.ceil((telop.shownAt + telop.seconds * 1000 - now) / 1000))
        : 0;
    const title = i18n.t("telop_on_air_title");
    const cut = (lines: number) => ({
        overflowWrap: "anywhere",
        ...((compact || steady) && {display: "-webkit-box", WebkitBoxOrient: "vertical",
                                    WebkitLineClamp: lines, overflow: "hidden"}),
    });

    return (
        <Card variant="outlined" component="section" aria-label={title}>
            <CardContent>
                <Stack spacing={1} alignItems="flex-start">
                    <Typography variant="subtitle1" component="h2">
                        {title}
                    </Typography>
                    <Stack spacing={steady ? 0 : 1} alignItems="flex-start"
                           sx={steady ? {height: 92, overflow: "hidden"} : undefined}>
                        {live && telop ? (
                            <>
                                <Typography variant={steady ? "body1" : "h6"} component="p" sx={cut(2)}>
                                    {telop.text}
                                </Typography>
                                {telop.subText && (
                                    <Typography variant="body2" sx={cut(steady ? 1 : 2)}>
                                        {telop.subText}
                                    </Typography>
                                )}
                                <Typography variant="body2" color="text.secondary">
                                    {timed ? i18n.t("telop_remaining", {seconds: remaining})
                                        : i18n.t("telop_until_hidden")}
                                </Typography>
                            </>
                        ) : (
                            <Typography variant="body2" color="text.secondary">
                                {i18n.t("telop_off_air")}
                            </Typography>
                        )}
                    </Stack>
                    {/* Also offered off air: the state may still say visible. */}
                    <Button variant="contained" color="error" onClick={hide}>
                        {i18n.t("telop_hide")}
                    </Button>
                </Stack>
            </CardContent>
        </Card>
    );
}
