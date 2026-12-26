import { describe, expect, it } from "vitest";
import { audioTracks, soundDuration, type Doc, type VideoItem } from "./doc";
import { addMusic, addSound, detachAudio, findSound, itemBeats, loopToFit, moveSound, removeSounds, setFade, soundRows, timelineBeats, trimSound } from "./sound-ops";

function piece(id: string, start: number, sourceIn: number, sourceOut: number, speed = 1): VideoItem {
  return {
    id, type: "video", assetId: "src", start, sourceIn, sourceOut, speed, keepPitch: true, volumeDb: -2, muted: false, fadeIn: 0.3, fadeOut: 0,
    layout: { mode: "auto", crop: { track: "face", x: 0.5, y: 0.5 }, regions: null, split: 0.5 }, reverse: false, freeze: false, transform: { x: 0.5, y: 0.5, scale: 1, rotation: 0, opacity: 1, flipX: false, flipY: false }, keyframes: {}, pip: null, look: null, adjust: {}, effects: [], transitionOut: null,
  };
}

function doc(): Doc {
  return {
    schemaVersion: 2,
    canvas: { width: 1080, height: 1920, fps: 30, background: { type: "blur", color: "#000000", color2: "#000000", assetId: null } },
    duration: 20,
    assets: { src: { kind: "video", source: "project", libraryId: null, name: null } },
    tracks: [{ id: "t-main", kind: "video", main: true, name: "", muted: false, hidden: false, locked: false, items: [piece("v1", 0, 10, 20), piece("v2", 10, 40, 60, 2)] }],
    voice: { clean: 0 },
    markers: [],
  } as unknown as Doc;
}

describe("music and sounds", () => {
  it("adds a song cut to the clip's end, under the voice and quieter under speech", () => {
    const d = doc();
    const id = addMusic(d, 7, 180, 4, true);
    const f = findSound(d, id)!;
    expect(f.track.role).toBe("music");
    expect(d.assets["audio-7"]).toEqual({ kind: "audio", source: "library", libraryId: 7, name: null });
    expect([f.item.start, f.item.sourceIn, f.item.sourceOut, f.item.volumeDb]).toEqual([4, 0, 16, -6]);
    expect(f.item.duck).toEqual({ enabled: true, amountDb: -12 });
    expect([f.item.fadeIn, f.item.fadeOut]).toEqual([0.5, 1.5]);
    // A short song plays once; Loop to fit then fills the clip.
    const short = addMusic(d, 8, 6, 0, false);
    expect(soundDuration(findSound(d, short)!.item)).toBe(6);
    loopToFit(d, short, true);
    expect([findSound(d, short)!.item.loop, soundDuration(findSound(d, short)!.item)]).toEqual([true, 20]);
    loopToFit(d, short, false);
    expect(soundDuration(findSound(d, short)!.item)).toBe(6);
    expect(audioTracks(d)).toHaveLength(1); // both songs on the one Music track
  });

  it("adds sound effects on their own track and moves and trims them", () => {
    const d = doc();
    const id = addSound(d, { builtin: "pop" }, 0.16, 3);
    expect(d.assets["sound-pop"]).toEqual({ kind: "audio", source: "builtin", libraryId: null, name: "sound:pop" });
    expect(findSound(d, id)!.track.role).toBe("effects");
    moveSound(d, id, -2);
    expect(findSound(d, id)!.item.start).toBe(0);
    const song = addMusic(d, 1, 60, 2, false);
    trimSound(d, song, "in", 5, 60); // the start moves; what played at 5 s still plays there
    expect([findSound(d, song)!.item.start, findSound(d, song)!.item.sourceIn]).toEqual([5, 3]);
    trimSound(d, song, "out", 100, 60); // not past the end of the file
    expect(findSound(d, song)!.item.sourceOut).toBe(60);
    trimSound(d, song, "in", 0, 60); // not before the start of the file
    expect([findSound(d, song)!.item.start, findSound(d, song)!.item.sourceIn]).toEqual([2, 0]);
    setFade(d, song, "in", 99);
    expect(findSound(d, song)!.item.fadeIn).toBe(10);
    setFade(d, "v1", "out", 1.234);
    expect((d.tracks[0] as { items: VideoItem[] }).items[0].fadeOut).toBe(1.23);
    removeSounds(d, [id]);
    expect(audioTracks(d).map((t) => t.role)).toEqual(["music"]); // the empty Sounds track went too
    expect(soundRows(audioTracks(d)[0].items).get(song)).toBe(0);
  });

  it("detaches a piece's sound onto a Voice track and mutes the piece", () => {
    const d = doc();
    const [a] = detachAudio(d, ["v2"]);
    const f = findSound(d, a)!;
    expect(f.track.role).toBe("voice");
    expect(f.item).toMatchObject({ assetId: "src", start: 10, sourceIn: 40, sourceOut: 60, speed: 2, volumeDb: -2 });
    const p = (d.tracks[0] as { items: VideoItem[] }).items[1];
    expect(p.muted).toBe(true);
    expect(detachAudio(d, ["v2"])).toEqual([]); // already muted: nothing more to detach
  });

  it("puts a song's beats on the timeline through its trim, speed and loop", () => {
    const d = doc();
    const id = addMusic(d, 3, 4, 2, false);
    const it = findSound(d, id)!.item;
    it.sourceIn = 1;
    it.sourceOut = 3;
    expect(itemBeats(it, [0.5, 1.0, 1.5, 2.0, 2.5, 3.0])).toEqual([2, 2.5, 3, 3.5]);
    loopToFit(d, id, true);
    it.length = 5;
    expect(itemBeats(it, [1.0, 2.0])).toEqual([2, 3, 4, 5, 6]);
    expect(timelineBeats(d, (a) => (a === "audio-3" ? [1.0, 2.0] : undefined))).toEqual([2, 3, 4, 5, 6]);
  });
});

describe("beats on the timeline", () => {
  it("lists the same song's beats once, and none for a muted song", () => {
    const d = doc();
    const a = addMusic(d, 7, 30, 0, false);
    addMusic(d, 7, 30, 0, false);
    const beats = (id: string) => (id === "audio-7" ? [0.5, 1.1, 1.7] : undefined);
    expect(timelineBeats(d, beats)).toEqual([0.5, 1.1, 1.7]);
    for (const t of audioTracks(d)) for (const it of t.items) it.muted = true;
    findSound(d, a)!.item.muted = false;
    findSound(d, a)!.item.start = 2;
    expect(timelineBeats(d, beats)).toEqual([2.5, 3.1, 3.7]);
  });
});
