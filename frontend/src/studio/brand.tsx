// The brand kit in the editor: its fonts head every font list, and its logo can be put on a clip in one click.
import { api, toFriendly, type RegistryEntry } from "../api/client";
import { useBrandKit } from "../hooks/useBrandKit";
import { toast } from "../ui";
import { refreshLibrary } from "./library";

/** Option values for brand fonts imported as files: choosing one copies it into this video's library first. */
export const BRAND_FONT = "brand:";

/** The brand kit's fonts, as the first group of a font list. A built-in one is the font itself (its id). */
export function BrandFontGroup({ fonts }: { fonts: RegistryEntry[] }) {
  const kit = useBrandKit();
  const list = (kit?.fonts ?? []).filter((f) => !f.builtin || fonts.some((r) => r.id === f.key));
  if (!list.length) return null;
  return (
    <optgroup label="My brand">
      {list.map((f) => (
        <option key={f.key} value={f.builtin ? f.key : `${BRAND_FONT}${f.key}`}>
          {f.family}
        </option>
      ))}
    </optgroup>
  );
}

/** Copy a brand font (or the logo: key "logo") into the project's library, once. Null if it failed (a message
 * was shown). */
export async function copyBrandFile(projectId: number, key: string): Promise<{ id: number; family: string } | null> {
  try {
    const a = await api.brandToProject(projectId, key);
    await refreshLibrary(projectId);
    return { id: a.id, family: a.family || a.name };
  } catch (e) {
    const f = toFriendly(e);
    toast(f.message ? `${f.title} ${f.message}` : f.title);
    return null;
  }
}
