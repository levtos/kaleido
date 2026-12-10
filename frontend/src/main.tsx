import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Panel, Toggle } from "@kaleido/design-system";
import { useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

const pages = { status: "Status", plugins: "Plugins", authority: "Hoheitsliste", journal: "Journal" } as const;
type Page = keyof typeof pages;
type Status = {
  version: string;
  database: boolean;
  prisma: boolean;
  prisma_reason: keyof typeof prismaReasons | null;
  home_assistant: boolean;
  sending: boolean;
  configuration_error: boolean;
  configuration_reason: keyof typeof configurationReasons | null;
  catalog: string[];
  changed_actions: string[];
  removed_actions: string[];
};
const configurationReasons = {
  database_unreachable: "Kaleido erreicht PostgreSQL nicht. Prüfe Host, Port und Firewall vom Home-Assistant-Netz aus.",
  database_tls: "Die TLS-Prüfung der Datenbank ist fehlgeschlagen. Hinterlege postgres_ca oder setze postgres_sslmode auf require.",
  database_auth: "PostgreSQL hat die Anmeldung abgelehnt. Prüfe postgres_user, postgres_password und die Zugriffsregel für die App.",
  database_missing: "Die Datenbank oder die Rolle fehlt in PostgreSQL. Prüfe postgres_database und postgres_user und lege fehlende Einträge an.",
  database_migration: "Kaleido konnte das Datenbankschema nicht vorbereiten. Prüfe die Rechte der Rolle und ob die Datenbank zur Kaleido-Version passt.",
  plugin_install: "Kaleido konnte ein Plugin nicht installieren. Prüfe Quelle, Version und SDK-Kompatibilität.",
  plugin_database: "Kaleido konnte die Datenbank eines Plugins nicht vorbereiten. Prüfe die Schemarechte und die Kompatibilität der Plugin-Version.",
  options_invalid: "Die App-Optionen sind ungültig. Prüfe die Werte in der App-Konfiguration, speichere sie und starte Kaleido neu.",
  prisma_credentials_invalid: "Token oder Installations-ID enthält ungültige Zeichen. Kopiere beide Werte ohne Leerzeichen oder Zeilenumbrüche innerhalb der Werte.",
  connectors_not_configured: "Die Verbindungsdaten sind unvollständig. Ergänze die PostgreSQL- und Prisma-Daten in den App-Optionen und prüfe den Supervisor-Zugang.",
};
const prismaReasons = {
  address_unreachable: "Kaleido erreicht die Prisma-Adresse nicht. Prüfe den App-Hostnamen und Port 8787.",
  token_rejected: "Prisma hat den Token abgelehnt. Prüfe den Consumer-Token. Kaleido versucht es nach 60 Sekunden erneut.",
  installation_mismatch: "Die Installations-ID passt nicht zu dieser Prisma-Instanz. Prüfe Adresse und Installations-ID.",
  connecting: "Kaleido baut die Verbindung zu Prisma auf oder stellt sie wieder her.",
  publication_unconfirmed: "Prisma meldet die Veröffentlichung als nicht bestätigt. Prüfe den Status in Prisma.",
  waiting_snapshot: "Kaleido wartet auf den ersten bestätigten Snapshot dieser Verbindung.",
  snapshot_confirmed: "Verbunden, Snapshot bestätigt.",
};
type Plugin = { id: string; version: string; state: keyof typeof states; faults: number; actions: Record<string, string[]> };
type Owner = { entity: string; owner: string; only_on: boolean };
type Entry = { id: number; at: string; kind: keyof typeof kinds; plugin: string; payload: Record<string, unknown> };

const states = { setup: "Einrichtung", active: "Aktiv", paused: "Pausiert", faulted: "Gestört" };
const kinds = { decision: "Entscheidung", execution: "Ausführung", feedback: "Rückmeldung", worker: "Worker" };
const outcomes: Record<string, string> = {
  sent: "Gesendet", rejected: "Abgelehnt", unknown_outcome: "Ausgang unbekannt",
  no_authority: "Keine Hoheit", paused: "Nicht gesendet, pausiert", suppressed: "Unterdrückt",
  accepted: "Angemeldet", unknown_result: "Unbekannt",
};

async function request<T>(path: string, enabled?: boolean): Promise<T> {
  const options = enabled === undefined ? undefined : {
    method: "PUT",
    headers: { "Content-Type": "application/json", "X-Kaleido-Request": "1" },
    body: JSON.stringify({ enabled }),
  };
  const response = await fetch(new URL("api/v1/" + path, document.baseURI), options);
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

function useData<T>(path: string) {
  return useQuery({ queryKey: [path], queryFn: () => request<T>(path), refetchInterval: 3000 });
}

function Control({ path, label, enabled, disabled }: { path: string; label: string; enabled: boolean; disabled?: boolean }) {
  const client = useQueryClient();
  const change = useMutation({
    mutationFn: (flag: boolean) => request(path, flag),
    onSuccess: () => client.invalidateQueries(),
  });
  return <>
    <Toggle label={label} checked={enabled} disabled={disabled || change.isPending} onChange={(flag) => change.mutate(flag)} />
    {change.isError && <p role="alert">{change.error.message === "409"
      ? "Aktivierung gesperrt. Prüfe den Prisma-Snapshot und mögliche doppelte Hoheitsansprüche."
      : "Die Änderung konnte nicht gespeichert werden."}</p>}
  </>;
}

function StatusPage() {
  const query = useData<Status>("status");
  const status = query.data;
  if (!status) return <Loading error={query.isError} />;
  const waitingForDatabase = "Nicht gestartet: Datenbank fehlt";
  const configurationMessage = status.configuration_reason
    ? configurationReasons[status.configuration_reason]
    : undefined;
  return <>
    <Panel title="Verbindungen">
      <dl>
        <dt>Version</dt><dd>{status.version}</dd>
        <dt>Datenbank</dt><dd>{status.database ? "Verbunden" : "Nicht verfügbar"}</dd>
        <dt>Prisma</dt><dd>{!status.database ? waitingForDatabase : prismaReasons[status.prisma_reason ?? "connecting"]}</dd>
        <dt>Home Assistant</dt><dd>{!status.database ? waitingForDatabase : status.home_assistant ? "Aktionskatalog bereit" : "Aktionskatalog nicht verfügbar"}</dd>
      </dl>
      {status.configuration_error && <p role="alert">{configurationMessage ?? "Prüfe die App-Optionen und das App-Protokoll."}</p>}
    </Panel>
    <Panel title="Testbetrieb">
      <p>Gib nur eine ausdrücklich vorgesehene Testentität frei.</p>
      <Control path="sending" enabled={status.sending} disabled={!status.database} label="Globale Sendefreigabe" />
    </Panel>
    <Panel title="Aktionskatalog">
      <details><summary>Verfügbare Aktionen ({status.catalog.length})</summary><ul>{status.catalog.map(action => <li key={action}>{action}</li>)}</ul></details>
      <p>Geändert und gesperrt: {status.changed_actions.join(", ") || "Keine"}</p>
      <p>Entfernt: {status.removed_actions.join(", ") || "Keine"}</p>
    </Panel>
  </>;
}

function PluginsPage() {
  const query = useData<Plugin[]>("plugins");
  if (!query.data) return <Loading error={query.isError} />;
  if (!query.data.length) return <p>Du hast noch kein Plugin eingerichtet.</p>;
  return query.data.map(plugin =>
    <Panel key={plugin.id} title={plugin.id}>
      <p>{states[plugin.state]} · Version {plugin.version} · Störungen: {plugin.faults}</p>
      <Control path={`plugins/${encodeURIComponent(plugin.id)}/active`} label="Plugin aktivieren oder pausieren"
        enabled={plugin.state === "active" || plugin.state === "faulted"} />
      <dl>{Object.entries(plugin.actions).map(([resource, actions]) =>
        <div key={resource}><dt>{resource}</dt><dd>{actions.join(", ")}</dd></div>)}</dl>
    </Panel>);
}

function AuthorityPage() {
  const query = useData<Owner[]>("authority");
  if (!query.data) return <Loading error={query.isError} />;
  return <Panel title="Freigaben">
    {query.data.length === 0 ? <p>Die Hoheitsliste ist leer. Standard ist „keiner“.</p> :
      <dl>{query.data.map(owner =>
        <div key={owner.entity}><dt>{owner.entity}</dt><dd>{owner.owner}{owner.only_on ? " · Nur einschalten" : ""}</dd></div>)}</dl>}
  </Panel>;
}

function JournalPage() {
  const [before, setBefore] = useState<number>();
  const query = useData<Entry[]>(before ? `journal?before=${before}` : "journal");
  if (!query.data) return <Loading error={query.isError} />;
  return <Panel title="Letzte Einträge">
    {query.data.length === 0 && <p>Für diesen Zeitraum liegen keine Einträge vor.</p>}
    {query.data.map(entry =>
      <details key={entry.id}>
        <summary>{kinds[entry.kind]} · {entry.plugin}
          {entry.payload.execution ? ` · ${outcomes[String(entry.payload.execution)] ?? ""}` : ""}</summary>
        <p><time dateTime={entry.at}>{new Date(entry.at).toLocaleString("de-DE", { timeZone: "Europe/Berlin" })}</time></p>
        <pre>{JSON.stringify(entry.payload, null, 2)}</pre>
      </details>)}
    {before && <button onClick={() => setBefore(undefined)}>Neueste Einträge</button>}
    {query.data.length === 50 && <button onClick={() => setBefore(query.data?.at(-1)?.id)}>Ältere Einträge</button>}
  </Panel>;
}

function Loading({ error }: { error: boolean }) {
  return error ? <p role="alert">Die Daten sind gerade nicht verfügbar.</p> : <p role="status">Lädt …</p>;
}

const views = { status: StatusPage, plugins: PluginsPage, authority: AuthorityPage, journal: JournalPage };
const pageFromLocation = (): Page => {
  const key = location.hash.slice(1);
  return Object.hasOwn(pages, key) ? key as Page : "status";
};

function App() {
  const [page, setPage] = useState(pageFromLocation);
  window.onhashchange = () => setPage(pageFromLocation());
  const View = views[page];
  return <div className="kd-root"><main className="kd-content">
    <header><h1>Kaleido</h1></header>
    <nav aria-label="Hauptnavigation">
      {Object.entries(pages).map(([key, label]) =>
        <a key={key} href={`#${key}`} aria-current={page === key ? "page" : undefined}>{label}</a>)}
    </nav>
    <View />
  </main></div>;
}

const element = document.getElementById("root");
if (element) createRoot(element).render(<QueryClientProvider client={new QueryClient()}><App /></QueryClientProvider>);
