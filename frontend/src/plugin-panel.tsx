import { Alert, Button, ErrorState, Loading, PageHeader } from "@kaleido/design-system";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Component, lazy, Suspense, useCallback, useMemo, type ComponentType, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { type Plugin, pluginName, states, useData, type Status } from "./api";
import { useLinks, type LinkRow } from "./links";
import {
  type Device,
  useDevices,
  DevicePicker,
  type DevicePickerProps,
  PermissionPrompt,
  PluginContext,
} from "./device-picker";
import { ConfigurationEditor, type PluginSettings } from "./plugin-settings";
import { GuardNotice } from "./guard-notice";

declare const __KALEIDO_KIT_VERSION__: string;
type Values = Record<string, unknown>;
type Decision = {
  correlation_id: string;
  evaluated_at: string;
  revision: number;
  desired: Values;
  reasons: { rule_id: string; message: string; need?: unknown }[];
};
type Receipt = {
  event_id: string;
  epoch: string;
  status: "pending" | "processed" | "expired" | "discarded";
  correlation_id: string | null;
};
type Snapshot = {
  epoch: string;
  lastDecision: Decision | null;
  execution: Record<string, { execution: string; origin: string | null; correlation_id: string }>;
};
type LiveColor = {
  state: "ready" | "black" | "inactive" | "error" | "unlinked";
  captured_at: string | null;
  pixels: string | null;
};
export type ViewProps = {
  pluginId: string;
  Navigation: ComponentType<{ children: ReactNode }>;
  devices?: (Device & { kind: string })[];
  host: {
    sending: boolean;
    connected: boolean;
    loading: boolean;
    stale: boolean;
    guarded: boolean;
    targetState?: string;
  };
  schema?: PluginSettings["schema"];
  listSequences: () => Promise<Values[]>;
  saveSequence: (change: Values) => Promise<Values[]>;
  previewFrame: (key: string, revision: number, position: number) => Promise<string>;
  readLiveColor: (source: string, signal?: AbortSignal) => Promise<LiveColor>;
  dataPage: (
    table: string,
    after?: string,
    prefix?: string,
    limit?: number,
  ) => Promise<{ rows: Values; next: string | null }>;
  setActive: (enabled: boolean) => Promise<void>;

  lightGroups?: { id: string; name: string; members: string[]; slot?: string }[];
  selectGroup?: (id: string, selected: boolean) => Promise<void>;
  links?: Pick<LinkRow, "key" | "label" | "status" | "required" | "kind" | "displayName" | "members">[];
  lampNames?: Record<string, string>;
  configuration: Values;
  state: Plugin["state"];
  revision: number;
  schemaVersion: number;
  readOnly: boolean;
  lastDecision: Decision | null;
  execution: Snapshot["execution"];
  submitEvent: (kind: string, payload: Values, id: string) => Promise<Receipt>;
  eventStatus: (id: string, epoch?: string) => Promise<Receipt>;
  saveSettings: (draft: Values, baseRevision: number) => Promise<PluginSettings>;
  /** Chooses a Prisma lamp or cover by name. Only the resource ID is stored. */
  DevicePicker: ComponentType<DevicePickerProps>;
  PermissionPrompt?: ComponentType<{ resource: string }>;
};

class ViewBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (this.state.failed)
      return (
        <ErrorState>
          Die Modulansicht konnte nicht geladen werden. Die Verwaltung bleibt verfügbar.{" "}
          <Button variant="outline" onClick={() => location.reload()}>
            Erneut laden
          </Button>
        </ErrorState>
      );
    return this.props.children;
  }
}

function Navigation({ children }: { children: ReactNode }) {
  const target = document.getElementById("module-navigation");
  return target ? createPortal(children, target) : <>{children}</>;
}

function View({
  plugin,
  settings,
  stale,
}: {
  plugin: Plugin;
  settings?: PluginSettings;
  stale: boolean;
}) {
  const status = useData<Status>("status");
  const switches = useDevices(plugin.id, "resource.switch", Boolean(plugin.view?.standalone) && !stale);
  const info = useLinks(plugin, Boolean(plugin.link_info) && !stale);
  const lamps = useDevices(plugin.id, "resource.light", Boolean(plugin.link_info) && !stale);
  const cache = useQueryClient();
  const endpoint = (path: string) =>
    new URL(`api/v1/plugins/${encodeURIComponent(plugin.id)}/${path}`, document.baseURI);
  const readLiveColor = useCallback(async (source: string, signal?: AbortSignal) => {
    const path = `api/v1/plugins/${encodeURIComponent(plugin.id)}/live-color/${encodeURIComponent(source)}`;
    const response = await fetch(new URL(path, document.baseURI), {
      method: "POST",
      cache: "no-store",
      headers: { "X-Kaleido-Request": "1" },
      signal,
    });
    if (!response.ok) throw Error("Live-Bild nicht verfügbar");
    return response.json();
  }, [plugin.id]);
  const snapshot = useQuery<Snapshot>({
    queryKey: ["decision", plugin.id, plugin.version],
    queryFn: async ({ signal }) => {
      const response = await fetch(endpoint("decision"), { signal, cache: "no-store" });
      if (!response.ok) throw Error("Entscheidung nicht verfügbar");
      return response.json();
    },
    enabled: !!plugin.view && !stale,
    retry: false,
    refetchInterval: (query) => {
      if (stale) return false;
      const { data, dataUpdateCount } = query.state;
      return plugin.state === "active" && data?.lastDecision === null && dataUpdateCount < 5
        ? 300
        : 3000;
    },
  });
  const unavailable =
    stale || status.isError || status.isPaused || snapshot.isError || snapshot.isPaused;
  const readOnly = stale || !settings || Boolean(plugin.view?.standalone && unavailable);
  async function read(path: string, params: Record<string, string> = {}) {
    const url = endpoint(path);
    url.search = new URLSearchParams(params).toString();
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok) throw Error("Daten nicht verfügbar. Lade den Stand erneut.");
    return response.json();
  }
  const slots =
    !stale && !info.isError && info.data?.ready
      ? info.data.rows.filter(
          (row) => row.kind === "light.group" && /^lightgroup[.]slot_(0[1-9]|1[012])$/.test(row.key),
        )
      : [];
  const settingsKey = ["settings", plugin.id, plugin.version];
  async function write(path: string, method: string, body: Values) {
    if (readOnly || !navigator.onLine) throw Error("Änderungen sind gesperrt.");
    const response = await fetch(endpoint(path), {
      method,
      headers: { "Content-Type": "application/json", "X-Kaleido-Request": "1" },
      body: JSON.stringify(body),
    });
    if (response.status === 409) {
      await Promise.all([cache.invalidateQueries({ queryKey: settingsKey }), snapshot.refetch()]);
      throw Error("Der Stand wurde geändert. Prüfe deinen Entwurf und lade den aktuellen Stand.");
    }
    if (!response.ok)
      throw Error(response.status === 429 ? "Modul ausgelastet." : "Änderung abgelehnt.");
    return response.json();
  }
  async function saveSettings(configuration: Values, revision: number) {
    const value: PluginSettings = await write("settings", "PUT", {
      plugin: plugin.id,
      revision,
      configuration,
      schema_version: settings?.schema_version,
    });
    await cache.cancelQueries({ queryKey: settingsKey });
    cache.setQueryData<PluginSettings>(settingsKey, (old) =>
      old && old.revision > value.revision ? old : value,
    );
    await snapshot.refetch();
    return structuredClone(value);
  }
  async function submitEvent(kind: string, payload: Values, event_id: string) {
    if (!snapshot.data || snapshot.isError || plugin.state !== "active")
      throw Error("Bedienung nicht verfügbar.");
    const result: Receipt = await write("events", "POST", {
      event_id,
      kind,
      payload,
      version: plugin.version,
      revision: settings?.revision,
      epoch: snapshot.data.epoch,
    });
    await snapshot.refetch();
    return result;
  }
  async function eventStatus(id: string, epoch = snapshot.data?.epoch) {
    if (!epoch) throw Error("Keine Sitzung.");
    const url = endpoint(`events/${encodeURIComponent(id)}`);
    url.searchParams.set("epoch", epoch);
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok) throw Error("Bedienung nicht gefunden.");
    const result: Receipt = await response.json();
    if (result.status !== "pending") await snapshot.refetch();
    return result;
  }
  const component = useMemo(() => {
    const url = new URL(`api/v1/plugins/${encodeURIComponent(plugin.id)}/view.mjs`, document.baseURI);
    url.searchParams.set("version", plugin.version);
    return lazy(async () => {
      const loaded = await import(/* @vite-ignore */ url.href);
      if (typeof loaded.default !== "function") throw Error("Missing component");
      return { default: loaded.default as ComponentType<ViewProps> };
    });
  }, [plugin.id, plugin.version]);
  if (plugin.view?.design_system_version !== __KALEIDO_KIT_VERSION__)
    return (
      <Alert tone="warning">
        Diese Ansicht benötigt UI Kit {plugin.view?.design_system_version}. Installiert ist{" "}
        {__KALEIDO_KIT_VERSION__}. Du kannst das Modul weiterhin verwalten.
      </Alert>
    );
  const Module = component;
  return (
    <ViewBoundary key={`${plugin.id}:${plugin.version}`}>
      <Suspense fallback={<Loading />}>
        <GuardNotice plugin={plugin} stale={unavailable} />
        <Module
          pluginId={plugin.id}
          Navigation={Navigation}
          schema={structuredClone(settings?.schema)}
          host={{
            sending: Boolean(status.data?.sending),
            connected: Boolean(
              status.data?.database && status.data?.prisma && status.data?.home_assistant,
            ),
            stale: unavailable,
            loading: snapshot.isPending || status.isPending || lamps.isPending,
            targetState: status.data?.prisma_targets?.reason,
            guarded: Boolean(plugin.guarded?.length),
          }}
          devices={
            lamps.data?.ready && !lamps.isError
              ? [
                  ...lamps.data.devices.map((d) => ({ ...d, kind: "light" })),
                  ...(switches.data?.ready && !switches.isError
                    ? switches.data.devices.map((d) => ({ ...d, kind: "switch" }))
                    : []),
                ]
              : undefined
          }
          listSequences={() => read("sequences")}
          saveSequence={(change) => write("sequences", "PUT", { ...change, plugin: plugin.id })}
          previewFrame={async (key, revision, position) =>
            (await read("browse", { key, revision: String(revision), position: String(position) })).frame
          }
          readLiveColor={readLiveColor}
          dataPage={(table, after = "", prefix = "", limit = 12) =>
            read("browse", { table, after, prefix, limit: String(limit) })
          }
          setActive={async (enabled) => {
            await write("active", "PUT", { enabled });
            await Promise.all([cache.invalidateQueries({ queryKey: ["plugins"] }), snapshot.refetch()]);
          }}
          lightGroups={slots[0]?.options.map(({ id, name, members }) => ({
            id,
            name,
            members: members?.slice() ?? [],
            slot: slots.find((row) => row.choice === id)?.key,
          }))}
          selectGroup={async (id, selected) => {
            const bound = slots.find((row) => row.choice === id);
            if (!info.data || !slots[0]?.options.some((item) => item.id === id))
              throw Error("Gruppe nicht verfügbar.");
            if (Boolean(bound) === selected) return;
            const slot = bound ?? slots.find((row) => !row.choice);
            if (!slot) throw Error("Wähle zuerst eine andere Gruppe ab.");
            try {
              await write("links", "PUT", {
                plugin: plugin.id,
                revision: info.data.revision,
                changes: { [slot.key]: selected ? id : null },
              });
            } finally {
              await info.refetch();
            }
          }}
          links={
            !stale && !info.isError && info.data?.ready
              ? info.data.rows.map(({ key, label, status, required, kind, displayName, members }) => ({
                  displayName,
                  members: members?.slice(),
                  key,
                  label,
                  status,
                  required,
                  kind,
                }))
              : undefined
          }
          lampNames={
            !stale && !lamps.isError && lamps.data?.ready
              ? Object.fromEntries(lamps.data.devices.map((d) => [d.resource, d.name || d.resource]))
              : undefined
          }
          configuration={structuredClone(settings?.configuration ?? {})}
          revision={settings?.revision ?? 0}
          schemaVersion={settings?.schema_version ?? 0}
          readOnly={readOnly}
          lastDecision={structuredClone(snapshot.data?.lastDecision ?? null)}
          execution={structuredClone(snapshot.data?.execution ?? {})}
          saveSettings={saveSettings}
          submitEvent={submitEvent}
          eventStatus={eventStatus}
          state={plugin.state}
          DevicePicker={DevicePicker}
          PermissionPrompt={PermissionPrompt}
        />
      </Suspense>
    </ViewBoundary>
  );
}

export function PluginPanel({
  plugin,
  settings,
  stale,
}: {
  plugin: Plugin;
  settings: boolean;
  stale: boolean;
}) {
  const query = useQuery<PluginSettings>({
    queryKey: ["settings", plugin.id, plugin.version],
    queryFn: async () => {
      const response = await fetch(
        new URL(`api/v1/plugins/${encodeURIComponent(plugin.id)}/settings`, document.baseURI),
      );
      if (!response.ok) throw Error("Settings unavailable");
      return response.json();
    },
    enabled: Boolean(plugin.settings),
    retry: 1,
    refetchOnWindowFocus: false,
  });
  return (
    <PluginContext.Provider value={plugin.id}>
      {!plugin.view?.standalone && (
        <PageHeader
          title={settings ? "Einstellungen" : (plugin.view?.title ?? plugin.id)}
          description={`${pluginName(plugin.id)} · Version ${plugin.version} · ${states[plugin.state]}`}
        />
      )}
      {stale && <Alert tone="warning">Moduldaten sind veraltet. Änderungen sind gesperrt.</Alert>}
      {plugin.settings && !query.data ? (
        query.isError || query.isPaused ? (
          <ErrorState>
            Die Einstellungen sind nicht erreichbar.{" "}
            <Button variant="outline" onClick={() => query.refetch()}>
              Erneut versuchen
            </Button>
          </ErrorState>
        ) : (
          <Loading />
        )
      ) : settings && query.data ? (
        <ConfigurationEditor
          key={`${plugin.id}:${plugin.version}`}
          plugin={plugin}
          initial={query.data}
          readOnly={stale || query.isError || query.isPaused}
        />
      ) : (
        <View plugin={plugin} settings={query.data} stale={stale || query.isError || query.isPaused} />
      )}
    </PluginContext.Provider>
  );
}
