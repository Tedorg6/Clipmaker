"""Clean language (brief section 6.5): swear words found from the word list, muted or bleeped in the sound of a
real render, starred in the burned-in captions and the .srt, per clip or from the settings."""

import json
import subprocess

import numpy as np
import pytest

from backend.models import CropPlan, Word
from backend.pipeline import clean, probe, render
from backend.services import ffmpeg
from backend.timeline import compiler, upgrade
from backend.timeline.document import CleanChoice
from tests.fixtures import make_transcript, make_video


def _doc(source_out=12.0, clean_choice=None):
    d = {
        "schemaVersion": 2, "canvas": {"width": 360, "height": 640, "fps": 30},
        "assets": {"src": {"kind": "video", "source": "project"}},
        "tracks": [{"id": "t-main", "kind": "video", "main": True,
                    "items": [{"id": "v1", "assetId": "src", "start": 0, "sourceIn": 2, "sourceOut": source_out}]},
                   {"id": "t-capt", "kind": "captions"}],
    }
    if clean_choice:
        d["clean"] = clean_choice
    return upgrade.load(d)


def _transcript(swear_at: int):
    t = make_transcript(20)
    words = list(t.words)
    words[swear_at] = Word(text="fucking", start=words[swear_at].start, end=words[swear_at].end, prob=0.9)
    return t.model_copy(update={"words": words})


def test_the_word_list_matches_whole_words_and_endings():
    is_swear = clean.matcher(["fuck*", "damn", "crap"])
    assert is_swear("Fucking!") and is_swear("fuck,") and is_swear("DAMN.")
    assert not is_swear("damned") and not is_swear("scrap") and not is_swear("crappy")
    assert clean.star("fucking!") == "f******!" and clean.star("Damn.") == "D***."
    assert clean.tidy_words([" Damn ", "damn", "F*CK*", "", "shit*"]) == ["damn", "fck*", "shit*"]


def test_a_clip_can_choose_for_itself_or_follow_the_settings():
    s = clean.CleanSettings(downloads=CleanChoice(audio="mute"),
                            platforms=clean.Platforms(tiktok=CleanChoice(audio="bleep", stars=True)))
    assert clean.choice_for(_doc(), None, s).audio == "mute"
    assert clean.choice_for(_doc(), "tiktok", s) == CleanChoice(audio="bleep", stars=True)
    own = _doc(clean_choice={"audio": "leave", "stars": True})
    assert clean.choice_for(own, "tiktok", s) == CleanChoice(audio="leave", stars=True)


def test_swear_words_are_found_on_the_clip_timeline_and_starred():
    t = _transcript(8)
    w = t.words[8]
    doc = _doc()
    hits = clean.found(doc, t, ["fuck*"])
    assert [(i, a, b) for i, a, b, _ in hits] == [(8, pytest.approx(w.start - 2, abs=1e-3), pytest.approx(w.end - 2, abs=1e-3))]
    cut = clean.spans(hits, doc.duration)
    assert cut == [(pytest.approx(w.start - 2 - clean.PAD, abs=1e-3), pytest.approx(w.end - 2 + clean.PAD, abs=1e-3))]
    starred = clean.starred(doc, t, hits)
    assert starred.captions().word_edits == {"8": "f******"}
    assert doc.captions().word_edits == {}  # the edit itself is untouched


def _pcm(path, start, length):
    t = ffmpeg.tools()
    r = subprocess.run([t.ffmpeg, "-v", "error", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(path), "-ac", "1",
                        "-ar", "48000", "-f", "f32le", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, dtype=np.float32)


def _peak_hz(x):
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return float(np.fft.rfftfreq(len(x), 1 / 48000)[int(np.argmax(spec))])


@pytest.mark.slow
@pytest.mark.parametrize("mode", ["mute", "bleep"])
def test_a_real_render_mutes_or_bleeps_the_word_and_stars_the_captions(tmp_path, mode):
    src = make_video(tmp_path / "talk.mp4", duration=20, size="640x360")
    media = probe.probe(src)
    t = _transcript(8)
    w = t.words[8]
    doc = _doc()
    from backend.pipeline.framing import crop_size

    cw, ch = crop_size(media.width, media.height, 360, 640)
    ctx = compiler.Context(files={"src": src}, media={"src": media},
                           plans={"v1": CropPlan(src_w=media.width, src_h=media.height, crop_w=cw, crop_h=ch)}, transcript=t,
                           **compiler.ffmpeg_facts(ffmpeg.tools().version), tonemap=probe.tonemap_filter(),
                           clean=CleanChoice(audio=mode, stars=True), clean_words=("fuck*",))
    (tmp_path / "work").mkdir()
    out = render.render_timeline(doc, ctx, tmp_path / "work", encoder=["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30"])
    a, b = w.start - 2, w.end - 2
    inside = _pcm(out, a + 0.02, (b - a) - 0.04)
    outside = _pcm(out, b + 0.5, 0.4)
    assert _peak_hz(outside) == pytest.approx(220, abs=8)  # the video's own tone, untouched
    if mode == "mute":
        assert float(np.sqrt(np.mean(inside ** 2))) < 1e-3
    else:
        assert _peak_hz(inside) == pytest.approx(clean.BLEEP_HZ, abs=15)
    ass = (tmp_path / "work" / "captions.ass").read_text()
    assert "F******" in ass.upper() and "FUCKING" not in ass.upper()


def test_the_settings_and_the_editor_list(client, tmp_path):
    r = client.put("/api/clean-language", json={"words": ["Damn", "damn", "heck*"], "downloads": {"audio": "bleep", "stars": True},
                                                "platforms": {"tiktok": {"audio": "mute", "stars": False}}})
    assert r.status_code == 200
    body = r.json()
    assert body["words"] == ["damn", "heck*"] and body["downloads"] == {"audio": "bleep", "stars": True}
    assert body["platforms"]["youtube"] == {"audio": "leave", "stars": False}
    assert client.post("/api/clean-language/reset-words").json()["words"] == clean.DEFAULT_WORDS
    assert client.get("/api/settings").status_code == 200


def test_the_editor_sees_swear_words_and_starred_captions(client, tmp_path, monkeypatch):
    import backend.api.timeline as tl_api
    from backend import db

    db.migrate()
    t = _transcript(8)
    doc = _doc()
    monkeypatch.setattr("backend.pipeline.runner.load_transcript", lambda pdir: t)
    monkeypatch.setattr(tl_api, "get_clip_row", lambda conn, cid: {"project_id": 1})
    monkeypatch.setattr(tl_api, "get_project_row", lambda conn, pid: {"id": 1, "folder": "p1", "title": "x"})
    monkeypatch.setattr("backend.services.storage.project_dir", lambda p: tmp_path)
    client.put("/api/clean-language", json={"words": ["fuck*"], "downloads": {"audio": "bleep", "stars": True}})
    body = {"document": json.loads(doc.model_dump_json(by_alias=True))}
    r = client.post("/api/clips/1/timeline-swears", json=body).json()
    assert r["audio"] == "bleep" and r["stars"] and not r["own"]
    assert [x[2] for x in r["words"]] == ["fucking"] and len(r["spans"]) == 1
    lay = client.post("/api/clips/1/timeline-captions", json=body).json()
    shown = " ".join(lay["texts"].values()).lower()
    assert "f******" in shown and "fucking" not in shown
    body["document"]["clean"] = {"audio": "leave", "stars": False}
    r = client.post("/api/clips/1/timeline-swears", json=body).json()
    assert r["audio"] == "leave" and r["own"]
    lay = client.post("/api/clips/1/timeline-captions", json=body).json()
    assert "fucking" in " ".join(lay["texts"].values()).lower()
