import {
  Alert,
  Badge,
  Button,
  EmptyState,
  ErrorState,
  PageHeader,
  SettingsGroup,
  SettingsRow,
  StatusBadge,
  Table,
  type Tone,
} from "@kaleido/design-system";
import {
  ArrowLeft,
  ArrowRight,
  ChevronRight,
  Database,
  House,
  Lightbulb,
  ToggleLeft,
  ListChecks,
  LockKeyhole,
  PackageOpen,
  RefreshCw,
  ShieldCheck,
  Triangle,
  Unplug,
} from "lucide-react";
import { Packages, Permissions, DatabaseSetup } from "./management";
import { useEffect, useState } from "react";
import { JournalExplanation, JournalFilters } from "./journal";
import {
  Control,
  Result,
  configurationReasons,
  kinds,
  outcomes,
  prismaReasons,
  eventReasons,
  states,
  targetReasons,
  actionName,
  ownerName,
  pluginName,
  useData,
  type Entry,
  type Owner,
  type Plugin,
  type Status,
} from "./api";

const clock = new Intl.DateTimeFormat("de-DE", { timeZone: "Europe/Berlin", timeStyle: "medium" });
const timestamp = new Intl.DateTimeFormat("de-DE", {
  timeZone: "Europe/Berlin",
  dateStyle: "medium",
  timeStyle: "medium",
});

export function StatusPage({ focusSending = false }: { focusSending?: boolean }) {
  const query = useData<Status>("status");
  const ready = Boolean(query.data);
  useEffect(() => {
    if (focusSending && ready) {
      const control = document.querySelector<HTMLElement>("#sending-control [role=switch]");
      control?.scrollIntoView({ block: "center" });
      control?.focus({ preventScroll: true });
    }
  }, [focusSending, ready]);
  return (
    <>
      <PageHeader
        title="Systemstatus"
        actions={
          <div className="flex items-center gap-3">
            {!!query.dataUpdatedAt && (
              <span className="kd-muted">Stand {clock.format(query.dataUpdatedAt)}</span>
            )}
            <Button variant="outline" onClick={() => query.refetch()} disabled={query.isFetching}>
              <RefreshCw />
              Aktualisieren
            </Button>
          </div>
        }
      />
      <Result query={query}>
        {(status, stale) => {
          const reason = status.prisma_reason ?? "connecting";
          const waiting = "Nicht gestartet, Datenbank fehlt";
          const lamps = status.prisma_targets;
          const events = status.prisma_events;
          const eventsReady = events?.reason === "events_reading";
          const lampsReady = lamps?.reason === "targets_resolved";
          const prismaWaiting = ["connecting", "waiting_snapshot"].includes(reason);
          return (
            <>
              {status.restore_failed?.map((id) => (
                <Alert key={id} tone="warning">
                  {pluginName(id)} ist aus. Der Neustart ist fehlgeschlagen. Prüfe das App-Protokoll und
                  die Geräte. Öffne <a href="#plugins">Plugins</a> und schalte das Plugin unter „Plugin
                  aktivieren oder pausieren“ wieder ein.
                </Alert>
              ))}
              {status.configuration_reason === "connectors_not_configured" && (
                <a href="#plugins">Datenbank verbinden</a>
              )}
              {status.configuration_error && (
                <ErrorState>
                  {(status.configuration_reason && configurationReasons[status.configuration_reason]) ||
                    "Prüfe die App-Optionen und das App-Protokoll."}
                </ErrorState>
              )}
              <SettingsGroup title="Verbindungen" actions={<Badge>Kaleido {status.version}</Badge>}>
                <SettingsRow
                  icon={<Database />}
                  label="Datenbank"
                  description="Hier liegen Einstellungen und Journal."
                >
                  <StatusBadge tone={status.database ? "success" : "error"}>
                    {status.database ? "Verbunden" : "Nicht verfügbar"}
                  </StatusBadge>
                </SettingsRow>
                <SettingsRow
                  icon={<Triangle />}
                  label="Prisma"
                  description={
                    !status.database ? waiting : (prismaReasons[reason] ?? "Status unbekannt")
                  }
                >
                  <StatusBadge
                    tone={
                      !status.database
                        ? "neutral"
                        : status.prisma
                          ? "success"
                          : prismaWaiting
                            ? "info"
                            : "warning"
                    }
                  >
                    {!status.database
                      ? "Wartet"
                      : status.prisma
                        ? "Verbunden"
                        : prismaWaiting
                          ? "Verbindungsaufbau"
                          : "Nicht verbunden"}
                  </StatusBadge>
                </SettingsRow>
                {!!lamps && lamps.resolved + lamps.waiting > 0 && (
                  <SettingsRow
                    icon={<Lightbulb />}
                    label="Lampen"
                    description={targetReasons[lamps.reason] ?? "Alle Lampen gefunden"}
                  >
                    <StatusBadge tone={lampsReady ? "success" : "warning"}>
                      {lampsReady
                        ? "Bereit"
                        : `${lamps.resolved} von ${lamps.resolved + lamps.waiting} gefunden`}
                    </StatusBadge>
                  </SettingsRow>
                )}
                {!!events?.streams && (
                  <SettingsRow
                    icon={<ToggleLeft />}
                    label="Taster und Bewegung"
                    description={eventReasons[events.reason] ?? "Ereignisse kommen an"}
                  >
                    <StatusBadge tone={eventsReady ? "success" : "warning"}>
                      {eventsReady ? "Bereit" : "Gestört"}
                    </StatusBadge>
                  </SettingsRow>
                )}
                <SettingsRow
                  icon={<House />}
                  label="Home Assistant"
                  description={
                    !status.database
                      ? waiting
                      : status.home_assistant
                        ? "Verbunden, Kaleido kennt die Aktionen."
                        : "Die Aktionen sind gerade nicht bekannt."
                  }
                >
                  <StatusBadge
                    tone={!status.database ? "neutral" : status.home_assistant ? "success" : "warning"}
                  >
                    {!status.database ? "Wartet" : status.home_assistant ? "Bereit" : "Nicht verfügbar"}
                  </StatusBadge>
                </SettingsRow>
              </SettingsGroup>
              <div id="sending-control">
              <SettingsGroup title="Schalten">
                <SettingsRow
                  icon={<LockKeyhole />}
                  label="Kaleido darf schalten"
                  description={status.sending ? undefined : "Aus. Kein Plugin schaltet deine Geräte."}
                >
                  <div className="flex items-center gap-3">
                    <StatusBadge tone={status.sending ? "success" : "warning"}>
                      {status.sending ? "An" : "Aus"}
                    </StatusBadge>
                    <Control
                      path="sending"
                      enabled={status.sending}
                      disabled={!status.database || stale}
                      label="Kaleido darf schalten"
                    />
                  </div>
                </SettingsRow>
              </SettingsGroup>
              </div>
              <SettingsGroup title="Aktionen in Home Assistant">
                <details className="disclosure">
                  <summary>
                    <ListChecks />
                    Verfügbare Aktionen <Badge>{status.catalog.length}</Badge>
                    <ChevronRight className="chevron" />
                  </summary>
                  {status.catalog.length ? (
                    <ul className="action-list">
                      {status.catalog.map((action) => (
                        <li key={action}>{actionName(action)}</li>
                      ))}
                    </ul>
                  ) : (
                    <p>Keine Aktionen verfügbar.</p>
                  )}
                </details>
                {([
                  ["Geändert", status.changed_actions, "Kaleido hält die Aktion an."],
                  ["Entfernt", status.removed_actions, "Home Assistant bietet die Aktion nicht mehr an."],
                ] as const).map(([label, actions, effect]) =>
                  actions.filter((action) => status.action_users?.[action]?.length).map((action) => (
                    <SettingsRow key={label + action} label={label}>
                      <Alert tone="warning">
                        {status.action_users?.[action].map(pluginName).join(", ")} braucht „{actionName(action)}“. {effect}
                      </Alert>
                    </SettingsRow>
                  ))
                )}
              </SettingsGroup>
            </>
          );
        }}
      </Result>
    </>
  );
}

const pluginTones: Record<Plugin["state"], Tone> = {
  setup: "info",
  paused: "neutral",
  faulted: "error",
  active: "success",
};
export function PluginsPage({
  id,
  query,
}: {
  id?: string;
  query: ReturnType<typeof useData<Plugin[]>>;
}) {
  const status = useData<Status>("status");
  return (
    <>
      <PageHeader
        title={id ? pluginName(id) : "Plugins"}
        description={id ? "Verwaltung" : "Deine Plugins und was sie schalten dürfen."}
      />
      {!id && status.data && (status.data.database ? <Packages /> : <DatabaseSetup />)}
      <Result query={query}>
        {(all, stale) => {
          const plugins = id ? all.filter((p) => p.id === id) : all;
          if (!plugins.length && status.data?.database === false)
            return <ErrorState>Ohne Datenbank ist die Plugin-Liste nicht verfügbar.</ErrorState>;
          if (!plugins.length)
            return (
              <EmptyState
                icon={<PackageOpen />}
                title={id ? "Plugin nicht verfügbar" : "Noch keine Plugins"}
              >
                {id ? (
                  <a href="#plugins">Zur Plugin-Liste</a>
                ) : (
                  "Du hast noch kein Plugin eingerichtet. Lege eine Plugin-Datei in den Ordner „Kaleido“."
                )}
              </EmptyState>
            );
          return plugins.map((plugin) => (
            <SettingsGroup
              key={plugin.id}
              title={id ? "Plugin-Status" : pluginName(plugin.id)}
              actions={
                <StatusBadge tone={pluginTones[plugin.state]}>
                  {states[plugin.state] ?? "Unbekannt"}
                </StatusBadge>
              }
            >
              {!id && plugin.view?.standalone && (
                <SettingsRow label="Modulverwaltung">
                  <a href={"#module/" + encodeURIComponent(plugin.id) + "/manage"}>Verwaltung</a>
                  <a href={"#module/" + encodeURIComponent(plugin.id) + "/links"}>Verknüpfungen</a>
                </SettingsRow>
              )}
              {!!plugin.guarded?.length && (
                <Alert tone="warning">
                  {plugin.guarded.includes("__upgrade__")
                    ? "Nach dem Versionswechsel schaltet dieses Plugin nichts."
                    : `Schalten ist gesperrt für ${plugin.guarded.map(pluginName).join(", ")}.`}{" "}
                  Sieh im Journal nach, was passiert ist, und prüfe die Geräte. Erst erneutes Aktivieren
                  hebt die Sperre auf.
                </Alert>
              )}
              <SettingsRow
                icon={<Unplug />}
                label="Plugin aktivieren oder pausieren"
                description={`Version ${plugin.version} · Störungen: ${plugin.faults}`}
              >
                <Control
                  path={`plugins/${encodeURIComponent(plugin.id)}/active`}
                  label={`Plugin aktivieren oder pausieren · ${pluginName(plugin.id)}`}
                  enabled={plugin.state === "active" || plugin.state === "faulted"}
                  disabled={stale}
                />
              </SettingsRow>
              {Object.entries(plugin.actions).map(([resource, actions], index) => (
                <SettingsRow
                  key={resource}
                  label={resource.includes(".") ? "Gerät " + (index + 1) : pluginName(resource)}
                >
                  <span>{actions.map(actionName).join(", ") || "Keine Aktionen"}</span>
                </SettingsRow>
              ))}
            </SettingsGroup>
          ));
        }}
      </Result>
    </>
  );
}

export function AuthorityPage() {
  const query = useData<Owner[]>("authority");
  const status = useData<Status>("status");
  return (
    <>
      <PageHeader
        title="Hoheitsliste"
        description="Hier siehst du, welches Plugin welches Gerät schalten darf."
      />
      <Permissions />
      <Alert>Ohne Freigabe schaltet kein Plugin ein Gerät, auch wenn Kaleido schalten darf.</Alert>
      <Result query={query}>
        {(owners) =>
          !owners.length ? (
            status.data?.database === false ? (
              <ErrorState>Ohne Datenbank sind die Freigaben nicht verfügbar.</ErrorState>
            ) : (
              <EmptyState icon={<ShieldCheck />} title="Keine Freigaben">
                Die Hoheitsliste ist leer. Standard ist „keiner“.
              </EmptyState>
            )
          ) : (
            <SettingsGroup title="Freigaben" actions={<Badge>{owners.length}</Badge>}>
              <Table aria-label="Bestehende Freigaben">
                <thead>
                  <tr>
                    <th>Gerät</th>
                    <th>Darf schalten</th>
                    <th>Einschränkung</th>
                  </tr>
                </thead>
                <tbody>
                  {owners.map((owner) => (
                    <tr key={owner.entity}>
                      <td>{owner.name ? owner.name : "Gerät ohne Namen"}</td>
                      <td>{ownerName(owner.owner)}</td>
                      <td>
                        {owner.only_on ? (
                          <StatusBadge tone="warning">Nur einschalten</StatusBadge>
                        ) : (
                          "Gemäß Freigabe"
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </SettingsGroup>
          )
        }
      </Result>
    </>
  );
}

export function JournalPage() {
  const [before, setBefore] = useState<number>();
  const [filters, setFilters] = useState("");
  const params = new URLSearchParams(filters);
  if (before !== undefined) params.set("before", String(before));
  const query = useData<Entry[]>(params.size ? `journal?${params}` : "journal");
  return (
    <>
      <PageHeader
        title="Journal"
        description={
          before === undefined ? "Neueste Einträge · Berliner Zeit" : "Ältere Einträge · Berliner Zeit"
        }
      />
      <JournalFilters
        active={!!filters}
        apply={(value) => {
          setBefore(undefined);
          setFilters(value);
        }}
      />
      <Result query={query}>
        {(entries) =>
          entries.length ? (
            <div className="kd-surface journal">
              {entries.map((entry) => {
                const execution = entry.payload.execution;
                return (
                  <details className="disclosure" key={entry.id}>
                    <summary>
                      <ChevronRight className="chevron" />
                      <time dateTime={entry.at}>{timestamp.format(new Date(entry.at))}</time>
                      <strong>{kinds[entry.kind] ?? entry.kind}</strong>
                      <span>{entry.plugin && pluginName(entry.plugin)}</span>
                      {execution != null && (
                        <Badge>{outcomes[String(execution)] ?? String(execution)}</Badge>
                      )}
                    </summary>
                    <JournalExplanation entry={entry} />
                    <details className="technical">
                      <summary>Technische Angaben</summary>
                      <pre>{JSON.stringify(entry.payload, null, 2)}</pre>
                    </details>
                  </details>
                );
              })}
            </div>
          ) : (
            <EmptyState title="Keine Einträge">
              Für diesen Zeitraum liegen keine Einträge vor.
            </EmptyState>
          )
        }
      </Result>
      <div className="flex justify-between gap-2">
        {before !== undefined && (
          <Button variant="outline" onClick={() => setBefore(undefined)}>
            <ArrowLeft />
            Neueste Einträge
          </Button>
        )}
        {query.data?.length === 50 && (
          <Button
            className="ml-auto"
            variant="outline"
            onClick={() => setBefore(query.data?.at(-1)?.id)}
          >
            Ältere Einträge
            <ArrowRight />
          </Button>
        )}
      </div>
    </>
  );
}
