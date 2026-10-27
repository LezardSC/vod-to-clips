import numpy as np

from factory.chat import ChatMessage
from factory.hints import Hint
from factory.timeline import fmt, write_chunks
from factory.transcript import Segment, Word


def segs(minutes: int) -> list[Segment]:
    out = []
    for t in range(0, minutes * 60, 20):
        out.append(Segment(t, t + 5, f"phrase {t}", [Word(t, t + 1, " phrase", 0.9)]))
    return out


def test_fmt():
    assert fmt(3725.4) == "01:02:05"


def test_chunks_overlap_and_cover(tmp_path):
    loud = np.full(45 * 60 * 2, -30.0)
    paths = write_chunks(tmp_path, segs(45), loud, 0.5, [], [])
    assert len(paths) == 3
    assert "00:19:00" in paths[1].read_text(encoding="utf-8").splitlines()[0]
    assert "phrase 1160" in paths[0].read_text(encoding="utf-8")  # 00:19:20 lies in chunk 1 ...
    assert "phrase 1160" in paths[1].read_text(encoding="utf-8")  # ... and in the overlap of chunk 2


def test_chunk_contains_chat_and_hints(tmp_path):
    chat = [ChatMessage("a", 65.0, "pixelfan42", "PixelFan42", None, [], [("ahahaha", None)], False),
            ChatMessage("b", 70.0, "demostreamer", "DemoStreamer", None, [], [("merci", None)], True)]
    text = write_chunks(tmp_path, segs(5), np.full(600, -30.0), 0.5, chat,
                        [Hint(66.0, "chat_laugh", 1.0)])[0].read_text(encoding="utf-8")
    assert "[00:01:05] PixelFan42: ahahaha" in text
    assert "(streamer) DemoStreamer: merci" in text
    assert "hints: chat_laugh" in text
