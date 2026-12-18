// The outside address of the Help & Settings menu, for a page that cannot
// ask the desktop to open it (a browser, the headless app: no shell request,
// ADR-005 S-final SF-5a-3). The desktop's window asks by key (openExternal:
// "discord") and never names a URL; this is the same address as
// src/AutonaExternalLinks.py's (tests/test_app_shell.py and AppShell.test.js
// compare them).
export const DISCORD_URL = "https://discord.gg/yAFAmhaUqn";
