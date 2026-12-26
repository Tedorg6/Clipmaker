// The Audio drawer: two tabs, Music (your own songs) and Sound effects (the built-in ones and your own).
import { useState } from "react";
import { TabPanel, Tabs } from "../ui";
import MusicDrawer from "./MusicDrawer";
import type { PreviewEngine } from "./preview/engine";
import SoundsDrawer from "./SoundsDrawer";
import type { EditorStore } from "./store";

type Tab = "music" | "sounds";
let lastTab: Tab = "music"; // the drawer opens on the tab you used last

export default function AudioDrawer({ store, engine, projectId, hasSpeech }: { store: EditorStore; engine: PreviewEngine | null; projectId: number; hasSpeech: boolean }) {
  const [tab, setTab] = useState<Tab>(lastTab);
  const choose = (t: Tab) => {
    lastTab = t;
    setTab(t);
  };
  return (
    <div>
      <Tabs label="Audio" idPrefix="audio" value={tab} onChange={choose} className="mx-4 mt-1"
        tabs={[{ id: "music", label: "Music" }, { id: "sounds", label: "Sound effects" }]} />
      <TabPanel id="music" idPrefix="audio" value={tab} className="focus-visible:outline-none">
        <MusicDrawer store={store} engine={engine} projectId={projectId} hasSpeech={hasSpeech} />
      </TabPanel>
      <TabPanel id="sounds" idPrefix="audio" value={tab} className="focus-visible:outline-none">
        <SoundsDrawer store={store} engine={engine} projectId={projectId} />
      </TabPanel>
    </div>
  );
}
