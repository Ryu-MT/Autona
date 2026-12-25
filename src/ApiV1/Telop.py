"""The telop page (core's TelopService): the texts, their look, and the YouTube
comments to pick one from (core's TelopComments)."""

from flask import request

from ..core import TelopComments as telopComments
from ..core import TelopService
from .. import AutonaWebOperations as WebOps
from .Base import (
    ApiError, CONFLICT, INVALID_ARGUMENT, KEY_UNSUPPORTED, NOT_FOUND,
    NOT_READY, _json_body, _require_confirm, api_handler, api_v1,
    current_revision, ok, write_op)


# The texts are what an operator typed, some not published yet: logged by key
# only.
@api_v1.route("/telop")
@api_handler
def get_telop():
    return ok(data=WebOps.get_telop(), revision=current_revision())


@api_v1.route("/telop/items", methods=["PUT"])
@write_op("telop.item.save", log_keys_only=True, max_body=65536)
def telop_item_save():
    try:
        items = WebOps.save_telop_item(_json_body())
    except ValueError:
        raise ApiError(INVALID_ARGUMENT, "invalid telop", 400)
    except TelopService.TooManyItems:
        raise ApiError(
            CONFLICT, f"at most {TelopService.MAX_ITEMS} telops can be saved",
            409)
    if items is None:
        raise ApiError(NOT_FOUND, "telop not found", 404)
    return ok(data=items, revision=current_revision())


@api_v1.route("/telop/items:delete", methods=["POST"])
@write_op("telop.item.delete", log_keys_only=True)
def telop_item_delete():
    body = _json_body()
    _require_confirm(body)
    key = body.get("id")
    if not isinstance(key, str) or not key:
        raise ApiError(INVALID_ARGUMENT, "invalid telop id", 400)
    items = WebOps.delete_telop_item(key)
    if items is None:
        raise ApiError(NOT_FOUND, "telop not found", 404)
    return ok(data=items, revision=current_revision())


@api_v1.route("/telop/items:reorder", methods=["POST"])
@write_op("telop.items.reorder", log_keys_only=True)
def telop_items_reorder():
    try:
        items = WebOps.reorder_telop_items(_json_body().get("order"))
    except ValueError:
        raise ApiError(
            INVALID_ARGUMENT, "order must name every telop id once", 400)
    return ok(data=items, revision=current_revision())


@api_v1.route("/telop/style", methods=["PATCH"])
@write_op("telop.style", log_keys_only=True)
def telop_style_update():
    body = _json_body()
    if not body:
        raise ApiError(
            INVALID_ARGUMENT, "at least one style field is required", 400)
    try:
        style = WebOps.update_telop_style(body)
    except ValueError:
        raise ApiError(INVALID_ARGUMENT, "invalid telop style", 400)
    return ok(data=style, revision=current_revision())


@api_v1.route("/telop:show", methods=["POST"])
@write_op("telop.show", log_keys_only=True, max_body=65536)
def telop_show():
    try:
        current = WebOps.show_telop(_json_body())
    except ValueError:
        raise ApiError(
            INVALID_ARGUMENT, "either id, or text (with subText / seconds), "
                              "is required", 400)
    if current is None:
        raise ApiError(NOT_FOUND, "telop not found", 404)
    return ok(data=current, revision=current_revision())


@api_v1.route("/telop:hide", methods=["POST"])
@write_op("telop.hide", log_keys_only=True)
def telop_hide():
    return ok(data=WebOps.hide_telop(), revision=current_revision())


# The YouTube comments (core's TelopComments): in memory only, so no
# revision; the lists have a version of their own. The viewers' words, the
# stream's URL and the API key are logged by key only.
@api_v1.route("/telop/comments")
@api_handler
def get_telop_comments():
    # ?version=<the last answer's>: without the lists while it is the same.
    return ok(data=WebOps.get_telop_comments(
        request.args.get("version", type=int)))


@api_v1.route("/telop/comments/key", methods=["PUT"])
@write_op("telop.comments.key.set", log_keys_only=True, max_body=65536)
def telop_comments_key_set():
    # {"key": "..."}: the operator's YouTube Data API key, encrypted for this
    # Windows user and never shown back (GET says whether one is saved).
    try:
        data = WebOps.set_telop_comments_key(_json_body().get("key"))
    except ValueError:
        raise ApiError(INVALID_ARGUMENT, "key must be an API key", 400)
    except telopComments.KeyUnsupported:
        raise ApiError(KEY_UNSUPPORTED,
                       "an API key can only be saved on Windows", 409)
    return ok(data=data)


@api_v1.route("/telop/comments/key", methods=["DELETE"])
@write_op("telop.comments.key.clear", log_keys_only=True)
def telop_comments_key_clear():
    return ok(data=WebOps.clear_telop_comments_key())


@api_v1.route("/telop/comments/settings", methods=["PATCH"])
@write_op("telop.comments.settings", log_keys_only=True)
def telop_comments_settings_update():
    body = _json_body()
    if not body:
        raise ApiError(INVALID_ARGUMENT, "at least one setting is required",
                       400)
    try:
        data = WebOps.update_telop_comments_settings(body)
    except ValueError:
        raise ApiError(INVALID_ARGUMENT, "invalid comment settings", 400)
    return ok(data=data)


@api_v1.route("/telop/comments:start", methods=["POST"])
@write_op("telop.comments.start", log_keys_only=True, max_body=65536)
def telop_comments_start():
    # Answers at once; whether the chat could be read is GET's status.
    try:
        data = WebOps.start_telop_comments(_json_body().get("url"))
    except ValueError:
        raise ApiError(INVALID_ARGUMENT, "url must be a YouTube stream's",
                       400)
    return ok(data=data)


@api_v1.route("/telop/comments:pause", methods=["POST"])
@write_op("telop.comments.pause", log_keys_only=True)
def telop_comments_pause():
    return ok(data=_telop_comments_reading(WebOps.pause_telop_comments))


@api_v1.route("/telop/comments:resume", methods=["POST"])
@write_op("telop.comments.resume", log_keys_only=True)
def telop_comments_resume():
    return ok(data=_telop_comments_reading(WebOps.resume_telop_comments))


def _telop_comments_reading(operation):
    try:
        return operation()
    except telopComments.NotReading:
        raise ApiError(NOT_READY, "no comments are being read", 409)


@api_v1.route("/telop/comments:stop", methods=["POST"])
@write_op("telop.comments.stop", log_keys_only=True)
def telop_comments_stop():
    return ok(data=WebOps.stop_telop_comments())


def _telop_comment_id(body):
    key = body.get("id")
    if not isinstance(key, str) or not key:
        raise ApiError(INVALID_ARGUMENT, "invalid comment id", 400)
    return key


@api_v1.route("/telop/comments:show", methods=["POST"])
@write_op("telop.comments.show", log_keys_only=True)
def telop_comments_show():
    body = _json_body()
    key = _telop_comment_id(body)
    withAuthor = body.get("withAuthor")
    if type(withAuthor) is not bool:
        raise ApiError(INVALID_ARGUMENT, "withAuthor must be true or false",
                       400)
    current = WebOps.show_telop_comment(key, withAuthor)
    if current is None:
        raise ApiError(NOT_FOUND, "comment not found", 404)
    return ok(data=current, revision=current_revision())


@api_v1.route("/telop/comments/candidates", methods=["POST"])
@write_op("telop.comments.candidate.add", log_keys_only=True)
def telop_candidate_add():
    try:
        data = WebOps.add_telop_candidate(_telop_comment_id(_json_body()))
    except telopComments.TooManyCandidates:
        raise ApiError(
            CONFLICT, f"at most {telopComments.MAX_CANDIDATES} candidates",
            409)
    if data is None:
        raise ApiError(NOT_FOUND, "comment not found", 404)
    return ok(data=data)


@api_v1.route("/telop/comments/candidates:delete", methods=["POST"])
@write_op("telop.comments.candidate.delete", log_keys_only=True)
def telop_candidate_delete():
    data = WebOps.delete_telop_candidate(_telop_comment_id(_json_body()))
    if data is None:
        raise ApiError(NOT_FOUND, "comment not found", 404)
    return ok(data=data)
