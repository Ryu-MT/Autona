"""The scoreboard Designer's routes (/api/designer/*): its projects, the Figma
plugin's pairing code, and the plugin's imports."""

import traceback

from flask import jsonify, request
from flask_cors import cross_origin
from loguru import logger
from werkzeug.exceptions import HTTPException

from ..core.SettingsManager import SettingsUnreadable
from ..AutonaDesignerService import (
    AutonaDesignerService,
    DesignerProjectError,
)


def register(app, WebServer):
    # ── Desktop Scoreboard Designer ────────────────────────────────
    # These endpoints are intentionally local-only and require the
    # short-lived token issued to AutonaDesignerWindow. The external Web
    # Scoreboard therefore cannot write files on the host machine.
    @app.get('/api/designer/projects')
    def designer_list_projects():
        WebServer._authorize_designer_request()
        return jsonify({"projects": AutonaDesignerService.list_projects()})

    @app.get('/api/designer/projects/<slug>')
    def designer_load_project(slug):
        WebServer._authorize_designer_request()
        try:
            return jsonify(AutonaDesignerService.load_project(slug))
        except FileNotFoundError as exc:
            return jsonify({"error": str(exc)}), 404
        except DesignerProjectError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.delete('/api/designer/projects/<slug>')
    def designer_delete_project(slug):
        WebServer._authorize_designer_request()
        try:
            return jsonify(AutonaDesignerService.delete_project(slug))
        except FileNotFoundError as exc:
            return jsonify({"error": str(exc)}), 404
        except DesignerProjectError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception:
            logger.error(traceback.format_exc())
            return jsonify({"error": "デザインの削除に失敗しました。"}), 500

    @app.post('/api/designer/projects')
    def designer_save_project():
        WebServer._authorize_designer_request()
        limit = 250 * 1024 * 1024
        request.max_content_length = limit
        if request.content_length is None:
            return jsonify({"error": "Content-Length が必要です。"}), 411
        if request.content_length > limit:
            return jsonify({"error": "保存データがサイズ上限を超えています。"}), 413
        try:
            payload = request.get_json(force=False, silent=False)
            result = AutonaDesignerService.save_project(payload)
            WebServer.socketio.emit("designer_project_saved", result)
            return jsonify(result)
        except DesignerProjectError as exc:
            return jsonify({"error": str(exc)}), 400
        except HTTPException as exc:
            # get_json() refuses a wrong Content-Type (415) or a broken body (400)
            logger.warning(f"Designer save: the body is not readable JSON ({exc.code})")
            return jsonify({"error": "保存データを JSON として読めません。"}), exc.code
        except Exception:
            logger.error(traceback.format_exc())
            return jsonify({"error": "デザインの保存に失敗しました。"}), 500

    # The Figma plugin's pairing code (AutonaDesignerService.
    # check_import_pairing). Shown and replaced only through the Designer
    # window's token, and never cached: it is a secret. 409 while
    # settings.json could not be read at launch and still cannot be opened:
    # the code is unknown, and none is issued (SettingsUnreadable).
    @app.get('/api/designer/pairing')
    def designer_pairing_code():
        WebServer._authorize_designer_request()
        try:
            code = AutonaDesignerService.pairing_code()
        except SettingsUnreadable:
            return WebServer._pairing_unknown()
        response = jsonify({"code": code})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post('/api/designer/pairing/regenerate')
    def designer_regenerate_pairing_code():
        WebServer._authorize_designer_request()
        try:
            code = AutonaDesignerService.regenerate_pairing_code()
        except SettingsUnreadable:
            return WebServer._pairing_unknown()
        response = jsonify({"code": code})
        response.headers["Cache-Control"] = "no-store"
        return response

    # The Figma plugin posts here from its own origin, so unlike the token
    # routes above this one answers CORS -- but only to the origins
    # AutonaDesignerService.is_import_origin_allowed() admits, and its
    # preflight admits the pairing-code header. The route's own
    # cross_origin() decides every response it returns (the app-wide
    # CORS(app) skips one it has evaluated), and it handles the preflight
    # itself so a refused page gets a 403 there too. Refusals are returned,
    # never abort()ed: an aborted request would bypass cross_origin() and
    # get CORS(app)'s allow-any-origin headers -- and the plugin could not
    # read a 401/429 without this route's CORS headers.
    @app.route('/api/designer/imports', methods=['POST', 'OPTIONS'])
    @cross_origin(
        origins=sorted(AutonaDesignerService.IMPORT_ORIGINS),
        methods=['POST'],
        allow_headers=['Content-Type', AutonaDesignerService.PAIRING_HEADER],
        automatic_options=False,
        always_send=False)
    def designer_receive_import():
        refusal = WebServer._authorize_designer_import_request()
        if refusal is not None:
            return refusal
        if request.method == 'OPTIONS':
            return app.make_default_options_response()
        limit = 70 * 1024 * 1024
        request.max_content_length = limit
        if request.content_length is None:
            return jsonify({"error": "Content-Length が必要です。"}), 411
        if request.content_length > limit:
            return jsonify({"error": "インポートデータがサイズ上限を超えています。"}), 413
        try:
            payload = request.get_json(force=False, silent=False)
            result = AutonaDesignerService.receive_import(payload)
            # Trusted rooms only: read-only LAN/OBS/preview sockets
            # must not see import metadata
            WebServer.socketio.emit("designer_import_received", result,
                                    to=WebServer._ws_trusted_rooms())
            return jsonify(result)
        except DesignerProjectError as exc:
            return jsonify({"error": str(exc)}), 400
        except HTTPException as exc:
            # get_json() refuses a wrong Content-Type (415) or a broken body (400)
            logger.warning(f"Designer import: the body is not readable JSON ({exc.code})")
            return jsonify({"error": "インポートデータを JSON として読めません。"}), exc.code
        except Exception:
            logger.error(traceback.format_exc())
            return jsonify({"error": "Figmaインポートの受信に失敗しました。"}), 500

    @app.get('/api/designer/imports/<import_id>')
    def designer_get_import(import_id):
        WebServer._authorize_designer_request()
        try:
            return jsonify(AutonaDesignerService.get_import(import_id))
        except FileNotFoundError as exc:
            return jsonify({"error": str(exc)}), 404
        except DesignerProjectError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.get('/api/designer/imports/latest')
    def designer_latest_import():
        WebServer._authorize_designer_request()
        try:
            return jsonify(AutonaDesignerService.latest_import())
        except FileNotFoundError as exc:
            return jsonify({"error": str(exc)}), 404
        except DesignerProjectError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception:
            logger.error(traceback.format_exc())
            return jsonify({"error": "Figmaインポートを読み込めませんでした。"}), 500
