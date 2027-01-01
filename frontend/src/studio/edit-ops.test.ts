import { describe, expect, it } from "vitest";
import { mainTrack } from "./doc";
import { copyOf, edgeAtPlayhead, pasteAt, rippleDelete, toggleMarker } from "./edit-ops";
import { nextShuttleRate } from "./keys";
import { buildCommands, searchCommands, type Command } from "./commands";
import { createEditorStore } from "./store";
import { addText, allLayers, findHook, findLayer, setHook, TEXT_PRESETS } from "./overlay-ops";
import { addSound, findSound } from "./sound-ops";
import { doc, item } from "./ops.test";

const title = TEXT_PRESETS[0];

describe("copy and paste", () => {
  it("pastes pieces after the one under the playhead, as new pieces without a transition", () => {
    const d = doc(item("v1", 0, 4, { transitionOut: { id: "crossfade", duration: 0.5 } }), item("v2", 10, 14));
    const clip = copyOf(d, ["v1"])!;
    expect(clip.kind).toBe("pieces");
    const made = pasteAt(d, clip, 5);
    expect(made).toHaveLength(1);
    expect(mainTrack(d).items.map((i) => i.id)).toEqual(["v1", "v2", made[0]]);
    expect(mainTrack(d).items[2].transitionOut).toBeNull();
    expect(mainTrack(d).items[2].sourceIn).toBe(0);
    expect(d.duration).toBeCloseTo(11.5);
  });

  it("pastes layers at the playhead, keeping their spacing, and cuts them to fit the clip", () => {
    const d = doc(item("v1", 0, 10));
    const a = addText(d, title, 1);
    const b = addText(d, title, 2);
    const clip = copyOf(d, [a, b, "captions"])!;
    expect(clip.kind).toBe("layers");
    const made = pasteAt(d, clip, 8.5);
    expect(made.map((id) => findLayer(d, id)!.item.start)).toEqual([8.5, 9.5]);
    expect(findLayer(d, made[1])!.item.start + findLayer(d, made[1])!.item.duration).toBeLessThanOrEqual(10);
    expect(allLayers(d)).toHaveLength(4);
  });

  it("prefers sounds, then layers, then pieces, and copies nothing from an empty selection", () => {
    const d = doc(item("v1", 0, 10));
    const s = addSound(d, { builtin: "pop" }, 0.2, 3);
    const t = addText(d, title, 1);
    expect(copyOf(d, ["v1", t, s])!.kind).toBe("sounds");
    expect(copyOf(d, ["v1", t])!.kind).toBe("layers");
    expect(copyOf(d, [])).toBeNull();
    const made = pasteAt(d, copyOf(d, [s])!, 6);
    expect(findSound(d, made[0])!.item.start).toBe(6);
  });
});

describe("delete and close the gap", () => {
  it("moves later layers on the same track earlier by the deleted one's length", () => {
    const d = doc(item("v1", 0, 20));
    const a = addText(d, title, 1);
    const b = addText(d, title, 6);
    const lenA = findLayer(d, a)!.item.duration;
    expect(rippleDelete(d, [a])).toBe(1);
    expect(findLayer(d, b)!.item.start).toBeCloseTo(6 - lenA);
  });

  it("closes up pieces like Delete, and never removes the last one", () => {
    const d = doc(item("v1", 0, 4), item("v2", 10, 14));
    expect(rippleDelete(d, ["v1"])).toBe(1);
    expect(mainTrack(d).items.map((i) => [i.id, i.start])).toEqual([["v2", 0]]);
    expect(rippleDelete(d, ["v2"])).toBe(0);
  });
});

describe("I and O", () => {
  it("moves the selected piece's start or end to the playhead, only from inside it", () => {
    const d = doc(item("v1", 10, 20));
    expect(edgeAtPlayhead(d, "v1", "in", 3)).toBe(true);
    expect(mainTrack(d).items[0].sourceIn).toBeCloseTo(13);
    expect(edgeAtPlayhead(d, "v1", "out", 5)).toBe(true);
    expect(mainTrack(d).items[0].sourceOut).toBeCloseTo(18);
    expect(edgeAtPlayhead(d, "v1", "out", 9)).toBe(false); // past its end now
  });

  it("works on layers too", () => {
    const d = doc(item("v1", 0, 10));
    const a = addText(d, title, 1);
    expect(edgeAtPlayhead(d, a, "in", 1.5)).toBe(true);
    expect(findLayer(d, a)!.item.start).toBeCloseTo(1.5);
  });
});

describe("markers", () => {
  it("adds one at the playhead in time order, and the same key takes it away again", () => {
    const d = doc(item("v1", 0, 10));
    expect(toggleMarker(d, 5, 30)).toBe("added");
    expect(toggleMarker(d, 2, 30)).toBe("added");
    expect(d.markers.map((m) => m.t)).toEqual([2, 5]);
    expect(toggleMarker(d, 5.01, 30)).toBe("removed");
    expect(d.markers.map((m) => m.t)).toEqual([2]);
  });
});

describe("J, K and L", () => {
  it("L plays, and again goes faster; J plays backward, doubling up to 8 times", () => {
    expect(nextShuttleRate(0, false, 1)).toBe(1);
    expect(nextShuttleRate(0, true, 1)).toBe(2);
    expect(nextShuttleRate(2, true, 1)).toBe(4);
    expect(nextShuttleRate(0, false, -1)).toBe(-1);
    expect(nextShuttleRate(-1, false, -1)).toBe(-2);
    expect(nextShuttleRate(-8, false, -1)).toBe(-8);
    expect(nextShuttleRate(4, true, -1)).toBe(-1);
  });
});

describe("the command palette", () => {
  const registry = [
    { id: "warm", kind: "look", name: "Warm", description: "Golden", hidden: false },
    { id: "shake", kind: "effect", name: "Shake", description: "Camera shake", hidden: false },
    { id: "crossfade", kind: "transition", name: "Crossfade", description: null, hidden: false },
  ] as never;
  const make = () => {
    const d = doc(item("v1", 0, 4), item("v2", 10, 14));
    const store = createEditorStore(1, d, 1, "Test");
    const opened: string[] = [];
    const list = buildCommands({
      store, engine: null, registry,
      openDrawer: (x) => opened.push(x), pressInDrawer: (x, b) => opened.push(`${x}:${b}`),
      openCaptions: () => opened.push("captions"), openClip: () => opened.push("clip"), exportClip: () => opened.push("export"), quickPreview: () => undefined,
      setAdvanced: null, showShortcuts: () => undefined, showTour: () => undefined, cantSplit: () => undefined,
    });
    return { store, list, opened };
  };
  const names = (l: Command[]) => l.map((c) => c.label);

  it("finds actions by the words people use", () => {
    const { list } = make();
    expect(names(searchCommands(list, "add text"))[0]).toBe("Add text: Title");
    expect(names(searchCommands(list, "warm look"))[0]).toBe("Warm look");
    expect(names(searchCommands(list, "remove pauses"))).toContain("Remove pauses");
    expect(names(searchCommands(list, "export"))[0]).toBe("Export clip");
    expect(searchCommands(list, "zzz")).toEqual([]);
    expect(searchCommands(list, "  ")).toHaveLength(list.length);
  });

  it("runs them: a look goes on the piece, smart tools open their drawer and press Find", () => {
    const { store, list, opened } = make();
    list.find((c) => c.id === "look-warm")!.run(); // the piece under the playhead, like the Look drawer
    expect(mainTrack(store.getState().doc).items.map((i) => i.look?.id ?? null)).toEqual(["warm", null]);
    list.find((c) => c.id === "pauses")!.run();
    expect(opened).toContain("smart:Find pauses");
    store.setState({ title: "Nobody tells you this about sleep" });
    list.find((c) => c.id === "text-hook")!.run();
    // A hook starts with the clip's own name (its strongest line), not a promise it may not keep.
    expect(allLayers(store.getState().doc).filter((l) => l.type === "text").map((l) => (l as { text: string }).text)).toEqual(["Nobody tells you this about sleep"]);
    expect(store.getState().selection).toHaveLength(1);
    list.find((c) => c.id === "transition-crossfade")!.run();
    expect(mainTrack(store.getState().doc).items[0].transitionOut?.id).toBe("crossfade");
  });

  it("has a name for every action, and no two the same", () => {
    const { list } = make();
    expect(new Set(list.map((c) => c.id)).size).toBe(list.length);
    expect(new Set(names(list)).size).toBe(list.length);
  });
});

describe("hook titles", () => {
  it("another idea changes the hook's words and keeps its look; a title lower down is not a hook", () => {
    const d = { ...doc(item("a", 0, 10)), duration: 10 };
    const hook = TEXT_PRESETS.find((p) => p.id === "hook")!;
    const caption = TEXT_PRESETS.find((p) => p.id !== "hook" && p.make(0, 10).transform.y > 0.3)!;
    addText(d, caption, 0, "Lower third");
    expect(findHook(d)).toBeUndefined();
    const id = setHook(d, hook, "First idea");
    findHook(d)!.style.size = 90; // the user made it smaller
    expect(findHook(d)!.id).toBe(id);
    expect(setHook(d, hook, "  Second idea ")).toBe(id);
    const texts = allLayers(d).filter((l) => l.type === "text").map((l) => (l as { text: string }).text);
    expect(texts).toEqual(["Lower third", "Second idea"]);
    expect(findHook(d)!.style.size).toBe(90);
  });
});
