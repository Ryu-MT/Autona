"""Pick the first sustained speech break after the last game of a set.

Part of the built-in vodsplit integration. Only an analysis that produced
sets runs this pass. Neither opening a job nor exporting it runs inference.
"""
import math

from . import ArchiveReview, ArchiveWorker

# Seconds measured from the end of the *last game*, not from vodsplit's
# already padded OUT. Listen beyond a candidate to verify the pause but
# leave only a short tail in the clip.
MIN_OUT = 5.0
MAX_OUT = 20.0
PAUSE = 1.2
# Shortly after the result, leave room for a breath between the initial
# reaction and the closing remark. Quiet syllables can extend the gap VAD
# sees on either side of an actual one-second breath.
EARLY_PAUSE = 1.8
TAIL = 0.25
NEXT_MARGIN = 0.25
FRAME = 512 / 16000  # Silero v6: 32 ms per frame


def _Detector():
    # Load only on the archive runner thread, once per analysis. No Qt,
    # model downloads, GPU or long-lived inference service.
    from pysilero_vad import SileroVoiceActivityDetector
    return SileroVoiceActivityDetector()


def _FirstPause(probabilities, limit):
    """Return the OUT in seconds from game end, or None if uncertain."""
    # Hysteresis avoids chattering around the speech threshold. Require a
    # sustained voice before trusting silence (music alone, a single pop).
    speaking = False
    voiced = 0
    heard = False
    quiet = None
    for index, probability in enumerate(probabilities):
        if not math.isfinite(probability):
            return None
        speaking = probability >= (0.35 if speaking else 0.55)
        if speaking:
            voiced += 1
            heard |= voiced * FRAME >= 0.16
            quiet = None
            continue
        voiced = 0
        if not heard:
            continue
        if quiet is None:
            quiet = index * FRAME
        # Never round a short initial pause up into another sentence.
        edge = max(quiet, MIN_OUT - TAIL)
        if edge + TAIL > limit:
            return None
        required = EARLY_PAUSE if edge < 8 else PAUSE
        if (index + 1) * FRAME - edge >= required:
            return edge + TAIL
    return None


def _GameEnd(row):
    spans = row.get("game_spans")
    if not isinstance(spans, list) or not spans:
        return None
    last = spans[-1]
    if not isinstance(last, list) or len(last) != 2:
        return None
    if not all(type(t) in (int, float) and math.isfinite(t) for t in last):
        return None
    if row["start"] <= last[0] < last[1] <= row["end"]:
        return last[1]
    return None


def _Windows(sets, review):
    """Eligible rows in time order. A previous manual review always wins."""
    rows = ArchiveReview.Rows(sets)
    kept = []
    for row in rows.values():
        entry = review["sets"].get(str(row["no"]), {})
        if not entry.get("removed"):
            kept.append((entry.get("start", row["start"]), row, entry))
    kept.sort(key=lambda item: item[0])
    duration = ArchiveReview.Duration(sets)
    for index, (_, row, entry) in enumerate(kept):
        if entry.get("confirmed") or "end" in entry or "start" in entry:
            continue
        game = _GameEnd(row)
        if game is None:
            continue
        stop = duration if duration is not None else math.inf
        if index + 1 < len(kept):
            stop = min(stop, kept[index + 1][0] - NEXT_MARGIN)
        limit = min(MAX_OUT, stop - game)
        if limit >= MIN_OUT:
            yield row, game, limit, min(MAX_OUT + PAUSE, stop - game)


def _Probabilities(detector, audio, stopped):
    detector.reset()
    size = detector.chunk_bytes()
    for offset in range(0, len(audio) - size + 1, size):
        if stopped():
            return
        yield detector(audio[offset:offset + size])


def Detect(path, sets, review, stopped, progress):
    """Return {set number: new OUT}. No audio or clear pause keeps the
    worker's estimate. One short mono excerpt in memory at a time.
    """
    windows = list(_Windows(sets, review))
    detector = None
    changes = {}
    for index, (row, game, limit, seconds) in enumerate(windows, 1):
        if stopped():
            break
        progress(index, len(windows))
        audio = ArchiveWorker.CommentaryAudio(path, game, seconds, stopped)
        if not audio or stopped():
            continue
        if detector is None:
            detector = _Detector()
        offset = _FirstPause(_Probabilities(detector, audio, stopped), limit)
        if offset is not None:
            end = round(game + offset, 2)
            if end != row["end"] and end <= game + limit:
                changes[str(row["no"])] = end
    return changes
