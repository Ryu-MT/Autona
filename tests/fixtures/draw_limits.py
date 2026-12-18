"""The time the drawing scripts' renders get (tests/test_render_platform.py).

Those scripts check what is drawn, not how fast. The app's own limits (10 s a
stage, 6 s for the drawing to reach the view) are for somebody waiting at a
desk: with every CPU busy under the parallel test runner a right picture was
given up as "the render timed out", or taken before its frame mark was seen.
What the limits themselves do is tests/test_thumbnail_render.py's.
"""
import os

# One render, start to end, as a script waits for it.
WAIT_SECS = 180


def allow(renderer):
    """Before one is made: the first page is loaded at construction. Not on
    Qt's offscreen platform, where the mark may never show: the whole wait
    would be waited out."""
    renderer.STAGE_TIMEOUT_MS = 60000
    if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
        renderer.FRAME_WAIT_MS = 45000
