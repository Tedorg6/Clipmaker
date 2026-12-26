"""Sound: when people talk, the ducking envelope (shared with the preview), voice clean-up, the built-in sounds
and beat finding."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest

from backend.models import Transcript, Word
from backend.services import beats, sounds
from backend.timeline import audio, upgrade
from tests.fixtures import drum_loop, make_song
from tests.test_timeline_api import clip_id  # noqa: F401  (fixture)

GOLDEN = Path(__file__).parent / "golden"
WORDS = "so the thing nobody tells you about cooking at home is that the sauce matters more than the meat".split()
# Two sentences: 0.4 s a word, with a 2 s pause after "home".
TRANSCRIPT = Transcript(language="en", words=[
    Word(text=w, start=10 + i * 0.4 + (2.0 if i >= 10 else 0), end=10 + i * 0.4 + 0.3 + (2.0 if i >= 10 else 0))
    for i, w in enumerate(WORDS)])


def doc(**extra):
    raw = {
        "schemaVersion": 2, "canvas": {"width": 1080, "height": 1920, "fps": 30},
        "assets": {"src": {"kind": "video", "source": "project"}, "song": {"kind": "audio", "source": "library", "libraryId": 1}},
        "tracks": [
            {"id": "t-main", "kind": "video", "main": True, "items": [
                {"id": "v1", "assetId": "src", "start": 0, "sourceIn": 10, "sourceOut": 14},
                {"id": "v2", "assetId": "src", "start": 4, "sourceIn": 16, "sourceOut": 21, "speed": 2.0}]},
            {"id": "t-music", "kind": "audio", "items": [
                {"id": "m1", "assetId": "song", "start": 0, "sourceIn": 0, "sourceOut": 30, "duck": {"enabled": True, "amountDb": -12}}]},
        ],
    }
    for k, v in extra.items():
        raw[k] = v
    return upgrade.load(raw)


def test_speech_follows_the_pieces_and_skips_muted_ones():
    d = doc()
    segs = audio.speech_segments(d, TRANSCRIPT)
    # Piece 1 plays source 10-14: words 0-9 (10.0 to 13.9). Piece 2 plays source 16-21 at double speed from 4 s:
    # words 10-18 (16.0 to 19.5 in the source) land at 4.0 to 5.75 on the timeline. The gap between is 0.1 s.
    assert segs == [(0.0, 5.75)]
    raw = upgrade.dump(d)
    raw["tracks"][0]["items"][1]["muted"] = True
    assert audio.speech_segments(upgrade.load(raw), TRANSCRIPT) == [(0.0, 3.9)]
    raw["tracks"][0]["muted"] = True
    assert audio.speech_segments(upgrade.load(raw), TRANSCRIPT) == []
    # A piece's sound moved to its own track (Detach audio) still counts, where it now plays.
    raw["tracks"].append({"id": "t-voice", "kind": "audio", "role": "voice", "items": [
        {"id": "a1", "assetId": "src", "start": 8, "sourceIn": 10, "sourceOut": 12}]})
    assert audio.speech_segments(upgrade.load(raw), TRANSCRIPT) == [(8.0, 9.9)]


def test_merge_closes_short_pauses_only():
    assert audio.merge([(5, 6), (0, 1), (1.5, 2), (2.7, 3)]) == [(0.0, 2.0), (2.7, 3.0), (5.0, 6.0)]
    assert audio.merge([(0, 1), (0.5, 0.8)]) == [(0.0, 1.0)]
    assert audio.merge([(1, 1)]) == []


def test_duck_envelope_and_its_export_step():
    segs = [(2.0, 4.0), (6.0, 6.5)]
    assert audio.duck_weight(0.0, segs) == 0
    assert audio.duck_weight(2.0 - audio.ATTACK / 2, segs) == pytest.approx(0.5)
    assert audio.duck_weight(3.0, segs) == 1
    assert audio.duck_weight(4.0 + audio.RELEASE / 2, segs) == pytest.approx(0.5)
    assert audio.duck_weight(5.0, segs) == 0
    assert audio.duck_gain(3.0, segs, -12) == pytest.approx(10 ** (-12 / 20))
    assert audio.duck_gain(9.0, segs, -12) == 1
    step = audio.duck_filter(segs, -12, 0, 30)
    assert step.startswith("asetnsamples=n=256:p=0,volume='pow(10,-12.000*(max(min(clip((t-1.7500)/0.25,0,1)")
    assert step.endswith(")/20)':eval=frame")
    assert audio.duck_filter(segs, -12, 7.5, 9) is None  # no speech near this sound
    assert audio.duck_filter(segs, 0, 0, 30) is None
    # The expression gives the same numbers as duck_gain (ffmpeg's clip/min/max read the same way).
    expr = step.split("volume='")[1].split("':eval")[0]
    for t in (1.6, 1.9, 2.5, 4.1, 4.4, 5.8, 6.2, 7.2):
        py = expr.replace("pow", "_pow").replace("clip", "_clip")
        got = eval(py, {"_pow": pow, "_clip": lambda x, a, b: min(max(x, a), b), "min": min, "max": max, "t": t})
        assert got == pytest.approx(audio.duck_gain(t, segs, -12), abs=1e-9)


def test_shared_cases_for_the_preview():
    """Written for audio.test.ts: the preview's copy of the envelope must give the same numbers."""
    cases = []
    for segs, amount in (([(2.0, 4.0), (6.0, 6.5)], -12.0), ([(0.0, 0.3)], -30.0), ([(1.0, 1.2), (1.9, 2.0)], -6.0)):
        times = [round(x, 3) for x in np.arange(0, 8, 0.137)]
        cases.append({"segments": [list(s) for s in segs], "amountDb": amount, "times": times,
                      "weights": [round(audio.duck_weight(t, segs), 6) for t in times],
                      "gains": [round(audio.duck_gain(t, segs, amount), 6) for t in times]})
    merges = [{"spans": [[0, 1], [1.5, 2], [2.7, 3], [5, 6]], "merged": [list(s) for s in audio.merge([(0, 1), (1.5, 2), (2.7, 3), (5, 6)])]}]
    out = {"attack": audio.ATTACK, "release": audio.RELEASE, "mergeGap": audio.MERGE_GAP, "envelopes": cases, "merges": merges,
           "clean": {str(c): audio.clean_preview(c) for c in (0.0, 0.5, 1.0)}}
    path = GOLDEN / "audio_cases.json"
    text = json.dumps(out, indent=1) + "\n"
    if os.environ.get("UPDATE_GOLDEN") or not path.exists():
        path.write_text(text, encoding="utf-8")
    assert path.read_text(encoding="utf-8") == text, "run with UPDATE_GOLDEN=1 and check audio.test.ts"


def test_clean_voice_steps():
    assert audio.clean_steps(0) == []
    half = audio.clean_steps(0.5, -38.5)
    assert half[0] == "highpass=f=80:poles=2"
    assert half[1] == "afftdn=nr=15.0:nf=-38.5"
    assert half[2].startswith("acompressor=threshold=0.1:ratio=2.75:")
    assert audio.clean_steps(3.0) == audio.clean_steps(1.0)
    # The background's level: the quietest tenth, leaving out digital silence; within what afftdn takes.
    assert audio.noise_floor([-90.0] * 50 + [-42.0] * 15 + [-20.0] * 85) == -42.0
    assert audio.noise_floor([-90.0] * 500) == audio.NOISE_FLOOR
    assert audio.noise_floor([-10.0] * 100) == -20.0


def test_clean_voice_takes_away_rumble_and_hiss_but_not_words():
    """Through ffmpeg: a made-up voice (loud and quiet words) over mains hum and hiss."""
    import subprocess

    from backend.services import ffmpeg

    R, n = 48000, 6 * 48000
    t = np.arange(n) / R
    env = np.zeros(n)
    for a, b, g in ((0.3, 1.2, 1.0), (1.5, 2.0, 0.25), (2.6, 3.8, 0.8), (4.2, 5.5, 0.3)):
        env[int(a * R):int(b * R)] = g
    voice = sum(np.sin(2 * np.pi * f * t) / (k + 1) for k, f in enumerate((180, 360, 540, 720, 900))) * env * 0.3
    x = (voice + 0.05 * np.sin(2 * np.pi * 50 * t) + 0.03 * np.random.default_rng(0).standard_normal(n)).astype("<f4")
    blocks = x[: n // 2400 * 2400].reshape(-1, 2400).astype(float)
    floor = audio.noise_floor((20 * np.log10(np.sqrt((blocks ** 2).mean(axis=1)))).tolist())

    def run(steps):
        out = subprocess.run([ffmpeg.tools().ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "f32le", "-ar", str(R), "-ac", "1", "-i", "-",
                              "-af", ",".join(steps), "-f", "f32le", "-"], input=x.tobytes(), capture_output=True, check=True)
        y = np.frombuffer(out.stdout, dtype="<f4")[:n]
        return lambda a, b: 20 * np.log10(np.sqrt(np.mean(y[int(a * R):int(b * R)] ** 2)))

    before, after = run(["anull"]), run(audio.clean_steps(0.6, floor))
    # Words closer together, and the background well below the quiet word (judged against each one's own level,
    # as loudnorm then sets the overall level).
    assert (before(0.4, 1.1) - before(1.6, 1.9)) - (after(0.4, 1.1) - after(1.6, 1.9)) > 2.5
    assert (after(1.6, 1.9) - after(5.6, 5.95)) - (before(1.6, 1.9) - before(5.6, 5.95)) > 6


def test_built_in_sounds_are_made_the_same_everywhere(tmp_path, monkeypatch):
    monkeypatch.setattr(sounds, "folder", lambda: tmp_path / "sounds")
    sounds.ensure()
    lengths = {n: round(sounds.length(n), 2) for n in sounds.SOUNDS}
    assert lengths == {"pop": 0.16, "whoosh": 0.65, "click": 0.05, "ding": 1.4, "riser": 2.0, "thud": 0.45, "swoosh": 0.42, "tick": 0.04}
    first = {n: hashlib.sha256(sounds.path_of(n).read_bytes()).hexdigest() for n in sounds.SOUNDS}
    for n in sounds.SOUNDS:
        x = sounds.make(n)
        assert np.max(np.abs(x)) == pytest.approx(10 ** (-1 / 20))
        assert abs(x[0]) < 0.05 and abs(x[-1]) < 0.05  # no click at either end
    # A second run leaves them alone; a missing one is made again, identical.
    sounds.path_of("ding").unlink()
    sounds.ensure()
    assert {n: hashlib.sha256(sounds.path_of(n).read_bytes()).hexdigest() for n in sounds.SOUNDS} == first


@pytest.mark.parametrize("bpm,offset", [(120, 0.3), (95, 0.1), (172, 0.2)])
def test_beats_land_on_the_kicks(bpm, offset):
    x, truth = drum_loop(bpm, 30, offset)
    found = beats.find(x)
    assert found.bpm == pytest.approx(bpm, rel=0.02)
    inside = [t for t in found.times if truth[0] - 0.05 <= t <= truth[-1] + 0.05]
    assert len(inside) == len(truth)
    assert max(min(abs(t - g) for g in truth) for t in inside) < 0.025  # within about a frame


def test_no_beats_without_a_steady_beat():
    R = beats.RATE
    for x in (np.zeros(20 * R), np.random.default_rng(3).standard_normal(20 * R) * 0.1, 0.2 * np.sin(2 * np.pi * 220 * np.arange(20 * R) / R)):
        assert beats.find(x).times == []


def test_ffmpeg_ducks_exactly_as_the_envelope_says():
    """The export's step, run through ffmpeg on a looped tone that starts at 1 s: its level follows duck_gain
    (within the 5 ms steps), so the preview and the export agree."""
    import subprocess

    from backend.services import ffmpeg

    segs = [(0.0, 1.0), (2.0, 2.4), (2.6, 2.8), (4.0, 4.5)] + [(6 + i * 0.9, 6.3 + i * 0.9) for i in range(30)]
    step = audio.duck_filter(segs, -18, 1.0, 40)
    chain = f"aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,aloop=loop=-1:size=24000,atrim=end=9,adelay=1000:all=1,{step}"
    out = subprocess.run([ffmpeg.tools().ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=440:r=48000:d=0.5",
                          "-af", chain, "-ac", "1", "-f", "f32le", "-"], capture_output=True, check=True)
    x = np.frombuffer(out.stdout, dtype="<f4")
    blk = 960  # 20 ms
    n = len(x) // blk
    assert n == 500  # 1 s of silence, then 9 s of the looped half second
    rms = np.sqrt(np.mean(x[: n * blk].reshape(n, blk) ** 2, axis=1))
    assert rms[:45].max() == 0
    level = rms[77] / audio.duck_gain(1.55, segs, -18)
    worst = max(abs(20 * np.log10(rms[i] / (level * audio.duck_gain((i + 0.5) * 0.02, segs, -18)))) for i in range(53, n - 1))
    assert worst < 0.4


def _song(tmp_path, seconds=8.0, bpm=120, fmt="mp3") -> bytes:
    return make_song(tmp_path / f"song.{fmt}", seconds, bpm, fmt).read_bytes()


def test_music_import_finds_beats_and_waveform(client, clip_id, tmp_path):  # noqa: F811
    from backend import db
    from backend.services import assets
    from backend.timeline import upgrade
    from tests.test_assets import _project_of

    pid = _project_of(clip_id)
    for fmt in ("mp3", "wav", "m4a", "aac"):
        data = _song(tmp_path, fmt=fmt)
        assert assets.sniff_audio(data) == fmt, fmt
    r = client.post(f"/api/assets?project_id={pid}&kind=audio&filename=My%20Song.mp3", content=_song(tmp_path))
    assert r.status_code == 200, r.text
    song = r.json()
    assert song["kind"] == "audio" and song["name"] == "My Song" and "rights" in song["license_note"]
    assert song["duration"] == pytest.approx(8.0, abs=0.2)  # MP3 adds a little padding and song["bpm"] == pytest.approx(120, rel=0.02)
    assert client.get(song["url"]).headers["content-type"] == "audio/mpeg"
    info = client.get(f"/api/assets/{song['id']}/sound").json()
    assert len(info["beats"]) >= 14 and info["step"] == 0.05 and len(info["peaks"]) == pytest.approx(160, abs=3)
    gaps = np.diff(info["beats"])
    assert np.median(gaps) == pytest.approx(0.5, abs=0.02)

    for content, words in ((b"<html>no</html>" * 10, "isn't an MP3"), (b"RIFF\x00\x00\x00\x00WAVEjunkjunk" * 10, "damaged")):
        bad = client.post(f"/api/assets?project_id={pid}&kind=audio&filename=x.mp3", content=content)
        assert bad.status_code == 400 and words in bad.json()["detail"]["message"], bad.text
    with db.db() as conn:
        assert [a.kind for a in assets.listing(conn, pid, "audio")] == ["audio"]  # the refused ones left nothing

    # The built-in sounds, and both kinds of sound found again for the export.
    builtins = client.get("/api/sounds").json()
    assert [b["name"] for b in builtins] == ["pop", "whoosh", "click", "ding", "riser", "thud", "swoosh", "tick"]
    assert client.get(builtins[0]["url"]).headers["content-type"] == "audio/wav"
    assert client.get("/api/sounds/nope.wav").status_code == 404
    doc = client.get(f"/api/clips/{clip_id}/timeline").json()["document"]
    doc["assets"].update({"song": {"kind": "audio", "source": "library", "libraryId": song["id"]},
                          "pop": {"kind": "audio", "source": "builtin", "name": "sound:pop"}})
    with db.db() as conn:
        found = assets.resolve(conn, upgrade.load(doc), pid)
    assert found.files["song"].suffix == ".mp3" and found.files["pop"].name == "pop.wav"
    assert client.delete(f"/api/assets/{song['id']}").json() is None
    assert not assets.sidecar(found.files["song"]).exists()


def test_speech_times_and_a_voice_sample_for_the_editor(client, clip_id, tmp_path):  # noqa: F811
    """The preview asks for the speech times of the unsaved edit, and can play Clean up voice on the video's own
    sound: before, a pause, after, at the same loudness."""
    import io
    import subprocess
    import wave

    from backend import db
    from backend.services import ffmpeg, storage

    with db.db() as conn:
        row = dict(conn.execute("SELECT p.* FROM projects p JOIN clips c ON c.project_id=p.id WHERE c.id=?", (clip_id,)).fetchone())
    pdir = storage.project_dir(row)
    t = client.get(f"/api/clips/{clip_id}/timeline").json()
    doc = t["document"]  # one piece: 20 to 50 s of the video
    assert client.post(f"/api/clips/{clip_id}/timeline-speech", json={"document": doc}).json() == {"segments": []}
    words = [Word(text="w", start=21 + i * 0.4, end=21.3 + i * 0.4) for i in range(10)] + [Word(text="w", start=30, end=31)]
    (pdir / "transcript.json").write_text(Transcript(language="en", words=words).model_dump_json(), encoding="utf-8")
    got = client.post(f"/api/clips/{clip_id}/timeline-speech", json={"document": doc}).json()
    assert got["segments"] == [[1.0, 4.9], [10.0, 11.0]]
    bad = client.post(f"/api/clips/{clip_id}/timeline-speech", json={"document": {"schemaVersion": 99}})
    assert bad.status_code == 422

    # A video whose sound is a tone in bursts (words, 0.6 s every second) over hiss.
    from backend.pipeline import probe

    (pdir / "source").mkdir(exist_ok=True)
    video = pdir / "source" / "talk.mp4"
    subprocess.run([ffmpeg.tools().ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=160x90:r=10:d=30",
                    "-f", "lavfi", "-i", "sine=f=220:r=48000:d=30,volume='if(lt(mod(t,1),0.6),0.3,0)':eval=frame",
                    "-f", "lavfi", "-i", "anoisesrc=r=48000:a=0.02:d=30",
                    "-filter_complex", "[1:a][2:a]amix=inputs=2:normalize=0[a]", "-map", "0:v", "-map", "[a]", "-shortest",
                    "-c:v", "libx264", "-c:a", "aac", str(video)], check=True)
    floor = probe.noise_floor(video, [(20, 50)])
    assert -45 < floor < -38  # the hiss, at full bandwidth
    r = client.post(f"/api/clips/{clip_id}/voice-sample", json={"document": doc, "at": 2.0, "clean": 0.8})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    with wave.open(io.BytesIO(r.content)) as w:
        assert w.getframerate() == 48000
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2") / 32768
    half = int(4 * 48000)
    assert len(x) == pytest.approx(2 * half + 24000, abs=2000)
    before, after = x[:half], x[-half:]
    rms = lambda y: 20 * np.log10(np.sqrt(np.mean(y * y)))  # noqa: E731
    assert rms(before) == pytest.approx(-20, abs=0.5) and rms(after) == pytest.approx(-20, abs=0.5)
    # The pauses are well below the words after cleaning (judged against the words, as the levels are matched).
    def below(y):
        r = lambda a, b: 20 * np.log10(np.sqrt(np.mean(y[int(a * 48000):int(b * 48000)] ** 2)))  # noqa: E731
        return np.mean([r(k + 0.1, k + 0.5) for k in (1, 2, 3)]) - np.mean([r(k + 0.65, k + 0.95) for k in (1, 2, 3)])
    assert below(after) - below(before) > 8
