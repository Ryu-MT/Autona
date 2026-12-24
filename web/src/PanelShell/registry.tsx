import React from "react";
import ShellCheckPage from "./ShellCheckPage";
import CommentaryPage from "../CommentaryPage";
import SetupPage from "../SetupPage";
import Top8Page from "../Top8Page";
import StatsPage from "../StatsPage";
import StatsPreviewPage from "../StatsPreviewPage";
import EffectsPage from "../EffectsPage";
import PlayerBrowserPage from "../PlayerBrowserPage";
import ThumbnailPage from "../ThumbnailPage";
import ResultPage from "../ResultPage";
import BoardPage from "../BoardPage";
import ScorePage from "../ScorePage";
import SettingsPage from "../SettingsPage";
import ApiPage from "../GuidePages/ApiPage";
import CompanionPage from "../GuidePages/CompanionPage";
import ObsPage from "../GuidePages/ObsPage";
import AboutPage from "../GuidePages/AboutPage";
import AssetsPage from "../AssetsPage";
import ArchivePage from "../ArchivePage";
import PluginsPage from "../PluginsPage";
import TelopPage from "../TelopPage";

// The React panels, by the name in their URL (/web/<panel>). Must name the
// same panels as WEB_PANELS in src/core/WebAccess.py, which decides what the
// server serves (tests/test_web_access.py compares the two). "shell-check"
// is the empty page that checks the shell itself (ADR-005 S4a);
// "commentary" the caster line-up (S4b); "setup" 事前設定 (the tournament,
// the battle format and the stream channels in one page: S4g's 大会情報 and
// S4e's 配信設定 merged); "top8" Top 8 表示設定 (S4i); "stats" 統計情報 and the
// tournament's match list (S4k); "statsPreview" 統計情報表示設定 (S4l); "effects" 演出設定 (the winner popup);
// "playerBrowser" 選手リスト (S4n); "thumbnail" サムネイル (S4p); "result"
// 大会リザルト (S4r); "board" スコアボード設定 (S4s); "scoreboard" スコアボード入力
// (S4aa); "settings" 設定 (S4af: the Help & Settings menu's, not a sidebar
// item); "api" / "companion" / "obs" the API reference & tester and the
// Companion and OBS guides, "about" About Autona (S-final SF-4a-2: the
// menu's too, the Qt windows until then); "assets" Add game assets (SF-4b-2); "archive" the
// archive clipper (ADR-006 A1); "plugins" the plugins page (ADR-009 D4);
// "telop" テロップ (free text on the stream).
export const PANELS: Record<string, React.ComponentType> = {
    "shell-check": ShellCheckPage,
    "commentary": CommentaryPage,
    "setup": SetupPage,
    "top8": Top8Page,
    "stats": StatsPage,
    "statsPreview": StatsPreviewPage,
    "effects": EffectsPage,
    "playerBrowser": PlayerBrowserPage,
    "thumbnail": ThumbnailPage,
    "result": ResultPage,
    "board": BoardPage,
    "scoreboard": ScorePage,
    "settings": SettingsPage,
    "api": ApiPage,
    "companion": CompanionPage,
    "obs": ObsPage,
    "about": AboutPage,
    "assets": AssetsPage,
    "archive": ArchivePage,
    "plugins": PluginsPage,
    "telop": TelopPage,
};

export function panelPage(panel: string): React.ComponentType | undefined {
    // Own names only: "constructor" is not a panel.
    return Object.prototype.hasOwnProperty.call(PANELS, panel)
        ? PANELS[panel]
        : undefined;
}
