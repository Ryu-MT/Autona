import React from "react";
import {Button, Card, CardContent, Stack, Typography} from "@mui/material";
import i18n from "../i18n/config";
import {onAir, TelopState} from "./types";

// What is on air now, and taking it off. `offset` is the server's clock minus
// this one's (a page opened from another computer). `compact`: long texts are
// cut, for the page's own window, where the card stays above the list.
export default function OnAirCard({telop, offset, hide, compact}: {
    telop: TelopState | undefined;
    offset: number;
    hide: () => void;
    compact: boolean;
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
    const text = {
        overflowWrap: "anywhere",
        ...(compact && {display: "-webkit-box", WebkitBoxOrient: "vertical",
                        WebkitLineClamp: 2, overflow: "hidden"}),
    };

    return (
        <Card variant="outlined" component="section" aria-label={title}>
            <CardContent>
                <Stack spacing={1} alignItems="flex-start">
                    <Typography variant="subtitle1" component="h2">
                        {title}
                    </Typography>
                    {live && telop ? (
                        <>
                            <Typography variant="h6" component="p" sx={text}>
                                {telop.text}
                            </Typography>
                            {telop.subText && (
                                <Typography variant="body2" sx={text}>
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
                    {/* Also offered off air: the state may still say visible. */}
                    <Button variant="contained" color="error" onClick={hide}>
                        {i18n.t("telop_hide")}
                    </Button>
                </Stack>
            </CardContent>
        </Card>
    );
}
