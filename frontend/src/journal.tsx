import { Badge, Button, Input, Select } from "@kaleido/design-system";
import { Filter, RotateCcw } from "lucide-react";
import { useId, useState } from "react";
import { type Entry, kinds, outcomes, Result, useJournalTrace } from "./api";
import "./journal.css";

export function JournalFilters({ apply, active }: { apply: (query: string) => void; active: boolean }) {
  return (
    <form
      className="journal-filters"
      aria-label="Journal filtern"
      onReset={() => apply("")}
      onSubmit={(event) => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        const query = new URLSearchParams();
        for (const key of ["plugin", "resource"]) {
          const value = String(fields.get(key) ?? "").trim();
          if (value) query.set(key, value);
        }
        const category = String(fields.get("category") ?? "");
        if (category) query.set(Object.hasOwn(kinds, category) ? "kind" : "execution", category);
        const hours = Number(fields.get("hours"));
        if (hours) query.set("since", new Date(Date.now() - hours * 3600000).toISOString());
        apply(query.toString());
      }}
    >
      <label htmlFor="journal-hours">
        Zeitraum
        <Select name="hours" id="journal-hours" defaultValue="">
          <option value="">Gesamter Verlauf</option>
          <option value="1">Letzte Stunde</option>
          <option value="24">Letzte 24 Stunden</option>
          <option value="168">Letzte 7 Tage</option>
          <option value="720">Letzte 30 Tage</option>
        </Select>
      </label>
      <label htmlFor="journal-category">
        Art oder Ergebnis
        <Select name="category" id="journal-category" defaultValue="">
          <option value="">Alle Einträge</option>
          <optgroup label="Art">
            {Object.entries(kinds).map(([key, title]) => (
              <option key={key} value={key}>
                {title}
              </option>
            ))}
          </optgroup>
          <optgroup label="Ergebnis">
            {["sent", "rejected", "unknown_outcome", "no_authority", "paused", "suppressed"].map(
              (key) => (
                <option key={key} value={key}>
                  {outcomes[key]}
                </option>
              ),
            )}
          </optgroup>
        </Select>
      </label>
      <label htmlFor="journal-plugin">
        Plugin
        <Input
          name="plugin"
          id="journal-plugin"
          placeholder="Alle Plugins"
          pattern="[a-z][a-z0-9_]{0,40}"
          title="Gib den Namen des Plugins ein."
          maxLength={41}
        />
      </label>
      <label htmlFor="journal-resource">
        Ressource
        <Input
          name="resource"
          id="journal-resource"
          placeholder="Alle Ressourcen"
          pattern="[a-z][a-z0-9_.\-]{0,127}"
          title="Gib die Bezeichnung der Ressource ein, wie sie im Eintrag steht."
          maxLength={128}
        />
      </label>
      <div className="flex items-center gap-2">
        <Button type="submit" variant={active ? "default" : "outline"}>
          <Filter />
          Filtern
        </Button>
        <Button
          type="reset"
          variant="ghost"
          aria-label="Filter zurücksetzen"
          title="Filter zurücksetzen"
          size="icon"
        >
          <RotateCcw />
        </Button>
      </div>
    </form>
  );
}

function object(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}
function show(value: unknown) {
  if (value == null) return "–";
  return typeof value === "string" ? value : JSON.stringify(value);
}

const prismaLabels = new Map([
  ["valid", "gültig"],
  ["held", "letzter Wert beibehalten"],
  ["unknown", "unbekannt"],
  ["not_applicable", "nicht anwendbar"],
  ["unresolved", "nicht aufgelöst"],
  ["unavailable", "nicht verfügbar"],
  ["source_conflict", "widersprüchliche Quellen"],
  ["healthy", "in Ordnung"],
  ["degraded", "eingeschränkt"],
  ["stale", "veraltet"],
  ["fresh", "aktuell"],
  ["expired", "abgelaufen"],
]);

function prismaLabel(value: unknown) {
  if (typeof value === "string") return prismaLabels.get(value) ?? value;
  return show(value);
}

function displayValue(value: unknown) {
  if (typeof value === "boolean") return value ? "ja" : "nein";
  return show(value);
}

const colorStates = new Map([
  ["ready", "bereit"],
  ["black", "schwarzes Bild"],
  ["inactive", "inaktiv"],
  ["error", "Fehler"],
]);

const times = new Intl.DateTimeFormat("de-DE", {
  timeZone: "Europe/Berlin",
  timeStyle: "medium",
  dateStyle: "medium",
});
const causes: Record<string, string> = {
  startup: "Start",
  activation: "Aktivierung",
  deadline: "Frist",
  color: "Farbquelle aktualisiert",
  prisma_publication: "Prisma-Veröffentlichung",
  ha_catalogue_ready: "Aktionskatalog bereit",
  send_permission: "Sendefreigabe",
  worker_restart: "Worker-Neustart",
  view_event: "Bedienung in der Ansicht",
  prisma_event: "Taster oder Bewegung",
  event_gap: "Ereignisse verpasst",
  configuration: "Neue Einstellungen",
  resync: "Prisma neu verbunden",
};

function Decision({ event }: { event: Entry }) {
  const data = event.payload;
  const result = object(data.result);
  const reasons = Array.isArray(result.reasons) ? result.reasons.map(object) : [];
  const bindings = object(data.bindings);
  const colors = Object.entries(object(object(data.context).colors));
  const inputs = Object.entries(object(data.inputs)).flatMap(([contract, fields]) =>
    Object.entries(object(fields)).map(([field, value]) => ({ contract, field, input: object(value) })),
  );
  return (
    <>
      <h3>Entscheidung</h3>
      <div className="kd-muted">
        {times.format(new Date(event.at))} · {causes[String(data.cause)] ?? show(data.cause)} · Plugin{" "}
        {show(data.plugin_version)} · Schema {show(data.config_revision)}
        {data.settings_revision != null && <> · Einstellungen {show(data.settings_revision)}</>}
      </div>
      {reasons.map((reason) => (
        <div key={JSON.stringify(reason)}>
          <code>{show(reason.rule_id)}</code> · {prismaLabel(reason.message)}
          {reason.need != null && <> · Bedarf {prismaLabel(reason.need)}</>}
        </div>
      ))}
      {!reasons.length && <span>Keine Regelbegründung hinterlegt.</span>}
      {Object.entries(object(result.desired)).map(([resource, desired]) => (
        <div key={resource}>
          <code>{resource}</code> · Soll {displayValue(object(desired).value)}
          {bindings[resource] === null && <> · Ziel nicht gefunden</>}
        </div>
      ))}
      <h3>Verwendete Eingänge</h3>
      {inputs.length > 0 &&
        inputs.map(({ contract, field, input }) => (
          <div key={JSON.stringify([contract, field])}>
            <code>
              {contract} / {field}
              {object(data.input_contracts)[contract] != null && (
                <> · Vertrag {show(object(data.input_contracts)[contract])}</>
              )}
            </code>{" "}
            · Wert {displayValue(input.value)} · Status {prismaLabel(input.status)} · Qualität{" "}
            {prismaLabel(input.quality)}
            {input.freshness != null && <> · Aktualität {prismaLabel(input.freshness)}</>}
          </div>
        ))}
      {colors.map(([source, sample]) => {
        const { state, sequence } = object(sample);
        return (
          <div key={source}>
            Farbquelle <code>{source}</code> · {colorStates.get(String(state)) ?? show(state)}
            {sequence != null && <> · Sequenz {show(sequence)}</>}
          </div>
        );
      })}
      {!inputs.length && !colors.length && <span>Keine Eingänge aufgezeichnet.</span>}
      {data.publication_seq != null && (
        <span className="kd-muted">
          Prisma · Epoche {show(data.epoch)} · Sequenz {show(data.publication_seq)}
        </span>
      )}
    </>
  );
}

function TraceTime({ label, value }: { label: string; value: unknown }) {
  if (typeof value !== "string" || !Number.isFinite(Date.parse(value))) return null;
  return (
    <div>
      {label} <time dateTime={value}>{times.format(new Date(value))}</time>
    </div>
  );
}

function Trace({ plugin, correlation }: { plugin: string; correlation: string }) {
  const [before, setBefore] = useState<number>();
  const query = useJournalTrace(plugin, correlation, before);
  return (
    <Result query={query}>
      {({ decision, rows }) => {
        const events = rows.filter((row) => row.kind !== "decision").reverse();
        return (
          <>
            {decision ? (
              <Decision event={decision} />
            ) : (
              <span>Die zugehörige Entscheidung ist nicht verfügbar.</span>
            )}
            <h3>Ausführung und Rückmeldung</h3>
            {events.length ? (
              events.map(({ id, at, kind, payload }) => (
                <div key={id}>
                  <time dateTime={at}>{times.format(new Date(at))}</time> · {kinds[kind]} ·{" "}
                  {show(payload.resource)}
                  {payload.actor === "mcp" && <> · über MCP</>}
                  {payload.attempt_id != null && <div>Versuch {show(payload.attempt_id)}</div>}
                  {kind === "attempt" && <TraceTime label="Vorbereitet" value={payload.attempted_at} />}
                  {kind === "execution" && (
                    <>
                      <TraceTime label="Gesendet" value={payload.sent_at} />
                      <TraceTime label="Aufruf beendet" value={payload.acknowledged_at} />
                    </>
                  )}
                  {payload.execution != null && (
                    <>
                      {" "}
                      · <Badge>{outcomes[String(payload.execution)] ?? show(payload.execution)}</Badge>
                    </>
                  )}
                  {payload.reason != null && <> · {show(payload.reason)}</>}
                  {payload.origin != null && (
                    <> · Herkunftsanmeldung {outcomes[String(payload.origin)] ?? show(payload.origin)}</>
                  )}
                </div>
              ))
            ) : (
              <span>Keine zugehörigen Ausführungsdaten auf dieser Seite.</span>
            )}
            <div className="flex flex-wrap gap-2">
              {before != null && (
                <Button variant="outline" onClick={() => setBefore(undefined)}>
                  Neueste Ereignisse
                </Button>
              )}
              {rows.length === 50 && (
                <Button variant="outline" onClick={() => setBefore(rows.at(-1)?.id)}>
                  Ältere Ereignisse
                </Button>
              )}
            </div>
            <h3>Beobachtete Wirkung</h3>
            <span>
              Eine Bestätigung von Home Assistant belegt nur den Aufruf. Prüfe den tatsächlichen
              Gerätezustand in Prisma.
            </span>
          </>
        );
      }}
    </Result>
  );
}

export function JournalExplanation({ entry }: { entry: Entry }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const correlation = entry.payload.correlation_id;
  if (typeof correlation !== "string" || !/^[0-9a-f]{32}$/.test(correlation)) return null;
  return (
    <div className="journal-explanation">
      <Button variant="outline" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        Warum?
      </Button>
      <div id={id} hidden={!open}>
        {open && <Trace plugin={entry.plugin} correlation={correlation} />}
      </div>
    </div>
  );
}
