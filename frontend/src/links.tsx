import {
  Alert,
  Button,
  ErrorState,
  Loading,
  PageHeader,
  SettingsGroup,
  SettingsRow,
  Select,
} from "@kaleido/design-system";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { type Plugin, pluginName } from "./api";

const labels = {
  connected: "Verbunden",
  suggestion: "Vorschlag",
  missing: "Fehlt",
  mismatch: "Passt nicht",
  unassigned: "Nicht zugeordnet",
  inactive: "Ausgeschaltet",
  error: "Gestört",
};
export type LinkRow = {
  actual_kind?: string | null;
  missing_fields?: string[];
  key: string;
  label: string;
  displayName?: string | null;
  members?: string[];
  status: keyof typeof labels;
  required: boolean;
  automatic?: boolean;
  choice: string | null;
  selected: string | null;
  suggestion: string | null;
  value: unknown;
  kind: string | null;
  options: { id: string; name: string; members?: string[] }[];
};
type Page = { ready: boolean; revision: number; rows: LinkRow[] };
const endpoint = (id: string) =>
  new URL(`api/v1/plugins/${encodeURIComponent(id)}/links`, document.baseURI);
const keyFor = (p: Plugin) => ["links", p.id, p.version];

export function useLinks(plugin: Plugin, enabled = true) {
  return useQuery<Page>({
    queryKey: keyFor(plugin),
    enabled,
    queryFn: async ({ signal }) => {
      const response = await fetch(endpoint(plugin.id), { signal, cache: "no-store" });
      if (!response.ok) throw Error();
      return response.json();
    },
    retry: false,
    refetchInterval: 5000,
  });
}

function value(item: unknown) {
  if (typeof item === "boolean") return item ? "Ja" : "Nein";
  if (item == null) return "Unbekannt";
  if (Array.isArray(item)) return item.join(", ") || "Leer";
  return typeof item === "string" ? item : JSON.stringify(item);
}

export function Links({ plugin, stale }: { plugin: Plugin; stale: boolean }) {
  const cache = useQueryClient();
  const query = useLinks(plugin);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const data = query.data;
  if (!data)
    return query.isPending ? (
      <Loading />
    ) : (
      <ErrorState>
        Verknüpfungen sind nicht erreichbar.{" "}
        <Button onClick={() => query.refetch()}>Erneut versuchen</Button>
      </ErrorState>
    );
  const disabled = stale || busy || query.isError || query.isPaused;
  async function save(changes: Record<string, string | null>) {
    if (!data || disabled) return;
    setBusy(true);
    setMessage("");
    try {
      const answer = await fetch(endpoint(plugin.id), {
        method: "PUT",
        headers: { "X-Kaleido-Request": "1", "Content-Type": "application/json" },
        body: JSON.stringify({ revision: data.revision, changes }),
      });
      if (!answer.ok) {
        setMessage(
          answer.status === 409
            ? "Die Auswahl wurde inzwischen geändert. Prüfe den neuen Stand."
            : "Diese Auswahl passt nicht mehr. Prüfe den neuen Stand.",
        );
        await query.refetch();
        return;
      }
      await cache.cancelQueries({ queryKey: keyFor(plugin) });
      cache.setQueryData(keyFor(plugin), await answer.json());
      setMessage("Verknüpfungen gespeichert.");
    } catch {
      setMessage("Speichern konnte nicht bestätigt werden. Prüfe den aktuellen Stand.");
      await query.refetch();
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageHeader
        title="Verknüpfungen"
        description={`${pluginName(plugin.id)} · Deine Auswahl gilt sofort. Eindeutige Angaben wählt Kaleido für dich.`}
      />
      {(!data.ready || stale || query.isError || query.isPaused) && (
        <Alert tone="warning">Die Verbindung ist unterbrochen. Angaben können fehlen.</Alert>
      )}
      <div role="status">{message}</div>
      {!data.rows.length && <p>Dieses Plugin benötigt keine Verknüpfungen.</p>}
      {[false, true].map((color) => {
        const rows = data.rows.filter(
          (row) => row.key.startsWith("color:") === color && !row.key.startsWith("lightgroup.slot_"),
        );
        return (
          rows.length > 0 && (
            <SettingsGroup key={String(color)} title={color ? "Farbquellen" : "Angaben aus Prisma"}>
              {rows.map((row) => {
                const selected = row.options.find((x) => x.id === row.selected)?.name ?? row.selected;
                return (
                  <SettingsRow
                    key={row.key}
                    label={row.label}
                    description={
                      <span style={{ overflowWrap: "anywhere" }}>
                        {row.required ? "Nötig" : "Optional"} · {labels[row.status]}
                        {selected && <> · {selected}</>}
                        {!color && row.status === "connected" && <> · Wert {value(row.value)}</>}
                        {!color && row.status === "mismatch" && (
                          <>
                            {row.kind && (
                              <>
                                {" "}
                                · Erwartet: {row.kind}. Prisma meldet{" "}
                                {row.actual_kind ?? "keinen Vertragstyp"}.
                              </>
                            )}
                            {!!row.missing_fields?.length && (
                              <> · Fehlende Angaben: {row.missing_fields.join(", ")}.</>
                            )}
                          </>
                        )}
                        {row.automatic && <> · Automatisch gewählt</>}
                        {row.status === "suggestion" && !row.suggestion && (
                          <> · Mehrere passen. Wähle einen Vertrag aus.</>
                        )}
                      </span>
                    }
                  >
                    <div
                      style={{ display: "grid", gap: 8, width: "22rem", maxWidth: "100%", minWidth: 0 }}
                    >
                      <Select
                        aria-label={row.label}
                        value={row.choice ?? ""}
                        disabled={disabled || (!color && !data.ready)}
                        style={{ minHeight: 44, width: "100%", minWidth: 0 }}
                        onChange={(event) => save({ [row.key]: event.target.value || null })}
                      >
                        <option value="">
                          {color ? "Vorgabe aus den App-Einstellungen" : "Automatisch wählen"}
                        </option>
                        {row.choice && !row.options.some((x) => x.id === row.choice) && (
                          <option disabled value={row.choice}>
                            {row.choice}
                          </option>
                        )}
                        {row.options.map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.name}
                          </option>
                        ))}
                      </Select>
                    </div>
                  </SettingsRow>
                );
              })}
            </SettingsGroup>
          )
        );
      })}
    </>
  );
}
