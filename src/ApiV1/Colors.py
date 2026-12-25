"""The features' colours and the tournament's."""

from ..core import ColorService
from ..core import StateSchema as schema
from .. import AutonaWebOperations as WebOps
from .Base import (
    ApiError, INVALID_ARGUMENT, _COLOR_RE, _color_rrggbb, _json_body,
    api_v1, current_revision, ok, write_op)


@api_v1.route("/colors/<feature>", methods=["PATCH"])
@write_op("colors.update")
def colors_update(feature):
    # {"theme": "#rrggbb", "accent": "#rrggbb"}, either or both: one
    # feature's own colours (ColorService.SetFeatureColor), which the
    # overlays read before the tournament's.
    if feature not in ColorService.FEATURES:
        raise ApiError(
            INVALID_ARGUMENT,
            f"unknown feature: {feature} (expected one of: "
            f"{', '.join(ColorService.FEATURES)})",
            400,
        )
    body = _json_body()
    kinds = (ColorService.KIND_THEME, ColorService.KIND_ACCENT)
    unknown = sorted(k for k in body if k not in kinds)
    if unknown:
        raise ApiError(
            INVALID_ARGUMENT, f"unknown color: {', '.join(unknown)}", 400)
    if not body:
        raise ApiError(INVALID_ARGUMENT, "theme or accent is required", 400)
    for kind, color in body.items():
        if not isinstance(color, str) or not _COLOR_RE.match(color):
            raise ApiError(
                INVALID_ARGUMENT, f"{kind} must be #RGB or #RRGGBB", 400)
    WebOps.set_feature_colors(
        feature, {kind: _color_rrggbb(color) for kind, color in body.items()})
    return ok(revision=current_revision())


@api_v1.route("/colors/tournament", methods=["PATCH"])
@write_op("colors.tournament")
def colors_tournament_update():
    # {"theme": "#rrggbb", "accent": "#rrggbb"}, either or both (#RGB too,
    # either case: kept as #rrggbb), or {"reset": true}: Autona's own pair
    # (the Qt card's "Autonaデフォルトカラーを設定する"). The tournament's
    # colours -- settings.json's general.*_color, published as
    # tournamentInfo.themeColor / accentColor -- and each clears the
    # feature overrides of its kind (ColorService.SetTournamentColor;
    # ADR-005 S4g). Answers the pair now. A static rule, so werkzeug
    # matches it ahead of /colors/<feature>.
    body = _json_body()
    kinds = (ColorService.KIND_THEME, ColorService.KIND_ACCENT)
    if "reset" in body:
        if body.get("reset") is not True or len(body) != 1:
            raise ApiError(
                INVALID_ARGUMENT, "reset must be true, and sent alone", 400)
        colors = {ColorService.KIND_THEME: schema.DEFAULT_THEME_COLOR,
                  ColorService.KIND_ACCENT: schema.DEFAULT_ACCENT_COLOR}
    else:
        unknown = sorted(k for k in body if k not in kinds)
        if unknown:
            raise ApiError(
                INVALID_ARGUMENT, f"unknown color: {', '.join(unknown)}",
                400)
        if not body:
            raise ApiError(
                INVALID_ARGUMENT, "theme, accent or reset is required", 400)
        for kind, color in body.items():
            if not isinstance(color, str) or not _COLOR_RE.match(color):
                raise ApiError(
                    INVALID_ARGUMENT, f"{kind} must be #RGB or #RRGGBB", 400)
        colors = {kind: _color_rrggbb(color) for kind, color in body.items()}
    WebOps.set_tournament_colors(colors)
    theme, accent = ColorService.GetTournamentColors()
    return ok(data={"theme": theme, "accent": accent},
              revision=current_revision())
