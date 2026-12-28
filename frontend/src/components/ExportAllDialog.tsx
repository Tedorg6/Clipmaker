// Export all clips of a video at once, with one size, frame rate and quality. They join the export queue
// (the top bar shows them) and each is kept as a new version of its clip.
import { useState } from "react";
import { api, toFriendly, type ExportFrameRate, type ExportPreset, type ExportQuality, type FriendlyError } from "../api/client";
import { followExports } from "../hooks/useExports";
import { Button, Dialog, ErrorPanel, Segmented, toast } from "../ui";

export default function ExportAllDialog({ open, onClose, projectId, count }: { open: boolean; onClose: () => void; projectId: number; count: number }) {
  const [preset, setPreset] = useState<ExportPreset>("own");
  const [quality, setQuality] = useState<ExportQuality>("standard");
  const [fps, setFps] = useState<ExportFrameRate>("source");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<FriendlyError | null>(null);
  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const started = await api.exportAll(projectId, { preset, quality, fps });
      await followExports(started);
      onClose();
      toast(`Exporting ${started.length} ${started.length === 1 ? "clip" : "clips"}. The top bar shows how far along they are.`);
    } catch (e) {
      setError(toFriendly(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} wide title={`Export all ${count} clips`} onClose={onClose}
      actions={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={busy} onClick={() => void start()}>Export all clips</Button></>}>
      <div className="flex flex-col gap-5 text-paper">
        <Segmented label="Size" value={preset} onChange={setPreset} options={[
          { value: "own", label: "Each clip's own" },
          { value: "vertical", label: "9:16", title: "TikTok, Reels and Shorts, 1080 × 1920" },
          { value: "square", label: "1:1", title: "Square, 1080 × 1080" },
          { value: "portrait", label: "4:5", title: "Portrait, 1080 × 1350" },
          { value: "landscape", label: "16:9", title: "Landscape, 1920 × 1080" },
        ]} />
        <div className="grid gap-5 sm:grid-cols-2">
          <Segmented label="Frame rate" value={fps} onChange={setFps} options={[
            { value: "source", label: "Same" }, { value: "30", label: "30 fps" }, { value: "60", label: "60 fps" },
          ]} />
          <Segmented label="Quality" value={quality} onChange={setQuality} options={[
            { value: "draft", label: "Draft" }, { value: "standard", label: "Standard" }, { value: "high", label: "High" },
          ]} />
        </div>
        <p className="text-sm text-muted">Same keeps the video’s own frame rate, up to 60. Each is kept as a new version of its clip, so earlier ones can still be downloaded from the editor.</p>
        {error && <ErrorPanel compact error={error} onAction={() => void start()} />}
      </div>
    </Dialog>
  );
}
