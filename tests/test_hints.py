import numpy as np

from factory.chat import ChatMessage
from factory.hints import compute


def msg(t: float, body: str, user: str = "viewer") -> ChatMessage:
    return ChatMessage(id=f"{user}-{t}", t=t, user=user, display=user, color=None, badges=[],
                       fragments=[(body, None)], is_streamer=False)


def test_chat_laugh_hint():
    chat = [msg(100.0, "ahahahah"), msg(103.0, "mdr"), msg(500.0, "ok")]
    hs = compute(np.full(2000, -40.0), 0.5, chat, None)
    assert any(h.kind == "chat_laugh" and 95 <= h.t <= 110 for h in hs)
    assert not any(h.kind == "chat_laugh" and h.t > 400 for h in hs)


def test_chat_burst_hint():
    chat = [msg(float(t), "x") for t in range(0, 1000, 50)] + [msg(600 + i * 0.5, "x") for i in range(12)]
    hs = compute(np.full(2000, -40.0), 0.5, chat, None)
    bursts = [h for h in hs if h.kind == "chat_burst"]
    assert len(bursts) == 1 and 595 <= bursts[0].t <= 610


def test_loud_hint():
    db = np.full(2000, -40.0)
    db[400:404] = -5.0  # 200-202 s
    hs = compute(db, 0.5, None, None)
    loud = [h for h in hs if h.kind == "loud"]
    assert len(loud) == 1 and 199 <= loud[0].t <= 203


def test_no_voice_track_no_voice_solo():
    assert not any(h.kind == "voice_solo" for h in compute(np.full(2000, -20.0), 0.5, None, None))


def test_voice_solo_detected():
    mix = np.full(2000, -50.0)
    voice = np.full(2000, -70.0)
    mix[200:220] = voice[200:220] = -20.0  # 100-110 s: voice alone carries the mix
    mix[600:620] = -10.0                   # 300-310 s: voice + loud content
    voice[600:620] = -20.0
    solos = [h for h in compute(mix, 0.5, None, voice) if h.kind == "voice_solo"]
    assert len(solos) == 1 and 99 <= solos[0].t <= 111
