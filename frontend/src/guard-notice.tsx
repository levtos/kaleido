import { Alert, Button } from "@kaleido/design-system";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { Plugin } from "./api";

export function GuardNotice({ plugin, stale }: { plugin: Plugin; stale: boolean }) {
  const cache = useQueryClient();
  const release = useMutation({
    mutationFn: async (resource: string) => {
      const path = `api/v1/plugins/${encodeURIComponent(plugin.id)}/guards/${encodeURIComponent(resource)}/release`;
      const response = await fetch(new URL(path, document.baseURI), {
        method: "POST",
        headers: { "X-Kaleido-Request": "1" },
      });
      if (!response.ok) throw Error();
    },
    onSuccess: () => cache.invalidateQueries({ queryKey: ["plugins"] }),
  });
  return (plugin.guarded ?? []).map((resource, index) => {
    const name = plugin.guard_labels?.[resource] ?? `Lampe ${index + 1}`;
    return (
      <Alert key={resource} tone="warning">
        <p>{resource === "__upgrade__"
          ? "Nach dem Versionswechsel schaltet dieses Plugin nichts. Sieh ins Journal und prüfe die Geräte."
          : `${name} ist gesperrt. Der letzte Schaltvorgang ist unklar.`}</p>
        <Button
          variant="outline"
          disabled={stale || release.isPending}
          onClick={() => {
            if (window.confirm("Hast du den aktuellen Zustand geprüft? Kaleido darf danach wieder schalten."))
              release.mutate(resource);
          }}
        >
          Wieder freigeben
        </Button>
        {release.isError && release.variables === resource && <p>Die Freigabe hat nicht geklappt. Lade den Stand neu.</p>}
      </Alert>
    );
  });
}
