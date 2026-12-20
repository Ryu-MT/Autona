import React from "react";
import {Box, Stack, Typography} from "@mui/material";
import i18n from "../i18n/config";
import {FeedbackProvider, showSnackbar} from "../ScoreboardPage/Feedback";
import {usePanelShell} from "../PanelShell/context";
import {useReport} from "../AppShell/parts";
import {EventContent} from "../EventPage";
import {StreamContent} from "../StreamPage";
import {FormatCard, useNoticedFormat} from "./FormatCard";
import {PostTemplateCard} from "./PostTemplateCard";
import {ModsSwitch} from "./ModsSwitch";

// The 事前設定 panel as a React page, /web/setup: what is set before a
// broadcast, in one scroll. The tournament (start.gg / Hivee), its details
// with the game and its modded content switch, the battle format, the
// tournament's colours, its icon / banner -- the EventPage's cards plus the
// two the sidebar's header used to hold -- then the stream channels (the
// StreamPage's cards). One FeedbackProvider for all of them: a failure of the
// battle format or the modded content switch is told in the page's snackbar,
// as the cards' are. Each half reads and writes through /api/v1 as it did as
// a page of its own.

function SetupContent() {
    const {language} = usePanelShell();
    const [format, reread] = useNoticedFormat();
    const report = useReport(
        React.useCallback((message, severity = "error") =>
            showSnackbar(message, severity), []),
        React.useCallback(() => i18n.t("stream_token_required"), []),
        React.useCallback(() => i18n.t("request_failed"), []));

    React.useEffect(() => {
        const previous = document.title;
        document.title = `Autona ${i18n.t("app_setup")}`;
        return () => {
            document.title = previous;
        };
    }, [language]);

    return (
        <Box component="main"
             sx={{minHeight: "100vh", bgcolor: "background.default", p: 2}}>
            <Stack spacing={2} sx={{maxWidth: 720, mx: "auto"}}>
                {/* The key keeps the card mounted when the games are read
                    and the cards around it change. */}
                <EventContent formatCard={<FormatCard key="format" report={report}
                                                      read={format} reread={reread}/>}
                              modsSwitch={<ModsSwitch report={report}/>}/>
                <Typography variant="subtitle2" component="h2"
                            color="text.secondary" sx={{pt: 1}}>
                    {i18n.t("setup_stream_heading")}
                </Typography>
                <StreamContent/>
                <PostTemplateCard activeBoard={format?.board ?? 1}/>
            </Stack>
        </Box>
    );
}

export default function SetupPage() {
    return (
        <FeedbackProvider>
            <SetupContent/>
        </FeedbackProvider>
    );
}
