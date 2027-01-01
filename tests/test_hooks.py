"""Hook titles on new clips (third brief, 5.2): a setting puts one on every new clip, taken from what it says."""

from __future__ import annotations

from backend import db
from backend.models import Candidate, ClipOptions, Transcript, Word
from backend.pipeline import hooks, intake, runner
from backend.pipeline.transcribe import group_sentences
from backend.timeline import store
from backend.timeline.document import TextItem

LINES = ["Okay so let me start.", "Nobody tells you this about sleep.", "Your room is too warm at night.",
         "Here is what I changed.", "I turned the heating off at ten."]


def _transcript() -> Transcript:
    words, t = [], 0.5
    for line in LINES:
        for w in line.split():
            words.append(Word(text=w, start=round(t, 3), end=round(t + 0.3, 3), prob=0.9))
            t += 0.4
        t += 0.8
    return Transcript(language="en", duration=t + 1, words=words, sentences=group_sentences(words, "en"), model="hand")


def _candidate(tr: Transcript, first: int, last: int, source: str = "free", title: str = "") -> Candidate:
    s = tr.sentences
    return Candidate(start=s[first].start, end=s[last].end, first_sentence=first, last_sentence=last, title=title or "A clip",
                     source=source, score=50, reason="", category="insight", scores={})


def _clip_docs(pid: int):
    with db.db() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM clips WHERE project_id=? ORDER BY rank", (pid,))]
        return [store.load(conn, i)[0] for i in ids]


def _hooks(doc) -> list[TextItem]:
    return [it for t in doc.tracks if t.id == hooks.LAYERS_TRACK for it in t.items if isinstance(it, TextItem)]


def test_no_hook_unless_the_setting_is_on(client):
    tr = _transcript()
    pid = intake.create_project("file", None, "Sleep talk", ClipOptions())
    runner._create_clips(pid, [_candidate(tr, 1, 3)], ClipOptions(), tr)
    assert [_hooks(d) for d in _clip_docs(pid)] == [[]]


def test_new_clips_start_with_a_hook_from_their_own_words(client):
    db.set_setting("hook_new_clips", True)
    assert client.get("/api/settings").json()["hook_new_clips"] is True
    tr = _transcript()
    pid = intake.create_project("file", None, "Sleep talk", ClipOptions())
    runner._create_clips(pid, [_candidate(tr, 0, 2), _candidate(tr, 3, 4, source="ai", title="I turned the heating off")],
                         ClipOptions(), tr)
    first, second = _clip_docs(pid)
    [hook] = _hooks(first)
    assert hook.text == "Nobody tells you this about sleep"  # the clip's strongest line, not "Okay so let me start"
    assert hook.start == 0 and hook.duration == 3 and hook.transform.y == 0.17 and hook.style.uppercase
    assert hook.animation.in_.id == "pop" and hook.animation.out.id == "fade-out"
    assert [h.text for h in _hooks(second)] == ["I turned the heating off"]  # the AI's title when the AI picked it
    # The clip renders with it: the hook is an ordinary text layer, editable and removable in the editor.
    doc = hooks.with_hook(first, "Second line")
    assert [h.id for h in _hooks(doc)] == ["hook1", "hook2"]
    client.put("/api/settings", json={"hook_new_clips": False})
    assert db.get_setting("hook_new_clips") is False


def test_a_clip_without_words_gets_no_hook(client):
    db.set_setting("hook_new_clips", True)
    tr = Transcript(language="en", duration=30, words=[], sentences=[], model="hand", no_speech=True)
    pid = intake.create_project("file", None, "Music only", ClipOptions())
    runner._create_clips(pid, [Candidate(start=0, end=20, title="A moment", score=40, reason="", category="other", scores={})],
                         ClipOptions(), tr)
    assert [_hooks(d) for d in _clip_docs(pid)] == [[]]
