"""The built-in archive plugin's automatic OUT pass."""
import sys

import pytest

from src.core import ArchiveCommentary as commentary
from src.core import ArchiveWorker

FRAME = commentary.FRAME


def _speech(*periods):
    return [0.9 if any(begin <= i * FRAME < end for begin, end in periods) else 0.02
            for i in range(665)]


def test_first_sentence_break_keeps_the_tail_but_not_later_commentary():
    levels = _speech((0, 6), (7, 11), (14, 18))
    # A breath at 6 s; the sentence ends at 11 s. The 1.2 s of lookahead
    # confirms the break without putting that whole wait in the export.
    assert commentary._FirstPause(levels, 20) == pytest.approx(11.25, abs=FRAME)
    assert commentary._FirstPause(levels[:370], 20) is None
    # A quiet ending and restart can make a breath look like 1.6 s.
    levels = _speech((0.3, 5.7), (7.3, 11), (12.5, 18))
    assert commentary._FirstPause(levels, 20) == pytest.approx(11.25, abs=FRAME)


def test_keep_playing_if_the_comment_is_not_over_at_the_workers_padded_out():
    assert commentary._FirstPause(_speech((1, 17)), 20) == pytest.approx(17.25, abs=FRAME)
    assert commentary._FirstPause(_speech((1, 21)), 20) is None
    assert commentary._FirstPause(_speech((1, 17)), 16) is None


def test_minimum_tail_never_lands_in_the_next_sentence():
    assert commentary._FirstPause(_speech((0, 2)), 20) == 5
    assert commentary._FirstPause(_speech((0, 2), (4.9, 8)), 20) == pytest.approx(
        8.25, abs=FRAME)


@pytest.mark.parametrize("levels", [[], [0.01] * 500, [0.9] * 500, _speech((4, 4.1))])
def test_no_decision_from_silence_continuous_speech_or_a_single_spike(levels):
    assert commentary._FirstPause(levels, 20) is None


def test_search_respects_the_next_reviewed_in_removed_sets_and_video_end():
    row = {"no": 1, "start": 10, "end": 115, "game_spans": [[20, 45], [58, 100]]}
    other = {"no": 2, "start": 114, "end": 250, "game_spans": [[126, 235]]}
    sets = {"duration": 118, "sets": [other, row]}
    review = {"sets": {"2": {"start": 110}}}
    assert list(commentary._Windows(sets, review)) == [(row, 100, 9.75, 9.75)]
    review["sets"]["2"] = {"removed": True}
    assert list(commentary._Windows(sets, review)) == [(row, 100, 18, 18)]
    review["sets"]["1"] = {"confirmed": True}
    assert not list(commentary._Windows(sets, review))


@pytest.mark.parametrize("spans", [None, [], [0], [[1]], [[3, 1]], [[0, 1000]],
                                   [[10, "bad"]], [[10, float("nan")]]])
def test_do_not_guess_game_end_for_legacy_or_invalid_rows(spans):
    row = {"no": 1, "start": 10, "end": 115, "game_spans": spans}
    assert not list(commentary._Windows({"sets": [row]}, {"sets": {}}))


def test_decoder_seeks_locally_reads_only_audio_and_stops_promptly(monkeypatch, tmp_path):
    monkeypatch.setattr(ArchiveWorker, "WorkerDir", lambda: str(tmp_path))
    (tmp_path / "ffmpeg").mkdir()
    exe = tmp_path / "ffmpeg" / "ffmpeg.exe"
    exe.touch()
    calls = []

    class Decoder:
        def __init__(self, args, **kwargs):
            calls.append(args)
            self.killed = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            assert self.killed

        def communicate(self, timeout=None):
            if not self.killed:
                raise ArchiveWorker.subprocess.TimeoutExpired("ffmpeg", timeout)

        def kill(self):
            self.killed = True

    monkeypatch.setattr(ArchiveWorker.subprocess, "Popen", Decoder)
    assert ArchiveWorker.CommentaryAudio("bad.m3u8", 555, 20, lambda: False) == b""
    assert ArchiveWorker.CommentaryAudio("a.mp4", 555, 60, lambda: False) == b""
    cancel = iter([False, False, True])
    assert ArchiveWorker.CommentaryAudio("a.mp4", 555, 20, lambda: next(cancel)) == b""
    assert len(calls) == 1
    args = calls[0]
    assert args[0] == str(exe)
    assert args.index("-ss") < args.index("-i")
    assert args[args.index("-protocol_whitelist") + 1] == "file"
    assert args[args.index("-ss") + 1] == "555.000"
    assert args[args.index("-t") + 1] == "20.000"
    assert "-vn" in args and "0:a:0" in args and "s16le" in args and "16000" in args


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows plugin")
def test_packaged_detector_accepts_worker_pcm_and_resets_between_sets():
    model = commentary._Detector()
    assert model.chunk_bytes() == 1024
    for _ in range(2):
        levels = list(commentary._Probabilities(model, bytes(1024 * 12 + 10), lambda: False))
        assert len(levels) == 12
        assert max(levels) < 0.35
