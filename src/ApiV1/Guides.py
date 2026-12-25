"""The guides (ADR-005 S-final SF-3a): the API catalogue, the connection, the
access token, and the desktop's own session."""

from .. import AutonaWebOperations as WebOps
from .Base import (
    ApiError, NOT_READY, _json_body, _no_store, _require_confirm,
    api_handler, api_v1, ok, write_op)


# What the API / Companion / OBS guide pages read (SF-4a-2: /web/api,
# /web/companion, /web/obs; the Qt windows read it for themselves until
# then). The connection is WebAccess.THIS_PC: refused (403, token or not)
# to anything but a request from this PC that passes without a token -- it
# names this PC's folders. The access token is WebAccess.SHELL (SF-4a-1): a
# page of this origin (any layout/ page, in OBS or a browser) passes as this
# PC's own request too, so it also takes the secret the shell adds to the
# shared view's own fetches.


@api_v1.route("/api-catalog")
@api_handler
def get_api_catalog():
    # {"endpoints": [{id, method, path, example, description, body,
    # destructive, logged, confirm}], "errorCodes": [{code, status,
    # description}]}: the API page's reference (core's ApiCatalog). `id` is
    # the row's route (its Flask endpoint name, stable: what a page keys its
    # translations by); `description` the English text (the page's fallback).
    # Nothing but /api/v1's own routes, so READ.
    return ok(data=WebOps.get_api_catalog())


@api_v1.route("/connection")
@api_handler
def get_connection():
    # {"port", "lan", "lanAtRestart", "baseUrl", "localBaseUrl", "outDir",
    # "pathSeparator"}: what the guide pages show of the server and its
    # files (AutonaWebOperations.get_connection). THIS_PC: out/'s absolute
    # path names this PC's folders.
    return _no_store(ok(data=WebOps.get_connection()))


@api_v1.route("/access-token")
@api_handler
def get_access_token():
    # {"token", "available"}: the token another computer's requests carry
    # (WebAccess.Token(); "" and available false when there is none to use
    # -- settings.json unread, or a malformed one). SHELL: only the shared
    # view's own fetches, never a LAN device, never with the token.
    token = WebOps.get_access_token()
    return _no_store(ok(data={"token": token, "available": bool(token)}))


@api_v1.route("/access-token:regenerate", methods=["POST"])
@write_op("access-token.regenerate", log_keys_only=True)
def access_token_regenerate():
    # {"confirm": true}: replace the token (WebAccess.RegenerateToken); the
    # old one stops working at once, a Socket.IO connection it let in at its
    # next event. 409 NOT_READY when none was issued (settings.json still
    # cannot be opened): the old one is still the one. The op log keeps the
    # body's keys only, and the answer is not cached.
    _require_confirm(_json_body())
    token, issued = WebOps.regenerate_access_token()
    if not issued:
        raise ApiError(
            NOT_READY,
            "settings.json could not be read: no new token was issued", 409)
    return _no_store(ok(data={"token": token, "available": bool(token)}))


@api_v1.route("/shell-session")
@api_handler
def get_shell_session():
    # {"ticket"}: what the shared view's page puts in a shell request (its
    # window.open of /web/shell-request in a click; ADR-005 S-final SF-5a-1;
    # AutonaWebPanelHost.ParseShellRequest compares it). SHELL: only the
    # shared view's own fetches -- never a LAN device, never with the token,
    # never the headless app. Not cached, and not in core's ApiCatalog: it is
    # not for a person to call.
    return _no_store(ok(data={"ticket": WebOps.get_shell_session()}))
