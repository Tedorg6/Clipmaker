import { useState } from "react";
import { api, toFriendly, type ProjectDetail, type Rights } from "../api/client";
import { Segmented, toast } from "../ui";

const CHOICES: { value: Rights; label: string }[] = [
  { value: "mine", label: "Mine" },
  { value: "licensed", label: "Licensed to me" },
  { value: "not_mine", label: "Not mine" },
];

export const RIGHTS_WORDS: Record<Rights, string> = {
  unset: "You haven't said who owns this video yet.",
  mine: "You said this video is yours.",
  licensed: "You said this video is licensed to you.",
  not_mine: "You said this video isn't yours. Autopilot will never post it.",
};

/** Who owns the video (brief section 10.2). Posting warns without it; Autopilot needs Mine or Licensed to me. */
export function RightsSwitch({ project, onChange }: { project: ProjectDetail; onChange: () => void }) {
  const [value, setValue] = useState<Rights>(project.rights);
  const choose = async (v: Rights) => {
    const before = value;
    setValue(v);
    try {
      await api.setRights(project.id, v);
      onChange();
    } catch (e) {
      setValue(before);
      toast(toFriendly(e).title);
    }
  };
  return (
    <div className="mt-3 space-y-1">
      <Segmented label="Who owns this video?" size="sm" value={value} options={CHOICES} onChange={(v) => void choose(v)} />
      <p className="text-sm text-muted">
        {value === "unset"
          ? "Only post videos you own or have permission to use. Autopilot only posts videos marked Mine or Licensed to me."
          : RIGHTS_WORDS[value]}
      </p>
    </div>
  );
}
