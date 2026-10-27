import os
from pathlib import Path

import pytest

from factory.media import ffmpeg

FIXTURES = Path(__file__).parent / "fixtures"
# Real stream captures (faces, viewer names) stay out of the public repo, in the private fixtures repo.
PRIVATE_FIXTURES = Path(os.environ.get("VOD_TO_CLIPS_FIXTURES")
                        or Path(__file__).resolve().parents[2] / "vod-to-clips-fixtures")
needs_private_fixtures = pytest.mark.skipif(
    not (PRIVATE_FIXTURES / "frames").is_dir(),
    reason="real stream captures live in the private vod-to-clips-fixtures repo "
           "(clone it next to the project or set VOD_TO_CLIPS_FIXTURES)")


def moment_dict(i: int = 1, start: float = 10.0, end: float = 40.0, **kw) -> dict:
    """A moment as written to moments.json (dict form, validated by factory.schemas.Moment)."""
    base = dict(id=i, start=start, end=end, type="big_reaction", summary=f"moment {i}", hook="hook",
                excerpt="...", reason="test", speakers=[])
    base.update(kw)
    return base


def recipe_dict(**kw) -> dict:
    """A recipe as written to recipes/<id>.json (dict form, validated by factory.schemas.Recipe)."""
    base = dict(moment_id=1, spans=[{"start": 0, "end": 30}], hook="h", post_title="t", post_description="d")
    base.update(kw)
    return base


@pytest.fixture(scope="session")
def mono_track_vod(tmp_path_factory) -> Path:
    """20 s test video, one audio stream: quiet sine with a loud burst at 10-12 s."""
    out = tmp_path_factory.mktemp("media") / "2026-10-20_mono.mp4"
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=20",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=20:sample_rate=48000",
        "-filter_complex", "[1]volume='if(between(t,10,12),0.5,0.0316)':eval=frame[a]",
        "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(out),
    )
    return out


@pytest.fixture(scope="session")
def two_track_vod(tmp_path_factory) -> Path:
    """20 s test video, a:0 = mix (sine), a:1 = voice-like noise only between 3 and 8 s."""
    out = tmp_path_factory.mktemp("media") / "2026-10-20_two.mp4"
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=20",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=20:sample_rate=48000",
        "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=20:sample_rate=48000:amplitude=0.3",
        "-filter_complex", "[2]volume='if(between(t,3,8),1,0)':eval=frame[v]",
        "-map", "0:v", "-map", "1:a", "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
        "-shortest", str(out),
    )
    return out
