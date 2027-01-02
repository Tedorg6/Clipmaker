// Saving: changes made before saving starts are saved too, and a refused save asks which version to keep.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const saveTimeline = vi.fn();
vi.mock("../api/client", () => ({
  api: { saveTimeline: (...a: unknown[]) => saveTimeline(...a) },
  ApiError: class ApiError extends Error {
    constructor(public friendly: { title: string }, public status: number) {
      super(friendly.title);
    }
  },
}));

const { startAutosave } = await import("./autosave");
const { createEditorStore } = await import("./store");
const { ApiError } = await import("../api/client");
type Doc = import("./doc").Doc;

const doc = (): Doc => ({
  schemaVersion: 2, canvas: { width: 1080, height: 1920, fps: 30, background: { type: "blur", color: "#000000", color2: "#000000", assetId: null } },
  duration: 4, assets: { src: { kind: "video", source: "project", libraryId: null, name: null } },
  tracks: [{ id: "t-main", kind: "video", main: true, name: "Video", hidden: false, locked: false, muted: false, items: [] }],
  voice: { clean: 0 },
  markers: [],
    jumpZoom: false,
    clean: null,
});

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("document", { addEventListener: () => undefined, removeEventListener: () => undefined, visibilityState: "visible" });
  saveTimeline.mockReset();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("autosave", () => {
  it("saves a change made before it started", async () => {
    const s = createEditorStore(7, doc(), 3);
    s.getState().edit("Brought back changes that weren't saved", (d) => void (d.canvas.height = 1080));
    expect(s.getState().save).toBe("pending");
    saveTimeline.mockResolvedValue({ version: 4 });
    const a = startAutosave(s, () => undefined, 1000);
    await vi.advanceTimersByTimeAsync(1100);
    expect(saveTimeline).toHaveBeenCalledTimes(1);
    expect(saveTimeline.mock.calls[0][1]).toBe(3);
    expect([s.getState().save, s.getState().version]).toEqual(["saved", 4]);
    a.stop();
  });

  it("waits a moment after the last change, then saves once", async () => {
    const s = createEditorStore(7, doc(), 3);
    saveTimeline.mockResolvedValue({ version: 4 });
    const a = startAutosave(s, () => undefined, 1000);
    for (const h of [1000, 1100, 1200]) {
      s.getState().edit("Changed the shape", (d) => void (d.canvas.height = h));
      await vi.advanceTimersByTimeAsync(500);
    }
    expect(saveTimeline).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(600);
    expect(saveTimeline).toHaveBeenCalledTimes(1);
    expect((saveTimeline.mock.calls[0][2] as Doc).canvas.height).toBe(1200);
    a.stop();
  });

  it("stops and asks when another window saved first", async () => {
    const s = createEditorStore(7, doc(), 3);
    saveTimeline.mockRejectedValue(new ApiError({ title: "Changed in another window", message: "", action: null, action_label: null, details: "", code: "edit_conflict" } as never, 409));
    const a = startAutosave(s, () => undefined, 1000);
    s.getState().edit("Changed the shape", (d) => void (d.canvas.height = 1080));
    await vi.advanceTimersByTimeAsync(1100);
    expect(s.getState().save).toBe("conflict");
    s.getState().edit("Changed the shape", (d) => void (d.canvas.height = 1350));
    await vi.advanceTimersByTimeAsync(5000);
    expect(saveTimeline).toHaveBeenCalledTimes(1);
    a.stop();
  });
});
