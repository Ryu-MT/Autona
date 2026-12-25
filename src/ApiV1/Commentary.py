"""The Commentary page (ADR-005 S4b): the casters and their roster."""

from ..core import CommentaryModel as comms
from ..core import CommentaryService
from .. import AutonaWebOperations as WebOps
from .Base import (
    ApiError, CONFLICT, INVALID_ARGUMENT, NOT_FOUND, _json_body,
    _require_confirm, api_handler, api_v1, current_revision, ok, write_op)


@api_v1.route("/commentary")
@api_handler
def get_commentary():
    return ok(data=WebOps.get_comms())


@api_v1.route("/commentary/options")
@api_handler
def get_commentary_options():
    # The role candidates and the icons the Commentary page offers (ADR-005
    # S4b), from core's constants. Not state, so no revision.
    return ok(data=WebOps.get_commentary_options())


# The writes the Commentary page asks core for, one route each:
# CommentaryService.SetField / Reorder / ApplyPlayerData. The line-up is
# not held, so each is published when it returns. Names and handles are
# personal data: logged by key only.
def _caster_slot(slot):
    if str(slot) not in comms.SLOTS:
        raise ApiError(
            INVALID_ARGUMENT, f"slot must be 1..{len(comms.SLOTS)}", 400)
    return str(slot)


@api_v1.route("/commentary/roster")
@api_handler
def get_commentary_roster():
    # Profiles can contain unpublished handles. Separate from public options.
    return ok(data=WebOps.get_commentary_roster())


@api_v1.route("/commentary/roster", methods=["PUT"])
@write_op("commentary.roster.save", log_keys_only=True, max_body=65536)
def commentary_roster_save():
    body = _json_body()
    try:
        rows = WebOps.save_caster_profile(body)
    except ValueError:
        raise ApiError(INVALID_ARGUMENT, "invalid caster profile", 400)
    if rows is None:
        raise ApiError(NOT_FOUND, "caster profile not found", 404)
    return ok(data=rows)


@api_v1.route("/commentary/roster:delete", methods=["POST"])
@write_op("commentary.roster.delete", log_keys_only=True)
def commentary_roster_delete():
    body = _json_body()
    _require_confirm(body)
    key = body.get("id")
    if not isinstance(key, str) or not key:
        raise ApiError(INVALID_ARGUMENT, "invalid caster id", 400)
    rows = WebOps.delete_caster_profile(key)
    if rows is None:
        raise ApiError(NOT_FOUND, "caster profile not found", 404)
    return ok(data=rows)


@api_v1.route("/commentary/<int:slot>", methods=["PATCH"])
@write_op("commentary.update", log_keys_only=True)
def commentary_update(slot):
    slot = _caster_slot(slot)
    body = _json_body()
    if not body:
        raise ApiError(
            INVALID_ARGUMENT, "at least one caster field is required", 400)
    # Validate every field before writing any, so a bad one changes nothing.
    fields = comms.DefaultSlot()
    unknown = sorted(k for k in body if k not in fields)
    if unknown:
        raise ApiError(
            INVALID_ARGUMENT, f"unknown caster field: {', '.join(unknown)}", 400)
    for key, value in body.items():
        if key == "display":
            if not isinstance(value, bool):
                raise ApiError(
                    INVALID_ARGUMENT, "display must be true or false", 400)
        elif not isinstance(value, str):
            raise ApiError(INVALID_ARGUMENT, f"{key} must be a string", 400)
        elif key == "icon" and value and value not in comms.ICONS:
            raise ApiError(
                INVALID_ARGUMENT,
                f"unknown icon: {value} (expected an empty string or one "
                f"of: {', '.join(comms.ICONS)})",
                400,
            )
    # Showing a caster past MAX_DISPLAY others is refused, as core does;
    # the other fields of the same request are not written either.
    if not WebOps.update_caster(slot, body):
        raise ApiError(
            CONFLICT,
            f"at most {comms.MAX_DISPLAY} casters can be shown at once", 409)
    return ok(revision=current_revision())


@api_v1.route("/commentary/reorder", methods=["POST"])
@write_op("commentary.reorder")
def commentary_reorder():
    # {"order": [...]}: for slot 1, 2, ... in turn, the slot whose caster
    # goes there -- every slot once (CommentaryService.Reorder).
    order = _json_body().get("order")
    if not isinstance(order, list) or any(
            isinstance(slot, bool) or not isinstance(slot, (str, int))
            for slot in order):
        raise ApiError(
            INVALID_ARGUMENT, "order must be a list of slot numbers", 400)
    order = [str(slot) for slot in order]
    if sorted(order) != sorted(comms.SLOTS):
        raise ApiError(
            INVALID_ARGUMENT,
            f"order must name every slot 1..{len(comms.SLOTS)} once", 400)
    WebOps.reorder_casters(order)
    return ok(revision=current_revision())


# The keys of a picked player that fill a caster (CommentaryService).
_CASTER_PLAYER_KEYS = [
    source for _field, source in CommentaryService.PLAYERDB_FIELD_MAP]


@api_v1.route("/commentary/<int:slot>/player", methods=["POST"])
@write_op("commentary.player", log_keys_only=True)
def commentary_player(slot):
    # A player picked from the player DB (the name completer): an object
    # shaped like the Socket.IO `playerdb` answer's players. Its gamerTag /
    # prefix / twitter / custom_textbox fill the caster's name / team /
    # twitter / note (censored); other keys are ignored, and role, icon and
    # display are left alone.
    slot = _caster_slot(slot)
    body = _json_body()
    for key in _CASTER_PLAYER_KEYS:
        if body.get(key) is not None and not isinstance(body[key], str):
            raise ApiError(INVALID_ARGUMENT, f"{key} must be a string", 400)
    if not any(isinstance(body.get(key), str) for key in _CASTER_PLAYER_KEYS):
        raise ApiError(
            INVALID_ARGUMENT,
            f"a player needs one of: {', '.join(_CASTER_PLAYER_KEYS)}", 400)
    WebOps.apply_caster_player(slot, body)
    return ok(revision=current_revision())
