import { useMutation, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { Alert, Button, ErrorState, Loading, Switch } from "@kaleido/design-system";
import type { ReactNode } from "react";
export type Status = {
  restore_failed?: string[];
  version: string;
  database: boolean;
  prisma: boolean;
  prisma_configured?: boolean;
  prisma_reason: keyof typeof prismaReasons | null;
  prisma_targets?: { resolved: number; waiting: number; reason: string } | null;
  prisma_events?: { streams: number; reason: string } | null;
  home_assistant: boolean;
  sending: boolean;
  mcp_actions?: boolean;
  configuration_error: boolean;
  configuration_reason: keyof typeof configurationReasons | null;
  catalog: string[];
  changed_actions: string[];
  removed_actions: string[];
  action_users?: Record<string, string[]>;
};
export const configurationReasons = {
  database_unreachable:
    "Kaleido erreicht PostgreSQL nicht. Prüfe Host, Port und Firewall vom Home-Assistant-Netz aus.",
  database_tls:
    "Die TLS-Prüfung der Datenbank ist fehlgeschlagen. Hinterlege postgres_ca oder setze postgres_sslmode auf require.",
  database_auth:
    "PostgreSQL hat die Anmeldung abgelehnt. Prüfe postgres_user, postgres_password und die Zugriffsregel für die App.",
  database_missing:
    "Die Datenbank oder die Rolle fehlt in PostgreSQL. Prüfe postgres_database und postgres_user und lege fehlende Einträge an.",
  database_migration:
    "Kaleido konnte das Datenbankschema nicht vorbereiten. Prüfe die Rechte der Rolle und ob die Datenbank zur Kaleido-Version passt.",
  plugin_install:
    "Kaleido konnte ein Plugin nicht installieren. Prüfe Quelle, Version und SDK-Kompatibilität.",
  plugin_database:
    "Kaleido konnte die Datenbank eines Plugins nicht vorbereiten. Prüfe die Schemarechte und die Kompatibilität der Plugin-Version.",
  options_invalid:
    "Die App-Optionen sind ungültig. Prüfe die Werte in der App-Konfiguration, speichere sie und starte Kaleido neu.",
  prisma_credentials_invalid:
    "Token oder Installations-ID enthält ungültige Zeichen. Kopiere beide Werte ohne Leerzeichen oder Zeilenumbrüche innerhalb der Werte.",
  connectors_not_configured:
    "Verbinde zuerst die Datenbank. Öffne dazu „Plugins“ und wähle „Verbindung testen“.",
};
export const prismaReasons = {
  address_unreachable:
    "Kaleido erreicht die Prisma-Adresse nicht. Prüfe den App-Hostnamen und Port 8787.",
  token_rejected:
    "Prisma hat den Token abgelehnt. Prüfe den Consumer-Token. Kaleido versucht es nach 60 Sekunden erneut.",
  installation_mismatch:
    "Die Installations-ID passt nicht zu dieser Prisma-Instanz. Prüfe Adresse und Installations-ID.",
  connecting: "Kaleido baut die Verbindung zu Prisma auf oder stellt sie wieder her.",
  publication_unconfirmed:
    "Prisma meldet die Veröffentlichung als nicht bestätigt. Prüfe den Status in Prisma.",
  waiting_snapshot: "Kaleido wartet auf den ersten bestätigten Stand von Prisma.",
  snapshot_confirmed: "Verbunden.",
};
export const targetReasons: Record<string, string> = {
  targets_waiting: "Kaleido fragt die Ziele der Lampen bei Prisma ab.",
  target_token_missing:
    "Für die Ziele der Lampen fehlt ein Schlüssel. Ergänze prisma_target_read_token (ab Prisma 2.0) oder prisma_admin_token in den App-Optionen.",
  target_token_rejected:
    "Prisma lehnt den Schlüssel für die Lampenziele ab. Prüfe prisma_target_read_token, ohne ihn prisma_admin_token. Kaleido versucht es nach 60 Sekunden erneut.",
  target_unreachable: "Kaleido erreicht Prisma für die Zielabfrage nicht und versucht es erneut.",
  target_rate_limited: "Prisma begrenzt die Abfragen. Kaleido wartet und versucht es erneut.",
  target_revision_conflict: "Prisma stellt gerade um. Kaleido wartet auf die nächste Veröffentlichung.",
  target_refused:
    "Prisma kennt mindestens eine ausgewählte Lampe nicht. Prüfe die Auswahl in den Plugin-Einstellungen.",
  target_answer_invalid:
    "Prisma hat unerwartet geantwortet. Kaleido versucht es nach 60 Sekunden erneut.",
  target_exposed:
    "Mindestens eine Lampe bleibt zu, weil ihre Daten das physische Ziel nennen. Prüfe den Vertrag in Prisma.",
};
export const eventReasons: Record<string, string> = {
  events_idle: "Kaleido wartet auf einen bestätigten Stand von Prisma.",
  events_token_rejected:
    "Prisma lehnt den Token ab. Prüfe prisma_token. Kaleido versucht es nach 60 Sekunden erneut.",
  events_unreachable: "Kaleido erreicht Prisma für Ereignisse nicht und versucht es erneut.",
  events_rate_limited: "Prisma begrenzt die Abfragen. Kaleido wartet und versucht es erneut.",
  events_stream_refused:
    "Prisma kennt mindestens einen Bewegungsvertrag nicht. Prüfe, ob er aktiv ist und den Typ presence.hallway hat.",
  events_answer_invalid:
    "Prisma hat unerwartet geantwortet. Kaleido versucht es nach 20 Sekunden erneut.",
  events_not_stored: "Kaleido kann Ereignisse gerade nicht speichern und versucht es erneut.",
};
export type Plugin = {
  id: string;
  version: string;
  state: keyof typeof states;
  faults: number;
  guarded?: string[];
  guard_labels?: Record<string, string>;
  settings?: boolean;
  link_info?: boolean;
  icon?: boolean;
  view?: { standalone?: boolean; title: string; design_system_version: string } | null;
  activity?: boolean;
  dashboard?: Record<string, { label: string; display: "status" | "progress" | "timeline" }>;
  actions: Record<string, string[]>;
};
export type Owner = {
  name?: string | null;
  entity: string;
  owner: string;
  only_on: boolean;
};
export type Entry = {
  id: number;
  at: string;
  kind: keyof typeof kinds;
  plugin: string;
  payload: Record<string, unknown>;
};

export const states = { setup: "Einrichtung", active: "Aktiv", paused: "Pausiert", faulted: "Gestört" };
export const kinds = {
  decision: "Entscheidung",
  attempt: "Versuch",
  execution: "Ausführung",
  feedback: "Rückmeldung",
  worker: "Worker",
};
export const outcomes: Record<string, string> = {
  sent: "Gesendet",
  rejected: "Abgelehnt",
  unknown_outcome: "Ausgang unbekannt",
  no_authority: "Keine Hoheit",
  paused: "Nicht gesendet, pausiert",
  suppressed: "Unterdrückt",
  accepted: "Angemeldet",
  unknown_result: "Unbekannt",
};

export async function request<T>(path: string, enabled?: boolean): Promise<T> {
  const options =
    enabled === undefined
      ? undefined
      : {
          method: "PUT",
          headers: { "Content-Type": "application/json", "X-Kaleido-Request": "1" },
          body: JSON.stringify({ enabled }),
        };
  const response = await fetch(new URL(`api/v1/${path}`, document.baseURI), options);
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

export function useData<T>(path: string) {
  return useQuery({
    queryKey: [path],
    queryFn: () => request<T>(path),
    retry: 1,
    refetchInterval: 3000,
  });
}

export function useJournalTrace(plugin: string, correlation: string, before?: number) {
  const match = new URLSearchParams({ plugin, correlation_id: correlation });
  const page = new URLSearchParams(match);
  if (before != null) page.set("before", String(before));
  return useQuery({
    queryKey: ["journal-trace", plugin, correlation, before],
    queryFn: async () => {
      const rows = await request<Entry[]>(`journal?${page}`);
      let decision = rows.find((row) => row.kind === "decision");
      if (!decision) {
        const original = await request<Entry[]>(`journal?${match}&kind=decision`);
        decision = original[0];
      }
      return { rows, decision };
    },
    retry: 1,
  });
}

export function Control({
  path,
  label,
  enabled,
  disabled,
}: {
  path: string;
  label: string;
  enabled: boolean;
  disabled?: boolean;
}) {
  const client = useQueryClient();
  const change = useMutation({
    networkMode: "always",
    mutationFn: (flag: boolean) => request(path, flag),
    onSuccess: () => client.invalidateQueries(),
  });

  return (
    <div className="control">
      <Switch
        aria-label={label}
        checked={enabled}
        disabled={disabled || change.isPending}
        onCheckedChange={(flag) => change.mutate(flag)}
      />
      {change.isPending && <span role="status">Speichert …</span>}
      {change.isError && (
        <ErrorState>
          {change.error.message === "409"
            ? "Aktivierung gesperrt. Prüfe den Prisma-Snapshot und mögliche doppelte Hoheitsansprüche."
            : "Die Änderung konnte nicht gespeichert werden."}
        </ErrorState>
      )}
    </div>
  );
}

export function Result<T>({
  query,
  children,
}: {
  query: UseQueryResult<T>;
  children: (data: T, stale: boolean) => ReactNode;
}) {
  const stale = query.isError || query.isPaused;
  const message = query.isPaused
    ? "Offline. Prüfe deine Verbindung."
    : "Die Daten sind gerade nicht verfügbar.";
  if (query.data === undefined && !stale) return <Loading />;
  return (
    <>
      {stale && (
        <Alert tone={query.data === undefined ? "error" : "warning"}>
          {message} {query.data !== undefined && "Letzter bekannter Stand, möglicherweise veraltet."}
          <Button
            variant="outline"
            className="ml-2"
            onClick={() => query.refetch()}
            loading={query.isFetching}
          >
            Erneut versuchen
          </Button>
        </Alert>
      )}
      {query.data !== undefined && children(query.data, stale)}
    </>
  );
}

/** A plugin's name in readable form; a plugin declares no display name of its own. */
export const pluginName = (id: string) =>
  id
    .split(/[_-]/)
    .filter(Boolean)
    .map((word) => word[0]?.toUpperCase() + word.slice(1))
    .join(" ");
export const ownerName = (owner: string) =>
  owner === "keiner" || owner === "none" ? "Niemand" : pluginName(owner.replace(/^kaleido:/, ""));
const domains: Record<string, string> = {
  light: "Licht",
  switch: "Schalter",
  input_boolean: "Schalter",
  fan: "Ventilator",
  cover: "Rollo",
  climate: "Heizung",
  media_player: "Abspielgerät",
  scene: "Szene",
  script: "Skript",
};
const verbs: Record<string, string> = {
  turn_on: "einschalten",
  turn_off: "ausschalten",
  toggle: "umschalten",
};
/** `light.turn_on` reads „Licht einschalten“; an unknown action stays as it is. */
export const actionName = (action: string) => {
  const [domain = "", verb = ""] = action.split(".");
  return domains[domain] && verbs[verb] ? `${domains[domain]} ${verbs[verb]}` : action;
};
