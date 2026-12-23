import { useEffect, useRef, useState } from "react";
import { api, toFriendly, type FriendlyError, type ProjectDetail } from "../api/client";

/** Live project state over server-sent events, with a normal fetch first. Survives refreshes. */
export function useProject(id: number) {
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [gone, setGone] = useState(false);
  const source = useRef<EventSource | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .project(id)
      .then((p) => alive && setProject(p))
      .catch((e) => {
        if (!alive) return;
        if ((e as { status?: number }).status === 404) setGone(true);
        else setError(toFriendly(e));
      });
    const es = new EventSource(`/api/projects/${id}/events`);
    source.current = es;
    es.onmessage = (ev) => {
      try {
        setProject(JSON.parse(ev.data));
        setError(null);
      } catch {
        /* ignore partial message */
      }
    };
    es.addEventListener("deleted", () => {
      setGone(true);
      es.close();
    });
    return () => {
      alive = false;
      es.close();
    };
  }, [id]);

  const refresh = async () => {
    try {
      setProject(await api.project(id));
    } catch (e) {
      setError(toFriendly(e));
    }
  };

  return { project, setProject, error, gone, refresh };
}
