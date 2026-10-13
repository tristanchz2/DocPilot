import React from "react";
import type { PendingChanges, RequirementVersion } from "../../types";
import { apiRequest } from "../../api/client";

const EVENT = "requirements:changed";

export function notifyRequirementsChanged() {
  window.dispatchEvent(new Event(EVENT));
}

export function useRequirementsChanged(handler: () => void) {
  React.useEffect(() => {
    window.addEventListener(EVENT, handler);
    return () => window.removeEventListener(EVENT, handler);
  }, [handler]);
}

export function describeChanges(pending: PendingChanges): string {
  const parts: string[] = [];
  const { decisions, notes, requirements, relations } = pending.counts;
  if (decisions) parts.push(`${decisions} decision${decisions === 1 ? "" : "s"}`);
  if (notes) parts.push(`${notes} note${notes === 1 ? "" : "s"}`);
  if (requirements) parts.push(`${requirements} requirement${requirements === 1 ? "" : "s"} from files`);
  if (relations) parts.push(`${relations} relation${relations === 1 ? "" : "s"}`);
  return parts.join(" · ");
}

export function usePendingChanges(projectId: number) {
  const [pending, setPending] = React.useState<PendingChanges | null>(null);

  const reload = React.useCallback(async () => {
    if (!projectId) return;
    try {
      setPending(await apiRequest<PendingChanges>(`/api/projects/${projectId}/requirements/changes`));
    } catch {
      setPending(null);
    }
  }, [projectId]);

  React.useEffect(() => {
    reload();
  }, [reload]);
  useRequirementsChanged(reload);

  const commit = React.useCallback(
    async (label: string) => {
      const version = await apiRequest<RequirementVersion>(`/api/projects/${projectId}/requirements/changes/commit`, {
        method: "POST",
        body: JSON.stringify({ label }),
      });
      notifyRequirementsChanged();
      return version;
    },
    [projectId]
  );

  const discard = React.useCallback(async () => {
    const next = await apiRequest<PendingChanges>(`/api/projects/${projectId}/requirements/changes/discard`, { method: "POST" });
    setPending(next);
    notifyRequirementsChanged();
    return next;
  }, [projectId]);

  return { pending, reload, commit, discard };
}
