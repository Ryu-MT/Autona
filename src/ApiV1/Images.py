"""An image in a request body (base64 or a data: URL): the stream org's, the
tournament's and the thumbnail background's."""

import base64
import binascii

from .Base import ApiError, INVALID_ARGUMENT, PAYLOAD_TOO_LARGE


# The image upload (ADR-005 S4 論点 2): {"image": "data:<type>;base64,
# ..."}, the file as it is -- core scales it down (StreamService.
# ImportOrgAsset, TournamentMediaService.ImportMedia) and checks what it
# really is: the data URL's type is the browser's guess from the file name
# (application/octet-stream for one it does not know), so it is not looked
# at. Up to 20MB of image (the pages refuse a larger file before sending
# it: IMAGE_UPLOAD_MAX_BYTES in web/src/PanelShell/imageUpload.ts, pinned
# equal); the body is its base64 (4/3) and a little JSON around it, and a
# longer one is refused unparsed. The stream org's upload (S4e) and the
# tournament media's (S4g) share it.
ORG_IMAGE_MAX_BYTES = 20 * 1024 * 1024
_ORG_IMAGE_MAX_BASE64 = (ORG_IMAGE_MAX_BYTES + 2) // 3 * 4
_ORG_IMAGE_MAX_BODY = _ORG_IMAGE_MAX_BASE64 + 1024
_DATA_URL_PREFIX = "data:"
_DATA_URL_BASE64 = ";base64"


def _org_image_bytes(body):
    image = body.get("image")
    if not isinstance(image, str):
        raise ApiError(
            INVALID_ARGUMENT, "image must be a base64 data URL", 400)
    header, comma, payload = image.partition(",")
    if not comma or not header.startswith(_DATA_URL_PREFIX) \
            or not header.endswith(_DATA_URL_BASE64):
        raise ApiError(
            INVALID_ARGUMENT, "image must be a base64 data URL", 400)
    if len(payload) > _ORG_IMAGE_MAX_BASE64:
        raise ApiError(
            PAYLOAD_TOO_LARGE,
            f"the image is over {ORG_IMAGE_MAX_BYTES} bytes", 413)
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise ApiError(INVALID_ARGUMENT, "image is not valid base64", 400)
    if not data:
        raise ApiError(INVALID_ARGUMENT, "image is empty", 400)
    if len(data) > ORG_IMAGE_MAX_BYTES:
        raise ApiError(
            PAYLOAD_TOO_LARGE,
            f"the image is over {ORG_IMAGE_MAX_BYTES} bytes", 413)
    return data
