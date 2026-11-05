import json

from factory.cli import main
from factory.paths import WorkDir
from test_render import wd, write_recipe  # noqa: F401  (fixture)


def _seg(start, end, words):
    step = (end - start) / len(words)
    return {"start": start, "end": end, "text": " ".join(words),
            "words": [{"start": round(start + i * step, 2), "end": round(start + (i + 1) * step, 2),
                       "word": f" {w}", "prob": 0.9} for i, w in enumerate(words)]}


def test_words_prints_the_sentences_of_a_period_with_their_timestamps(mono_track_vod, tmp_path, capsys):
    # Agents read the transcript through this command: in the app, `jq` and `python -c` are denied.
    wd = WorkDir(mono_track_vod, root=tmp_path)
    segments = [_seg(1, 3, ["avant", "tout"]), _seg(10, 12, ["salut", "le", "chat"]), _seg(20, 22, ["après", "coup"])]
    wd.transcript.write_text(json.dumps({"segments": segments}), encoding="utf-8")
    assert main(["words", str(mono_track_vod), "9", "15"], work_root=tmp_path) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out == ["[10.00-12.00] 10.00:salut 10.67:le 11.33:chat"]


def test_words_keeps_a_sentence_that_straddles_the_period(mono_track_vod, tmp_path, capsys):
    wd = WorkDir(mono_track_vod, root=tmp_path)
    wd.transcript.write_text(json.dumps({"segments": [_seg(10, 12, ["salut", "le", "chat"])]}), encoding="utf-8")
    assert main(["words", str(mono_track_vod), "11", "15"], work_root=tmp_path) == 0
    assert capsys.readouterr().out.startswith("[10.00-12.00] 10.00:salut")


def test_subs_json_output(wd, tmp_path, capsys):
    write_recipe(wd)
    assert main(["subs", str(wd.vod), "1", "--json"], work_root=tmp_path / "work") == 0
    cues = json.loads(capsys.readouterr().out)["cues"]
    assert cues[0] == {"ats": [2.0], "text": "salut", "whisper": "salut", "state": "plain", "streamer": False,
                       "voice": "streamer"}
