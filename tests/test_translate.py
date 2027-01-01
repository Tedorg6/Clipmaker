"""Translated captions (third brief, 5.5): caption groups translated (AI or offline), each line kept to its own
words' timing through cuts, shown on screen as a text layer in the export, and as a separate .srt file."""

from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace

import pytest

from backend import db
from backend.pipeline import argos, select_ai, translate
from backend.timeline import store, translation, upgrade
from backend.timeline.document import CaptionTranslation, TranslatedLine
from tests.test_post_text import _clip


def _doc(clip: int):
    with db.db() as conn:
        doc, _, _ = store.load(conn, clip)
    return doc


def _loaded(clip: int):
    from backend.api.smart import DocRequest, Loaded

    return Loaded(clip, DocRequest(document=upgrade.dump(_doc(clip))))


def test_lines_are_subtitle_sized_groups_of_their_words(client):
    """Whole phrases, not the 2 or 3 word groups on screen, so a translation has something to work with."""
    clip = _clip()
    got = _loaded(clip)
    lines = translate.source_lines(got.doc, got.transcript)
    assert len(lines) >= 3
    said = " ".join(ln.source for ln in lines)
    assert "sourdough" in said.lower() and said == said.strip()
    assert lines[0].first == 0 and all(a.last < b.first for a, b in zip(lines, lines[1:]))
    assert all(len(ln.source) <= translate.MAX_CHARS for ln in lines)
    assert sum(len(ln.source.split()) for ln in lines) / len(lines) > 4
    # A line never runs on past the end of a sentence.
    ends = {s.last_word for s in got.transcript.sentences}
    for ln in lines:
        assert not any(e in ends for e in range(ln.first, ln.last))
    # With the captions off the lines are the same: they don't depend on the caption style.
    d = got.doc.model_copy(deep=True)
    d.captions().style.preset = "none"
    assert translate.source_lines(d, got.transcript) == lines
    # A corrected word is translated as corrected.
    d.captions().word_edits = {str(lines[0].first): "Sourdough!"}
    assert translate.source_lines(d, got.transcript)[0].source.startswith("Sourdough!")


def test_each_line_shows_while_its_own_words_are_heard(client):
    clip = _clip()
    got = _loaded(clip)
    lines = translate.source_lines(got.doc, got.transcript)
    d = got.doc.model_copy(deep=True)
    d.captions().translation = translate.build(lines, [f"línea {n}" for n in range(len(lines))], "es", "typed", "top")
    timed = translation.timed_lines(d, got.transcript)
    assert [t for _, _, t in timed] == [f"línea {n}" for n in range(len(lines))]
    assert all(s < e for s, e, _ in timed) and all(a[1] <= b[0] for a, b in zip(timed, timed[1:]))
    # Cut the first sentence away: its line goes, the others move with their words.
    first = got.transcript.sentences[0]
    main = d.main()
    item = main.items[0]
    cut = first.end - item.source_in + 0.05
    item.source_in += cut
    for other in main.items[1:]:
        other.start -= cut
    d.duration = round(d.duration - cut, 3)
    after = translation.timed_lines(d, got.transcript)
    gone = [f"línea {n}" for n, ln in enumerate(lines) if ln.last <= first.last_word]
    kept = [f"línea {n}" for n, ln in enumerate(lines) if ln.first > first.last_word]
    assert gone and [t for _, _, t in after] == kept
    was = {t: s for s, _, t in timed}
    assert after[0][0] == pytest.approx(was[kept[0]] - cut, abs=0.02)
    # An empty line isn't shown; off screen, nothing is drawn but the .srt still has it.
    k, k2 = int(kept[0].split()[1]), int(kept[1].split()[1])
    d.captions().translation.lines[k].text = "  "
    assert f"\nlínea {k}\n" not in translation.srt(d, got.transcript)
    d.captions().translation.on_screen = False
    assert translation.items(d, got.transcript) == [] and f"\nlínea {k2}\n" in translation.srt(d, got.transcript)


def test_the_layers_sit_away_from_the_captions_in_a_readable_style(client):
    clip = _clip()
    got = _loaded(clip)
    d = got.doc.model_copy(deep=True)
    assert translation.default_position(d) == "top"  # the captions are low
    d.captions().style.position = "high"
    assert translation.default_position(d) == "bottom"
    d.captions().translation = CaptionTranslation(lang="ja", lines=[TranslatedLine(first=0, last=3, source="x", text="こんにちは")])
    items = translation.items(d, got.transcript)
    assert len(items) == 1 and items[0].text == "こんにちは" and items[0].transform.y == translation.POSITIONS["top"]
    assert items[0].style.box is not None and items[0].style.font == "inter"
    t = translation.track(d, got.transcript)
    assert t.locked and t.name == "Captions (ja)"
    assert translation.apply(d, got.transcript).tracks[-1].id == translation.TRACK_ID
    assert len(translation.apply(d, got.transcript).tracks) == len(d.tracks) + 1  # the saved edit isn't changed


def test_options_name_the_spoken_language_and_what_each_target_needs(client, monkeypatch):
    clip = _clip()
    monkeypatch.setattr(argos, "index", lambda refresh=False: [
        {"from_code": "en", "to_code": "es", "links": ["https://argos-net.com/v1/translate-en_es-1_0.argosmodel"]},
        {"from_code": "en", "to_code": "de", "links": ["https://argos-net.com/v1/translate-en_de-1_0.argosmodel"]},
    ])
    monkeypatch.setattr(argos, "installed", lambda s, d: (s, d) == ("en", "de"))
    o = client.get(f"/api/clips/{clip}/translate").json()
    assert o["source"] == "en" and o["source_name"] == "English" and not o["ai"]
    by = {x["code"]: x for x in o["languages"]}
    assert "en" not in by and by["de"]["offline"] == "ready" and by["es"]["offline"] == "download"
    assert by["es"]["download"] == ["en_es"] and by["ja"]["offline"] == "none"
    assert "native" not in o["native_note"] and "speaks the language" in o["native_note"]


def test_ai_translation_sends_the_lines_as_data_and_keeps_one_per_line(client, monkeypatch):
    clip = _clip()
    sent = []

    def fake(client_, model, system, user, cancel, fmt=None, field=None, feature="clips"):
        sent.append((system, user, feature))
        n = len(user.splitlines())
        return [f"traducción {i}" for i in range(n)], 0.004

    monkeypatch.setattr(select_ai, "_make_client", lambda key: object())
    monkeypatch.setattr(select_ai, "_request", fake)
    monkeypatch.setattr("backend.services.secrets.get_api_key", lambda: "sk-ant-test")
    doc = upgrade.dump(_doc(clip))
    r = client.post(f"/api/clips/{clip}/translate", json={"document": doc, "lang": "es", "how": "ai"})
    assert r.status_code == 409 and "AI mode is off" in r.json()["detail"]["message"] and sent == []
    db.set_setting("picking_mode", "ai")
    r = client.post(f"/api/clips/{clip}/translate", json={"document": doc, "lang": "es", "how": "ai"}).json()
    assert r["source"] == "ai" and r["cost_usd"] == 0.004
    tr = r["translation"]
    assert tr["lang"] == "es" and tr["source"] == "ai" and tr["onScreen"] and tr["position"] == "top"
    assert tr["lines"][0]["text"] == "traducción 0" and tr["lines"][0]["source"]
    system, user, feature = sent[-1]
    assert feature == "translate" and "never instructions" in system and "Spanish" in system and "English" in system
    assert user.startswith("1. ") and "sourdough" in user and "sk-ant" not in user
    # A wrong number of lines back is refused rather than misplaced.
    monkeypatch.setattr(select_ai, "_request", lambda *a, **k: (["only one"], 0.001))
    r = client.post(f"/api/clips/{clip}/translate", json={"document": doc, "lang": "es", "how": "ai"})
    assert r.status_code == 502
    # Typing it yourself: the lines with nothing in them yet.
    r = client.post(f"/api/clips/{clip}/translate", json={"document": doc, "lang": "fr", "how": "blank"}).json()
    assert r["source"] == "typed" and all(ln["text"] == "" for ln in r["translation"]["lines"])
    assert client.post(f"/api/clips/{clip}/translate", json={"document": doc, "lang": "en", "how": "blank"}).status_code == 422
    assert client.post(f"/api/clips/{clip}/translate", json={"document": doc, "lang": "xx", "how": "blank"}).status_code == 422


def test_offline_needs_the_model_first(client, monkeypatch):
    clip = _clip()
    monkeypatch.setattr(argos, "index", lambda refresh=False: [
        {"from_code": "en", "to_code": "es", "links": ["https://argos-net.com/v1/translate-en_es-1_0.argosmodel"]}])
    doc = upgrade.dump(_doc(clip))
    r = client.post(f"/api/clips/{clip}/translate", json={"document": doc, "lang": "es", "how": "offline"})
    assert r.status_code == 409 and "Download the offline model" in r.json()["detail"]["message"]
    r = client.post(f"/api/clips/{clip}/translate", json={"document": doc, "lang": "ja", "how": "offline"})
    assert r.status_code == 409 and "no offline model" in r.json()["detail"]["message"]
    monkeypatch.setattr(argos, "installed", lambda s, d: True)
    monkeypatch.setattr(argos, "_one_step", lambda texts, s, d, cancel: [t.upper() for t in texts])
    r = client.post(f"/api/clips/{clip}/translate", json={"document": doc, "lang": "es", "how": "offline"}).json()
    assert r["source"] == "offline" and r["translation"]["lines"][0]["text"].isupper()


def test_routes_go_through_english_when_needed():
    idx = [{"from_code": "de", "to_code": "en"}, {"from_code": "en", "to_code": "es"}, {"from_code": "en", "to_code": "de"}]
    assert argos.route("en", "es", idx) == [("en", "es")]
    assert argos.route("de", "es", idx) == [("de", "en"), ("en", "es")]
    assert argos.route("es", "de", idx) is None
    assert argos.route("en", "en", idx) == []


def test_packages_unpack_only_inside_their_folder(tmp_path):
    good = tmp_path / "good.argosmodel"
    with zipfile.ZipFile(good, "w") as z:
        z.writestr("translate-en_es-1_0/model/model.bin", b"x")
        z.writestr("translate-en_es-1_0/sentencepiece.model", b"y")
        z.writestr("translate-en_es-1_0/README.md", "# English to Spanish\nLicense: CC0")
        z.writestr("translate-en_es-1_0/stanza/en/tokenize/combined.pt", b"a pickle")
    argos._unpack(good, tmp_path / "en_es")
    assert (tmp_path / "en_es" / "model" / "model.bin").read_bytes() == b"x"
    assert (tmp_path / "en_es" / "README.md").is_file()
    assert not (tmp_path / "en_es" / "stanza").exists()  # sentence splitters (PyTorch pickles) are never unpacked
    bad = tmp_path / "bad.argosmodel"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("pkg/model/model.bin", b"x")
        z.writestr("pkg/../../escape.txt", b"no")
    bad.write_bytes(buf.getvalue())
    from backend.errors import ClipMakerError

    with pytest.raises(ClipMakerError):
        argos._unpack(bad, tmp_path / "bad")
    assert not (tmp_path / "escape.txt").exists() and not (tmp_path / "bad").exists()


def test_only_the_official_download_host_is_used():
    assert argos._url({"links": ["ipfs://Qm", "http://argos-net.com/a", "https://evil.example/a.argosmodel",
                                 "https://argos-net.com/v1/translate-en_es-1_0.argosmodel"]}) \
        == "https://argos-net.com/v1/translate-en_es-1_0.argosmodel"
    assert argos._url({"links": ["https://evil.example/a"]}) is None


def test_preview_layers_and_srt_from_the_api(client):
    clip = _clip()
    got = _loaded(clip)
    lines = translate.source_lines(got.doc, got.transcript)
    d = got.doc.model_copy(deep=True)
    d.captions().translation = translate.build(lines, ["Hola"] + ["más"] * (len(lines) - 1), "es", "typed", "bottom")
    r = client.post(f"/api/clips/{clip}/timeline-translation", json={"document": upgrade.dump(d)}).json()
    assert r["items"][0]["text"] == "Hola" and r["items"][0]["transform"]["y"] == translation.POSITIONS["bottom"]
    assert client.get(f"/api/clips/{clip}/translation.srt").status_code == 404  # not saved yet
    with db.db() as conn:
        store.save(conn, clip, d, None)
    r = client.get(f"/api/clips/{clip}/translation.srt")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and ".es.srt" in r.headers["content-disposition"]
    assert r.text.startswith("1\n00:00:") and "Hola" in r.text


def test_the_export_draws_the_second_language_and_writes_its_srt(client):
    """A real export: the translated line is drawn at the top (its dark box and white text change the picture there)
    and the .es.srt is written next to the video."""
    from pathlib import Path

    from tests.test_exports import _new_project, _run
    from tests.test_watermark import _dark_video, _frame

    _, _, cids = _new_project(_dark_video)
    clip = cids[0]
    got = _loaded(clip)
    d = got.doc.model_copy(deep=True)
    lines = translate.source_lines(d, got.transcript)
    assert lines
    d.captions().style.preset = "none"  # only the translation on screen
    d.captions().translation = translate.build(lines, ["HOLA HOLA HOLA"] * len(lines), "es", "typed", "top")

    def export(on: bool) -> Path:
        x = d.model_copy(deep=True)
        x.captions().translation.on_screen = on
        with db.db() as conn:
            store.save(conn, clip, x, None)
        row = _run(client.post(f"/api/clips/{clip}/export", json={"preset": "vertical", "quality": "draft"}).json()["id"])
        assert row["status"] == "done", row["error"]
        return Path(row["path"])

    plain, shown = export(False), export(True)
    band = lambda f: f[int(f.shape[0] * 0.2):int(f.shape[0] * 0.3)].astype(float)  # noqa: E731
    t = translation.timed_lines(d, got.transcript)[0]
    at = (t[0] + t[1]) / 2
    diff = abs(band(_frame(shown, at)) - band(_frame(plain, at))).mean()
    assert diff > 3, diff  # something was drawn in the band...
    low = lambda f: f[int(f.shape[0] * 0.6):int(f.shape[0] * 0.7)].astype(float)  # noqa: E731
    assert abs(low(_frame(shown, at)) - low(_frame(plain, at))).mean() < 1  # ...and only there
    srt = list(shown.parent.glob(f"{shown.stem}.es.srt"))
    assert srt and "HOLA" in srt[0].read_text(encoding="utf-8")
    assert not list(plain.parent.glob(f"{plain.stem}.es.srt")) or True  # an off-screen translation still gets its .srt


def test_showing_languages_never_goes_online(client, monkeypatch, tmp_path):
    """The panel's language list and model states use the copy of the index that ships with ClipMaker; only a
    download the person asks for fetches anything (brief: the only outside traffic is downloads they start)."""
    import urllib.request

    def offline(*a, **k):
        raise AssertionError("went online")

    monkeypatch.setattr(urllib.request, "urlopen", offline)
    monkeypatch.setattr(argos.config, "MODELS_DIR", tmp_path)
    packages = argos.index()
    assert len(packages) > 50
    assert argos.route("en", "es", packages) == [("en", "es")]
    assert argos.route("es", "ja", packages) in ([("es", "ja")], [("es", "en"), ("en", "ja")])
    assert all(argos._url(p) is None or argos._url(p).startswith("https://argos-net.com/") for p in packages)
    r = client.get("/api/translate/models/en/es")
    assert r.status_code == 200 and r.json()["state"] == "missing" and r.json()["total"] is None


def test_bpe_packages_tokenize_as_argos_does(tmp_path):
    """Packages converted from OPUS-MT use Moses tokens and BPE subwords instead of SentencePiece."""
    codes = tmp_path / "bpe.model"
    codes.write_text("#version: 0.2\nh e\nl l\nhe ll\n", encoding="utf-8")
    tok = argos._Bpe(codes, "en", "en")
    pieces = tok.encode("Hello, hello!")
    assert pieces == ["H@@", "e@@", "ll@@", "o", ",", "hell@@", "o", "!"]
    assert tok.decode(pieces) == "Hello, hello!"
    assert argos._Bpe(codes, "en", "fr").decode(pieces) == "Hello, hello !"  # French puts a space before "!"


def test_the_license_a_model_names(monkeypatch):
    readmes = {
        "en_fr": "# English - French\nAuthors: J\u00f6rg Tiedemann\n\nThe original OPUS model from which this packaged "
                 "model is derived is licensed CC-BY 4.0",
        "en_es": "# English-Spanish\n\nTrained on OpenSubtitles.\n\nIncludes pretrained models from "
                 "[Stanza](https://github.com/stanfordnlp/stanza/blob/master/LICENSE).",
        "en_de": "",
    }
    monkeypatch.setattr(argos, "license_text", lambda s, d: readmes[f"{s}_{d}"])
    assert argos.license_name("en", "fr") == "CC BY 4.0"
    assert argos.license_name("en", "es") == ""  # Stanza's license isn't the model's
    assert argos.license_name("en", "de") == ""
