"""The addresses the desktop opens outside the app.

The Help & Settings menu's "Join the Discord community" opens one through
the shared view's shell request openExternal (ADR-005 S-final SF-5a-1;
AutonaShellOperations): by its key in EXTERNAL_LINKS -- the page names a key
and never a URL, so nothing else is opened that way.

Import side effects: none (pitfalls #1).
"""

DISCORD_URL = "https://discord.gg/yAFAmhaUqn"

# openExternal's targets (ADR-005 S-final SF-5a-1): key -> address. A shell
# request naming any other key is refused before it runs
# (AutonaWebPanelHost.ParseShellRequest).
EXTERNAL_LINKS = {
    "discord": DISCORD_URL,
}
