import React from "react";
import {useSelector} from "react-redux";
import {Box, ButtonBase, IconButton, Typography} from "@mui/material";
import i18n from "../i18n/config";
import {ReduxState} from "../redux/store";
import {iconUrl} from "./navTable";
import {SIDEBAR_FONT} from "./parts";
import {useTournamentInfo} from "./useTournamentInfo";

// The AppShell's header (ADR-005 S-final SF-5a-3): the sidebar's top band.
// On its first row, the tournament's and the game's names (one button: it
// opens the Setup page, where they are set) and the collapse button. The
// controls themselves moved onto the Setup page (src/SetupPage).

interface GameState {
    game?: {name?: unknown; selected?: unknown};
}

function useGameName(): string {
    const game = useSelector((root: ReduxState) =>
        (root.autonaState.autonaState as unknown as GameState).game) ?? {};
    // After the tournament is unset the name stays but `selected` is false.
    if (game.selected === false || typeof game.name !== "string") {
        return "";
    }
    return game.name.trim();
}

// The tournament's name takes up to two lines, the game's (`small`) one; what
// is longer is cut with an ellipsis (the whole name is the title).
function Line({text, empty, small = false}: {
    text: string;
    empty: string;
    small?: boolean;
}) {
    return (
        // Unset still reads (text.secondary): text.disabled was ~2:1 on the
        // sidebar, and "no tournament" is what the operator should notice.
        <Typography title={text || empty}
                    color={text && !small ? "text.primary" : "text.secondary"}
                    sx={{fontSize: small ? "0.8125rem" : SIDEBAR_FONT,
                         fontWeight: text && !small ? 700 : 400,
                         lineHeight: 1.35, textAlign: "left",
                         display: "-webkit-box",
                         WebkitLineClamp: small ? 1 : 2,
                         WebkitBoxOrient: "vertical",
                         overflow: "hidden",
                         // A name with no space to break at wraps too.
                         overflowWrap: "anywhere"}}>
            {text || empty}
        </Typography>
    );
}

export function Header({go, onCollapse, collapseRef}: {
    go: (panel: string) => void;
    onCollapse: () => void;
    // The collapse button, for the focus once the sidebar is back.
    collapseRef?: React.Ref<HTMLButtonElement>;
}) {
    const {name} = useTournamentInfo();
    const game = useGameName();
    return (
        <Box sx={{display: "flex", flexDirection: "column", gap: "4px",
                  px: 1, pt: "6px", pb: "10px"}}>
            {/* Above the tournament, where the button that shows the
                sidebar again sits once it is hidden (6 px from the corner,
                the same size): the toggle stays in one place. */}
            <IconButton onClick={onCollapse} ref={collapseRef}
                        aria-label={i18n.t("app_hide_sidebar")}
                        title={i18n.t("app_hide_sidebar")}
                        sx={{width: 34, height: 34, ml: "-2px",
                             alignSelf: "flex-start", borderRadius: "6px"}}>
                <Box component="img" src={iconUrl("sidebar_hide.svg")} alt=""
                     sx={{width: 22, height: 22}}/>
            </IconButton>
            <ButtonBase
                data-testid="app-tournament"
                aria-label={i18n.t("app_open_setup")}
                onClick={() => go("setup")}
                sx={{flex: 1, minWidth: 0, display: "block",
                     px: "6px", py: "3px", borderRadius: "6px",
                     "&:hover": {bgcolor: "rgba(255, 255, 255, 0.06)"},
                     "&.Mui-focusVisible": {outline: "2px solid",
                                            outlineColor: "primary.main"}}}>
                <Line text={name} empty={i18n.t("app_no_tournament")}/>
                <Line text={game} empty={i18n.t("app_no_game")} small/>
            </ButtonBase>
        </Box>
    );
}
