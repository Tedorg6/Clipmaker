// Development only (npm run dev, then /styleguide): every token and component in one place, in both
// themes. Not part of the built app.
import { useState, type ReactNode } from "react";
import { Copy, Download, Film, Pencil, Redo2, Scissors, Trash2, Type, Undo2, MoreHorizontal } from "lucide-react";
import {
  Button,
  ColorPicker,
  Dialog,
  EmptyState,
  ErrorPanel,
  Field,
  IconButton,
  Input,
  Kbd,
  Menu,
  Notice,
  Panel,
  ProgressBar,
  Segmented,
  Select,
  Skeleton,
  Slider,
  Spinner,
  TabPanel,
  Tabs,
  TextArea,
  Toggle,
  toast,
} from "../ui";
import { CAPTION_HIGHLIGHT_DEFAULT, CAPTION_HIGHLIGHTS } from "../content/colors";
import { BestTimesGrid, BestTimesLegend, FindingChart } from "../components/InsightsCharts";
import { setThemeChoice, useThemeChoice, type ThemeChoice } from "../theme";
import LengthPicker from "../wheel/LengthPicker";
import type { ClipLength } from "../wheel/physics";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="border-t border-line py-8">
      <h2 className="font-display text-xl font-semibold">{title}</h2>
      <div className="mt-5">{children}</div>
    </section>
  );
}

function Swatch({ name, note }: { name: string; note?: string }) {
  return (
    <div className="flex items-center gap-3">
      <span className="h-10 w-10 shrink-0 rounded-md border border-line" style={{ background: `var(--${name})` }} />
      <span className="min-w-0">
        <span className="block text-sm font-semibold">--{name}</span>
        {note && <span className="block text-sm text-muted">{note}</span>}
      </span>
    </div>
  );
}

const TRACKS = [
  ["video", "Main video"],
  ["text", "Title"],
  ["captions", "Captions"],
  ["stickers", "Arrow"],
  ["audio", "Music"],
  ["effects", "Shake"],
] as const;

export default function Styleguide() {
  const theme = useThemeChoice();
  const [shape, setShape] = useState("9:16");
  const [size, setSize] = useState(100);
  const [duck, setDuck] = useState(true);
  const [color, setColor] = useState(CAPTION_HIGHLIGHT_DEFAULT);
  const [tab, setTab] = useState("text");
  const [dialog, setDialog] = useState(false);
  const [name, setName] = useState("");
  const [length, setLength] = useState<ClipLength>({ mode: "target", seconds: 30 });
  const [range, setRange] = useState<ClipLength>({ mode: "range", min: 20, max: 45 });

  return (
    <div className="mx-auto max-w-5xl px-4 py-10 sm:px-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-3xl font-semibold">Styleguide</h1>
          <p className="mt-2 text-base text-muted">Tokens and components. Development only.</p>
        </div>
        <Segmented<ThemeChoice>
          label="Theme"
          value={theme}
          onChange={setThemeChoice}
          options={[
            { value: "system", label: "System" },
            { value: "dark", label: "Dark" },
            { value: "light", label: "Light" },
          ]}
        />
      </div>

      <Section title="Surfaces and text">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Swatch name="bay" note="Page background" />
          <Swatch name="panel" note="Panels" />
          <Swatch name="raised" note="Raised controls, hover" />
          <Swatch name="line" note="Dividers" />
          <Swatch name="control-edge" note="Edges of inputs, 3 : 1" />
          <Swatch name="paper" note="Text" />
          <Swatch name="muted" note="Secondary text, 4.5 : 1" />
          <Swatch name="amber" note="Accent, focus, selection" />
          <Swatch name="amber-text" note="Small amber text" />
          <Swatch name="amber-fill" note="Primary buttons" />
          <Swatch name="danger" note="Errors" />
          <Swatch name="ok" note="Done" />
        </div>
      </Section>

      <Section title="Tracks">
        <div className="space-y-1.5 rounded-lg bg-panel p-3">
          {TRACKS.map(([k, label], i) => (
            <div key={k} className="flex h-9 items-center">
              <span className="w-20 shrink-0 text-sm text-muted">{k}</span>
              <div
                className="flex h-full items-center rounded-sm border-l-4 px-2 text-sm font-semibold"
                style={{ marginLeft: `${i * 6}%`, width: `${40 + (i % 3) * 12}%`, borderColor: `var(--track-${k})`, background: `color-mix(in srgb, var(--track-${k}) 22%, transparent)` }}
              >
                {label}
              </div>
            </div>
          ))}
        </div>
      </Section>

      <Section title="Type">
        <div className="space-y-3">
          <p className="font-display text-4xl font-semibold" style={{ fontStretch: "80%" }}>
            Turn a long video into clips
          </p>
          <p className="font-display text-3xl font-semibold">39 Results for my-long-talk</p>
          <p className="font-display text-2xl font-semibold">31 Section heading</p>
          <p className="font-display text-xl font-semibold">25 Panel heading</p>
          <p className="text-lg font-semibold">20 Card title in Atkinson Hyperlegible Next</p>
          <p className="text-base">16 Body text on pages. ClipMaker finds the best moments and makes them ready to post.</p>
          <p className="text-sm">14 Body text in panels and inspectors.</p>
          <p className="text-xs text-muted">12 Small print, only for secondary details.</p>
          <p className="tabular text-lg">
            Timecode 0:12.40 / 1:05.00 · 11:11.11 · 88:88.88
          </p>
        </div>
      </Section>

      <Section title="Radii">
        <div className="flex flex-wrap gap-4">
          <div className="flex h-16 w-28 items-center justify-center rounded-sm bg-raised text-sm">4 small</div>
          <div className="flex h-16 w-28 items-center justify-center rounded-md bg-raised text-sm">8 panels</div>
          <div className="flex h-16 w-28 items-center justify-center rounded-lg bg-raised text-sm">14 preview</div>
          <div className="flex h-16 w-28 items-center justify-center rounded-full bg-raised text-sm">Pill</div>
        </div>
      </Section>

      <Section title="Buttons">
        <div className="space-y-4">
          {(["lg", "md", "sm"] as const).map((s) => (
            <div key={s} className="flex flex-wrap items-center gap-3">
              <Button variant="primary" size={s} icon={Download}>
                Export clip
              </Button>
              <Button size={s} icon={Pencil}>
                Edit
              </Button>
              <Button variant="quiet" size={s}>
                Cancel
              </Button>
              <Button variant="danger" size={s} icon={Trash2}>
                Delete
              </Button>
            </div>
          ))}
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="primary" busy>
              Exporting
            </Button>
            <Button disabled>Disabled</Button>
            <IconButton label="Undo" shortcut="Ctrl Z" icon={Undo2} />
            <IconButton label="Redo" shortcut="Ctrl Shift Z" icon={Redo2} />
            <IconButton label="Split" shortcut="S" icon={Scissors} />
            <IconButton label="Add text" shortcut="T" icon={Type} pressed />
            <IconButton label="Copy" icon={Copy} variant="secondary" />
            <span className="text-sm text-muted">
              Keys look like <Kbd>S</Kbd> and <Kbd>Ctrl Z</Kbd>
            </span>
          </div>
        </div>
      </Section>

      <Section title="Inputs">
        <div className="grid gap-6 sm:grid-cols-2">
          <Field label="Clip title" hint="Shown above the clip and used for the file name.">
            {(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} placeholder="Quarter of the brothels" />}
          </Field>
          <Field label="Video link" error="That doesn't look like a video link. It should start with https://">
            {(p) => <Input {...p} defaultValue="not a link" />}
          </Field>
          <Field label="Language of the videos">
            {(p) => (
              <Select {...p} defaultValue="auto">
                <option value="auto">Detect automatically</option>
                <option value="en">English</option>
                <option value="es">Spanish</option>
              </Select>
            )}
          </Field>
          <Field label="Note for this marker">{(p) => <TextArea {...p} placeholder="Laugh here" />}</Field>
        </div>
      </Section>

      <Section title="Choices">
        <div className="grid gap-8 sm:grid-cols-2">
          <Segmented
            label="Shape"
            value={shape}
            onChange={setShape}
            options={[
              { value: "9:16", label: "Tall" },
              { value: "1:1", label: "Square" },
              { value: "4:5", label: "Portrait" },
              { value: "16:9", label: "Wide" },
            ]}
          />
          <Slider label="Size" value={size} onChange={setSize} min={60} max={160} step={5} defaultValue={100} unit="%" format={(v) => `${v} percent`} />
          <Toggle label="Make quieter when people talk" hint="Music drops under speech and comes back up after." checked={duck} onChange={setDuck} />
          <ColorPicker label="Word being said" value={color} swatches={CAPTION_HIGHLIGHTS} onChange={setColor} />
        </div>
      </Section>

      <Section title="Tabs and menus">
        <Tabs
          label="Inspector"
          idPrefix="sg"
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "text", label: "Text", icon: Type },
            { id: "style", label: "Style" },
            { id: "position", label: "Position" },
            { id: "timing", label: "Timing" },
          ]}
        />
        {["text", "style", "position", "timing"].map((id) => (
          <TabPanel key={id} id={id} idPrefix="sg" value={tab} className="py-4 text-base text-muted">
            The {id} settings of the selected item.
          </TabPanel>
        ))}
        <div className="mt-2 flex flex-wrap gap-3">
          <Menu
            items={[
              { label: "Rename", icon: Pencil, onSelect: () => toast("Rename") },
              { label: "Duplicate", icon: Copy, shortcut: "Ctrl D", onSelect: () => toast("Duplicated") },
              { label: "Download", icon: Download, onSelect: () => toast("Downloading") },
              { label: "Delete", icon: Trash2, danger: true, onSelect: () => toast("Deleted") },
            ]}
            trigger={(p) => (
              <button {...p} type="button" className="inline-flex h-10 items-center gap-2 rounded-md border border-line bg-raised px-4 text-sm font-semibold hover:bg-line">
                <MoreHorizontal aria-hidden size={18} /> More
              </button>
            )}
          />
          <Button onClick={() => setDialog(true)}>Open a dialog</Button>
          <Button onClick={() => toast("Exported", { label: "Show", onClick: () => undefined })}>Show a toast</Button>
        </div>
        <Dialog
          open={dialog}
          title="Delete this video?"
          onClose={() => setDialog(false)}
          actions={
            <>
              <Button variant="quiet" onClick={() => setDialog(false)}>
                Keep it
              </Button>
              <Button variant="danger" onClick={() => setDialog(false)}>
                Delete
              </Button>
            </>
          }
        >
          Its clips and edits are deleted too. This can't be undone.
        </Dialog>
      </Section>

      <Section title="Length wheel">
        <div className="flex flex-wrap gap-x-12 gap-y-8">
          <LengthPicker value={length} onChange={setLength} />
          <LengthPicker value={range} onChange={setRange} title="As a range" />
        </div>
      </Section>

      <Section title="Progress and loading">
        <div className="grid gap-6 sm:grid-cols-2">
          <div className="space-y-3">
            <ProgressBar value={0.42} label="Making clips" />
            <ProgressBar value={0.8} label="Exporting" size="sm" />
            <Spinner label="Working" />
          </div>
          <div className="space-y-2">
            <Skeleton className="h-28 w-full rounded-md" />
            <Skeleton className="h-4 w-2/3" />
            <Skeleton className="h-4 w-1/3" />
          </div>
        </div>
      </Section>

      <Section title="Insights charts">
        <p className="mb-4 max-w-prose text-sm text-muted">
          Example numbers, to show the charts. Blue is above your usual, orange below it, gray about the same; the softer
          step marks a finding that is only an early signal. Every bar and square has its words beside it, in a tooltip
          and in a table.
        </p>
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="rounded-lg bg-panel p-5">
            <FindingChart
              finding={{
                id: "length",
                title: "Clip length",
                summary: "Likely: under 20 s did 26% above your usual (10 posts).",
                options: [
                  { value: "under 20 s", posts: 10, effect: 0.26, effect_words: "26% above your usual", confidence: "medium" },
                  { value: "20 to 40 s", posts: 12, effect: 0.02, effect_words: "about the same as your usual", confidence: "low" },
                  { value: "40 to 60 s", posts: 9, effect: -0.12, effect_words: "12% below your usual", confidence: "low" },
                  { value: "over 60 s", posts: 5, effect: -0.31, effect_words: "31% below your usual", confidence: "low" },
                ],
              }}
            />
          </div>
          <div className="rounded-lg bg-panel p-5">
            <BestTimesGrid
              days={["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]}
              blocks={["midnight to 4 am", "4 am to 8 am", "8 am to noon", "noon to 4 pm", "4 pm to 8 pm", "8 pm to midnight"]}
              data={{
                platform: "youtube",
                name: "YouTube Shorts",
                posts: 6,
                best_words: "Best so far: Fridays 4 pm to 8 pm, 2.2× your usual (2 posts).",
                cells: [
                  { day: 4, block: 4, posts: 2, score: 2.2, score_words: "2.2× your usual", words: "Fri 4 pm to 8 pm: 2.2× your usual (2 posts)" },
                  { day: 1, block: 2, posts: 1, score: 0.45, score_words: "0.5× your usual", words: "Tue 8 am to noon: 0.5× your usual (1 post)" },
                  { day: 2, block: 5, posts: 1, score: 1.0, score_words: "about your usual", words: "Wed 8 pm to midnight: about your usual (1 post)" },
                  { day: 5, block: 3, posts: 1, score: 1.4, score_words: "1.4× your usual", words: "Sat noon to 4 pm: 1.4× your usual (1 post)" },
                  { day: 6, block: 1, posts: 1, score: 0.7, score_words: "0.7× your usual", words: "Sun 4 am to 8 am: 0.7× your usual (1 post)" },
                ],
              }}
            />
            <div className="mt-4">
              <BestTimesLegend />
            </div>
          </div>
        </div>
      </Section>

      <Section title="Messages">
        <div className="space-y-4">
          <Notice>Use videos you own or have permission to use.</Notice>
          <Notice tone="ok">Everything needed is working.</Notice>
          <ErrorPanel
            error={{
              code: "bot_check",
              title: "YouTube wants to check this computer.",
              message: "It asked this computer to sign in, which ClipMaker doesn't do. Try again later, or download the video yourself and drop the file here.",
              action: "retry",
              action_label: "Try again",
              details: "ERROR: [youtube] hUYP14z7zOQ: Sign in to confirm you're not a bot.",
            }}
            onAction={() => toast("Trying again")}
          />
          <EmptyState title="No videos yet" action={<Button variant="primary" icon={Film}>Make clips</Button>}>
            Paste a link or drop a file on the start page, and your videos will show up here.
          </EmptyState>
          <Panel>
            <p className="text-base">A panel: a plain surface, one step up from the page.</p>
          </Panel>
        </div>
      </Section>
    </div>
  );
}
