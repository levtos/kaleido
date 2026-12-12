import {
  Alert,
  Badge,
  Button,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  Input,
  Loading,
  PageHeader,
  Select,
  SettingsGroup,
  SettingsRow,
  Table,
  Textarea,
} from "@kaleido/design-system";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, RefreshCw, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import "./prisma.css";

type Field = {
  name: string;
  status: string;
  quality: string;
  measured: string | null;
  freshness: string | null;
  reasons: string[];
  origins: string[];
};
type Contract = {
  id: string;
  enabled: boolean;
  available: boolean;
  quality: string;
  published: string;
  fields: Field[];
};
type Snapshot = {
  mode: string;
  revision: number;
  sequence: number;
  contracts: Contract[];
  pending: string | null;
  pending_ref: string | null;
  activation_supported: boolean;
};
type Metadata = { display_name: string; description: string; row_version: number };
type Option = { template: string; before: number; versions: number[] };
type Change = Option & { id: string; after: number; previous?: number };
type Draft = { id: string; version: number; current: boolean; name: string };
type Catalog = { options: Record<string, Option>; drafts: Draft[] };
type Decision = {
  contract?: string;
  ref: string;
  change?: Change;
  effects?: Record<string, string>[];
  draft?: string;
  version?: number;
  revision?: number;
  before?: Record<string, string>;
  after?: Record<string, string>;
};
type Outcome = { state: string; retry?: boolean; draft?: string; version?: number };
const messages: Record<string, string> = {
  setup:
    "Prisma kann in Kaleido noch nicht geladen werden. Prüfe den Verbindungsstatus unter System. Du kannst Prisma weiterhin direkt öffnen.",
  read: "Nur Lesen. Für Änderungen brauchst du einen eingerichteten Admin-Zugang.",
  unsupported: "Für Änderungen benötigt Prisma den Objektmodus und Bearbeitungsprotokoll 2.",
  resync: "Prisma synchronisiert die Daten. Warte auf einen bestätigten Stand und lade erneut.",
  consumer: "Prisma hat den Lesezugang abgelehnt. Prüfe die Consumer-Berechtigung.",
  denied: "Der Admin-Zugang ist ungültig. Du kannst weiterhin lesen.",
  admin: "Prisma hat den Verwaltungszugang abgelehnt. Die Vertragskennungen bleiben verfügbar.",
  installation: "Die Installation stimmt nicht mit der eingerichteten Prisma-Instanz überein.",
  unavailable: "Prisma ist nicht erreichbar. Prüfe die Verbindung und versuche es erneut.",
  invalid: "Die Daten sind unvollständig oder inkompatibel. Prüfe die Prisma-Version.",
  conflict:
    "Der Stand hat sich geändert oder die Vorschau ist abgelaufen. Lade neu und prüfe die Änderung erneut.",
  validation: "Prisma konnte die Änderung nicht validieren. Prüfe die Eingaben und die Vertragsversion.",
  missing: "Der Eintrag ist nicht mehr verfügbar. Lade den Stand neu.",
  unchanged: "Es gibt keine Änderung.",
  foreign:
    "Dieser Entwurf enthält weitere oder nicht unterstützte Änderungen. Prüfe ihn direkt in Prisma.",
  effects_unbound:
    "Aktivierung gesperrt. Die verbindliche Folgenprüfung von Prisma ist nicht nachgewiesen.",
  activation_failed:
    "Die Übernahme ist endgültig gescheitert. Prüfe den Entwurf erneut und bestätige eine neue Vorschau.",
  activation_effects_conflict:
    "Die Auswirkungen haben sich geändert. Prüfe und bestätige eine neue Vorschau.",
  activation_effects_required:
    "Prisma verlangt eine neue verbindliche Vorschau. Prüfe die Kompatibilität und den Entwurf erneut.",
  request_identity_conflict:
    "Die Auftragskennung ist bereits anders vergeben. Prüfe und bestätige eine neue Vorschau.",
  job_identity_conflict:
    "Der Auftrag stimmt nicht mit der gespeicherten Kennung überein. Prüfe und bestätige eine neue Vorschau.",
  active_revision_conflict:
    "Die aktive Revision hat sich geändert. Lade den Entwurf neu und prüfe eine neue Vorschau.",
  comparison_conflict: "Der Vergleich ist veraltet. Prüfe und bestätige eine neue Vorschau.",
  uncertain: "Ergebnis unklar. Prüfe den aktuellen Stand, bevor du fortfährst.",
  pending: "Eine Übernahme läuft. Prüfe den Status unter Entwürfe.",
  limit: "Zu viele offene Vorschauen. Warte, bis eine Vorschau abläuft.",
  saved: "In Prisma gespeichert.",
  activated: "Prisma hat die Änderung übernommen.",
};
const labels: Record<string, string> = {
  valid: "Gültig",
  held: "Gehalten",
  unknown: "Unbekannt",
  unresolved: "Ungeklärt",
  not_applicable: "Nicht anwendbar",
  stale: "Veraltet",
  fresh: "Aktuell",
  healthy: "Gesund",
  degraded: "Eingeschränkt",
  measured: "Gemessen",
  replacement: "Ersatzwert",
  model: "Modell",
  forecast: "Prognose",
  catalog_classification_changed: "Katalogzuordnung geändert",
  stored_context_unproven: "Gespeicherter Kontext ist nicht bestätigt",
  definition_or_interface_changed: "Definition oder Schnittstelle geändert",
  input_derivation_changed: "Ableitung des Eingangs geändert",
  source_transition_grace: "Übergangsfrist der Quelle",
  sensor_stuck_suspected: "Sensorwert möglicherweise eingefroren",
  input_restored: "Eingang wiederhergestellt",
  input_absent: "Eingang fehlt",
  input_not_yet_valid: "Eingang noch nicht gültig",
  invalid_value: "Ungültiger Wert",
  unmapped_value: "Wert ohne Zuordnung",
  dependency_unavailable: "Abhängigkeit nicht erreichbar",
  partial_evidence: "Unvollständige Belege",
  history_gap: "Lücke im Verlauf",
  input_stale: "Eingang veraltet",
  input_unavailable: "Eingang nicht verfügbar",
  input_unknown: "Eingang unbekannt",
  conflict: "Widersprüchliche Quellen",
  config_incomplete: "Konfiguration unvollständig",
  evaluation_error: "Auswertung fehlgeschlagen",
  display_name: "Anzeigename",
  description: "Beschreibung",
};
const label = (s: string) => (Object.hasOwn(labels, s) ? labels[s] : s.replaceAll("_", " "));
const date = (s: string) => new Date(s).toLocaleString("de-DE", { timeZone: "Europe/Berlin" });
const message = (error: unknown) =>
  error instanceof Error && Object.hasOwn(messages, error.message)
    ? messages[error.message]
    : messages.unavailable;

async function request<T>(op = "", body?: object, signal?: AbortSignal): Promise<T> {
  const url = new URL(`api/v1/prisma${op ? `/${op}` : ""}`, document.baseURI);
  const response = await fetch(url, {
    signal,
    cache: "no-store",
    redirect: "error",
    ...(op
      ? {
          method: "POST",
          headers: { "X-Kaleido-Request": "1", "Content-Type": "application/json" },
          body: JSON.stringify(body ?? {}),
        }
      : {}),
  });
  if (response.status === 413) throw new Error("validation");
  const data = await response.json();
  if (!response.ok) throw new Error(data.error ?? "unavailable");
  return data;
}

function Quality({ row }: { row: Contract }) {
  return <Badge tone={row.quality === "healthy" ? "success" : "warning"}>{label(row.quality)}</Badge>;
}
function state(row: Contract) {
  return !row.enabled ? "Deaktiviert" : row.available ? "Verfügbar" : "Nicht verfügbar";
}
function matches(row: Contract, filter: string) {
  return (
    !filter ||
    row.quality === filter ||
    row.fields.some(
      (f) =>
        [f.status, f.quality, f.freshness].includes(filter) ||
        (filter === "stale" && f.reasons.includes("input_stale")),
    )
  );
}

export default function PrismaPage({ hash }: { hash: string }) {
  const snapshot = useQuery({
    queryKey: ["prisma"],
    queryFn: ({ signal }) => request<Snapshot>("", undefined, signal),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("");
  const [names, setNames] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState("");
  const [nameError, setNameError] = useState("");
  const [loading, setLoading] = useState(false);
  const last = useRef<{ id: string; y: number } | null>(null);
  const row = snapshot.data?.contracts.find((c) => hash === `#prisma/contract/${c.id}`);
  const id = row?.id;
  const fetching = snapshot.isFetching;
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => {
    if (fetching) return;
    if (id) {
      document.getElementById("prisma-back")?.focus();
      window.scrollTo(0, 0);
    } else if (last.current) {
      document.getElementById(`contract-${last.current.id}`)?.focus({ preventScroll: true });
      window.scrollTo(0, last.current.y);
      last.current = null;
    }
  }, [id, fetching]);

  const reload = () => {
    controller.current?.abort();
    setNames({});
    setNameError("");
    setLoading(false);
    setNotice("");
    void snapshot.refetch();
  };
  if (snapshot.isPaused) return <ErrorState>Du bist offline. Prüfe deine Verbindung.</ErrorState>;
  if (fetching || snapshot.isPending) return <Loading>Verträge werden geladen …</Loading>;
  if (snapshot.isError)
    return (
      <>
        <PageHeader title="Prisma" />
        <ErrorState>{message(snapshot.error)}</ErrorState>
        <Button onClick={reload}>Erneut versuchen</Button>
      </>
    );
  const data = snapshot.data;
  const admin = data.mode === "admin";
  const drafts = hash === "#prisma/drafts";
  const diagnosis = hash === "#prisma/diagnosis";
  const visible = data.contracts.filter(
    (c) =>
      matches(c, filter) &&
      [c.id, names[c.id] ?? ""].some((s) => s.toLowerCase().includes(search.trim().toLowerCase())),
  );
  async function loadNames() {
    const control = new AbortController();
    controller.current = control;
    setLoading(true);
    try {
      for (let i = 0; i < data.contracts.length; i += 10) {
        const ids = data.contracts.slice(i, i + 10).map((c) => c.id);
        const result = await request<{ names: Record<string, string>; retry_after?: number }>(
          "names",
          { ids },
          control.signal,
        );
        const delay = result.retry_after;
        if (delay) {
          await new Promise<void>((resolve) => {
            const timer = window.setTimeout(resolve, Math.ceil(delay * 1000));
            control.signal.addEventListener(
              "abort",
              () => {
                window.clearTimeout(timer);
                resolve();
              },
              { once: true },
            );
          });
          if (control.signal.aborted) return;
          i -= 10;
          continue;
        }
        if (!control.signal.aborted) setNames((prev) => ({ ...prev, ...result.names }));
      }
    } catch (error) {
      if (!control.signal.aborted) setNameError(message(error));
    } finally {
      if (!control.signal.aborted) setLoading(false);
    }
  }
  function done(text: string) {
    reload();
    setNotice(text);
  }
  return (
    <div className="prisma">
      <PageHeader
        title={drafts ? "Entwürfe" : diagnosis ? "Diagnose" : (id ?? "Verträge")}
        description={`Prisma · Revision ${data.revision}`}
        actions={
          <Button variant="outline" onClick={reload}>
            <RefreshCw />
            Neu laden
          </Button>
        }
      />
      {notice && (
        <div role="status">
          <Alert>{notice}</Alert>
        </div>
      )}
      {!admin && <Alert tone="warning">{messages[data.mode]}</Alert>}
      {diagnosis ? (
        <SettingsGroup title="Prisma-Verbindung">
          <SettingsRow label="Consumer">Erreichbar</SettingsRow>
          <SettingsRow label="Bestätigte Publikation">{data.sequence}</SettingsRow>
          <SettingsRow label="Verträge">{data.contracts.length}</SettingsRow>
          <SettingsRow label="Verwaltung">
            {admin ? "Eingerichtet · Prüfung beim Zugriff" : "Gesperrt"}
          </SettingsRow>
        </SettingsGroup>
      ) : drafts ? (
        admin && <Drafts data={data} done={done} />
      ) : row ? (
        <>
          <a id="prisma-back" href="#prisma">
            <ArrowLeft />
            Alle Verträge
          </a>
          <SettingsGroup title={names[row.id] || "Vertragszustand"} description={date(row.published)}>
            <SettingsRow label={state(row)}>
              <Quality row={row} />
            </SettingsRow>
          </SettingsGroup>
          <SettingsGroup title="Felder und Herkunft">
            {!row.fields.length && <EmptyState title="Keine Felder veröffentlicht" />}
            {row.fields.map((f) => (
              <SettingsRow
                key={f.name}
                label={f.name}
                description={
                  <>
                    Herkunft · {f.origins.map(label).join(", ") || "Unbekannt"}
                    {f.measured && ` · ${date(f.measured)}`}
                    {f.reasons.length > 0 && (
                      <>
                        <br />
                        {f.reasons.map(label).join(" · ")}
                      </>
                    )}
                  </>
                }
              >
                <span>
                  {[f.status, f.quality, ...(f.freshness ? [f.freshness] : [])].map(label).join(" · ")}
                </span>
              </SettingsRow>
            ))}
          </SettingsGroup>
          {admin && <Editor key={row.id} id={row.id} done={done} />}
        </>
      ) : hash !== "#prisma" ? (
        <>
          <ErrorState>{messages.missing}</ErrorState>
          <a href="#prisma">Alle Verträge</a>
        </>
      ) : (
        <>
          <div className="prisma-tools">
            <label htmlFor="prisma-search">
              <Search size={16} />
              Suche
              <Input
                id="prisma-search"
                type="search"
                value={search}
                placeholder={Object.keys(names).length ? "Kennung oder Name" : "Vertragskennung"}
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
            <label htmlFor="prisma-filter">
              Qualität oder Feldstatus
              <Select id="prisma-filter" value={filter} onChange={(e) => setFilter(e.target.value)}>
                <option value="">Alle</option>
                {["healthy", "degraded", "held", "stale", "unknown", "not_applicable", "unresolved"].map(
                  (k) => (
                    <option key={k} value={k}>
                      {label(k)}
                    </option>
                  ),
                )}
              </Select>
            </label>
            {admin &&
              data.contracts.length > 0 &&
              !nameError &&
              Object.keys(names).length < data.contracts.length && (
                <Button variant="outline" loading={loading} onClick={loadNames}>
                  Namen laden
                </Button>
              )}
          </div>
          {nameError && <Alert tone="warning">{nameError}</Alert>}
          <div className="kd-muted" role="status">
            {visible.length} von {data.contracts.length} Verträgen
          </div>
          {!visible.length ? (
            <EmptyState
              title={data.contracts.length ? "Keine Treffer" : "Keine Verträge veröffentlicht"}
            >
              {data.contracts.length > 0 && (
                <Button
                  onClick={() => {
                    setFilter("");
                    setSearch("");
                  }}
                >
                  Filter zurücksetzen
                </Button>
              )}
            </EmptyState>
          ) : (
            <div className="kd-surface">
              <Table>
                <thead>
                  <tr>
                    <th>Vertrag</th>
                    <th>Zustand</th>
                    <th>Qualität</th>
                    <th>Stand</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((c) => (
                    <tr key={c.id}>
                      <td>
                        <a
                          id={`contract-${c.id}`}
                          href={`#prisma/contract/${c.id}`}
                          onClick={() => {
                            last.current = { id: c.id, y: window.scrollY };
                          }}
                        >
                          {names[c.id] ? `${names[c.id]} · ${c.id}` : c.id}
                        </a>
                      </td>
                      <td>{state(c)}</td>
                      <td>
                        <Quality row={c} />
                      </td>
                      <td>{date(c.published)}</td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function comparison(change: Change) {
  return (
    change.id +
    " · " +
    change.template +
    " · Version " +
    change.before +
    " → " +
    change.after +
    (change.previous ? ` (bisheriger Entwurf: ${change.previous})` : "")
  );
}
function summary(plan: Decision) {
  if (plan.change)
    return [
      comparison(plan.change),
      ...(plan.effects
        ? [
            `Entwurf ${plan.draft} · Version ${plan.version} · Basisrevision ${plan.revision}`,
            plan.effects.length
              ? "Auswirkungen auf gespeicherte Zustände"
              : "Keine zusätzlichen Auswirkungen auf gespeicherte Zustände gemeldet.",
          ]
        : []),
      ...(plan.effects ?? []).map((e) =>
        [e.contract_id, e.storage, e.slot || "gesamter Bereich", `Fall ${e.case}`, label(e.reason)].join(
          " · ",
        ),
      ),
    ].join("\n");
  return (
    (plan.contract ? `${plan.contract}\n` : "") +
    Object.entries(plan.before ?? {})
      .map(([field, value]) => `${label(field)}\n${value || "Leer"} → ${plan.after?.[field] || "Leer"}`)
      .join("\n")
  );
}

type Done = (text: string) => void;
function useAction(done: Done, reconcile?: () => Promise<void>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [decision, setDecision] = useState<{
    title: string;
    confirm: string;
    description: string;
    run: () => Promise<void>;
  }>();
  const origin = useRef<HTMLElement | null>(null);
  async function run(task: () => Promise<void>) {
    if (busy) return;
    if (!decision) origin.current = document.activeElement as HTMLElement;
    setBusy(true);
    setError("");
    try {
      await task();
    } catch (e) {
      if (
        e instanceof Error &&
        [
          "activation_failed",
          "activation_effects_conflict",
          "activation_effects_required",
          "request_identity_conflict",
          "job_identity_conflict",
          "active_revision_conflict",
          "comparison_conflict",
          "effects_unbound",
        ].includes(e.message)
      ) {
        done(message(e));
      } else setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  function ask(title: string, confirm: string, description: string, action: () => Promise<void>) {
    setDecision({ title, confirm, description, run: action });
  }
  function check(plan: Decision, confirm: string) {
    ask("Änderung prüfen", confirm, summary(plan), async () => {
      try {
        const result = await request<Outcome>("confirm", { ref: plan.ref, confirmed: true });
        done(messages[result.state]);
      } catch (e) {
        if (
          reconcile &&
          [messages.uncertain, messages.unavailable, messages.invalid].includes(message(e))
        ) {
          await reconcile();
          setError(messages.uncertain);
        } else if (message(e) === messages.unavailable) done(messages.uncertain);
        else throw e;
      }
    });
  }
  const feedback = (
    <>
      {error && <ErrorState>{error}</ErrorState>}
      {decision && (
        <ConfirmDialog
          defaultOpen
          trigger={<Button className="hidden">Bestätigen</Button>}
          title={decision.title}
          description={decision.description}
          confirm={decision.confirm}
          onClose={() => {
            setDecision(undefined);
            const trigger = origin.current;
            requestAnimationFrame(() => trigger?.focus());
          }}
          onConfirm={() => {
            setDecision(undefined);
            void run(decision.run);
          }}
        />
      )}
    </>
  );
  return { run, busy, feedback, check, ask };
}

function Editor({ id, done }: { id: string; done: Done }) {
  const [form, setForm] = useState<Metadata>();
  const { run, busy, feedback, check } = useAction(done, async () => {
    setForm(undefined);
    setForm(await request<Metadata>("metadata", { id }));
  });
  return (
    <SettingsGroup title="Vertragsdaten">
      <div className="prisma-form">
        {!form ? (
          <Button
            loading={busy}
            onClick={() => run(async () => setForm(await request<Metadata>("metadata", { id })))}
          >
            Bearbeiten
          </Button>
        ) : (
          <>
            <span>Zeilenversion {form.row_version}</span>
            <label htmlFor="prisma-title">
              Anzeigename
              <Input
                id="prisma-title"
                maxLength={256}
                value={form.display_name}
                onChange={(e) => setForm({ ...form, display_name: e.target.value })}
              />
            </label>
            <label htmlFor="prisma-description">
              Beschreibung
              <Textarea
                id="prisma-description"
                rows={4}
                maxLength={4096}
                value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })}
              />
            </label>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" disabled={busy} onClick={() => setForm(undefined)}>
                Verwerfen
              </Button>
              <Button
                loading={busy}
                onClick={() =>
                  run(async () =>
                    check(await request<Decision>("preview", { id, ...form }), "Änderung übernehmen"),
                  )
                }
              >
                Änderung prüfen
              </Button>
            </div>
          </>
        )}
        {feedback}
      </div>
    </SettingsGroup>
  );
}

function Drafts({ data, done }: { data: Snapshot; done: Done }) {
  const { run, busy, feedback, check, ask } = useAction(done);
  const [current, setCurrent] = useState<{ draft: Draft; change: Change }>();
  const [id, setId] = useState("");
  const [target, setTarget] = useState("");
  const [outcome, setOutcome] = useState<Outcome>();
  const catalog = useQuery({
    queryKey: ["prisma-drafts", data.revision],
    enabled: !data.pending,
    queryFn: ({ signal }) => request<Catalog>("drafts", {}, signal),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const pending = data.pending;
  async function status(retry: boolean) {
    setOutcome(undefined);
    const value = await request<Outcome>(retry ? "retry" : "status", {
      id: pending,
      ref: data.pending_ref,
      confirmed: retry,
    });
    if (value.state === "activated") done(messages.activated);
    else setOutcome(value);
  }
  const option = catalog.data?.options[id];
  const draft = current?.draft;
  return (
    <>
      {feedback}
      {!data.activation_supported && <Alert tone="warning">{messages.effects_unbound}</Alert>}
      {pending ? (
        <SettingsGroup title="Ausstehende Übernahme" description={pending}>
          <div className="prisma-form">
            <Alert>
              {outcome ? messages[outcome.state] : "Prüfe, ob Prisma den Auftrag abgeschlossen hat."}
            </Alert>
            <Button disabled={busy} onClick={() => run(() => status(false))}>
              Status prüfen
            </Button>
            {data.activation_supported && outcome?.retry && (
              <Button
                disabled={busy}
                variant="outline"
                onClick={() =>
                  ask(
                    "Unklaren Auftrag erneut senden?",
                    "Einmal erneut senden",
                    "Prisma kennt weder Auftrag noch Beleg. Derselbe bestätigte Auftrag für " +
                      pending +
                      " wird genau einmal mit unveränderter Kennung gesendet.",
                    () => status(true),
                  )
                }
              >
                Wiederholung prüfen
              </Button>
            )}
          </div>
        </SettingsGroup>
      ) : catalog.isError ? (
        <ErrorState>{message(catalog.error)}</ErrorState>
      ) : !catalog.data ? (
        <Loading />
      ) : (
        <>
          <SettingsGroup
            title={draft ? "Entwurf bearbeiten" : "Vorlagenversion wechseln"}
            description="Nur vorhandene Versionen derselben Vorlage sind verfügbar."
          >
            {!Object.keys(catalog.data.options).length ? (
              <EmptyState title="Keine weiteren Versionen verfügbar" />
            ) : (
              <div className="prisma-form">
                {current && <Alert>{comparison(current.change)}</Alert>}
                <label htmlFor="prisma-contract">
                  Vertrag
                  <Select
                    id="prisma-contract"
                    disabled={!!draft || busy}
                    value={id}
                    onChange={(e) => {
                      setId(e.target.value);
                      setTarget("");
                    }}
                  >
                    <option value="">Vertrag wählen</option>
                    {Object.keys(catalog.data.options).map((key) => (
                      <option key={key} value={key}>
                        {key}
                      </option>
                    ))}
                  </Select>
                </label>
                {option && (
                  <label htmlFor="prisma-target">
                    {option.template} · Aktiv in Version {option.before}
                    <Select
                      id="prisma-target"
                      value={target}
                      disabled={busy}
                      onChange={(e) => setTarget(e.target.value)}
                    >
                      <option value="">Version wählen</option>
                      {option.versions
                        .filter((v) => v !== current?.change.after)
                        .map((v) => (
                          <option key={v} value={v}>
                            Version {v}
                          </option>
                        ))}
                    </Select>
                  </label>
                )}
                <div className="flex flex-wrap gap-2">
                  {draft && (
                    <Button
                      variant="outline"
                      onClick={() => {
                        setCurrent(undefined);
                        setId("");
                        setTarget("");
                      }}
                    >
                      Zurück
                    </Button>
                  )}
                  <Button
                    disabled={busy || !target}
                    onClick={() =>
                      run(async () =>
                        check(
                          await request<Decision>("prepare", {
                            id,
                            target: Number(target),
                            revision: data.revision,
                            draft: draft?.id,
                            version: draft?.version,
                          }),
                          "Entwurf speichern",
                        ),
                      )
                    }
                  >
                    Entwurf prüfen
                  </Button>
                  {draft && (
                    <Button
                      disabled={!data.activation_supported || busy || !!target}
                      onClick={() =>
                        run(async () =>
                          check(
                            await request<Decision>("validate", {
                              id: draft.id,
                              version: draft.version,
                            }),
                            "Version aktivieren",
                          ),
                        )
                      }
                    >
                      Übernahme prüfen
                    </Button>
                  )}
                </div>
              </div>
            )}
          </SettingsGroup>

          <SettingsGroup title="Offene Entwürfe">
            {!catalog.data.drafts.length && <EmptyState title="Keine offenen Entwürfe" />}
            {catalog.data.drafts.map((item) => (
              <SettingsRow
                key={item.id}
                label={item.name || item.id}
                description={`Version ${item.version}${item.current ? "" : " · Basis veraltet"}`}
              >
                <Button
                  variant="outline"
                  disabled={!item.current || busy}
                  onClick={() =>
                    run(async () => {
                      const { change } = await request<{ change: Change }>("draft", {
                        id: item.id,
                        version: item.version,
                      });
                      setCurrent({ draft: item, change });
                      setId(change.id);
                      setTarget("");
                      window.scrollTo(0, 0);
                    })
                  }
                >
                  Öffnen
                </Button>
              </SettingsRow>
            ))}
          </SettingsGroup>
        </>
      )}
    </>
  );
}
