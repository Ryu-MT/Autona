// An image a React panel sends to /api/v1 (ADR-005 S4e's stream cards;
// shared with the tournament cards since S4g, both on the Setup page): a file the operator chose, read as
// a data URL and sent in a JSON body. The server checks, scales and saves
// it (core/ImageImport.py); the page only refuses what the server would
// refuse for its size, before reading it.

// The largest image the server takes (src/ApiV1/Images.py
// ORG_IMAGE_MAX_BYTES; tests/test_api_v1_stream.py holds the two equal): a
// larger one is refused here before it is sent.
export const IMAGE_UPLOAD_MAX_BYTES = 20 * 1024 * 1024;
export const IMAGE_UPLOAD_ACCEPT =
    "image/png,image/jpeg,image/bmp,.png,.jpg,.jpeg,.bmp";
// The tournament's icon / banner take WEBP too (core/ImageImport.py
// MEDIA_FORMATS: what Hivee serves); the other uploads do not.
export const MEDIA_UPLOAD_ACCEPT =
    `${IMAGE_UPLOAD_ACCEPT},image/webp,.webp`;

// An upload of up to 20 MB (27 MB of base64) over the LAN may take longer
// than a write. Not one of the page's queued writes: the page's other
// writes are not held behind it (S4e review).
export const UPLOAD_TIMEOUT_MS = 60000;

// Shared by the stream previews and the tournament icon picker.
export function orgImagePath(kind: "icon" | "thumbnail", version: number): string {
    return `/layout/stream_org_${kind}.png?v=${version}`;
}

export function readDataUrl(file: Blob): Promise<string> {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result));
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(file);
    });
}
