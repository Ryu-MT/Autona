// A browser tab launched by Autona's archive panel. Keep the grant with
// this history entry (also on reload), never in shared storage or a query.
let editor = "";

export function captureArchiveEditor(): void {
    if (window.location.pathname !== "/web/archive" || window.top !== window) {
        return;
    }
    const url = new URL(window.location.href);
    const fragment = new URLSearchParams(url.hash.slice(1));
    const grant = fragment.get("archive") ?? window.history.state?.archiveEditor;
    if (typeof grant === "string" && /^[a-zA-Z0-9_-]{43}$/.test(grant)) {
        editor = grant;
    }
    if (fragment.has("archive")) {
        url.hash = "";
        window.history.replaceState({...window.history.state, archiveEditor: editor},
                                    "", url.href);
    }
}

export function archiveEditorHeaders(path: string): Record<string, string> {
    return editor && path.startsWith("/api/v1/archive/")
        ? {"X-Autona-Archive": editor} : {};
}
