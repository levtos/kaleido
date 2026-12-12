import { Alert, Button, ErrorState, Loading, PageHeader } from "@kaleido/design-system";
import { useQuery } from "@tanstack/react-query";
import { Component, lazy, Suspense, useMemo, type ComponentType, type ReactNode } from "react";
import { type Plugin, states } from "./api";
import { ConfigurationEditor, type PluginSettings } from "./plugin-settings";

declare const __KALEIDO_KIT_VERSION__: string;
type ViewProps = { pluginId: string; configuration: Record<string, unknown>; state: Plugin["state"] };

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

function View({ plugin, configuration }: { plugin: Plugin; configuration: Record<string, unknown> }) {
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
    <ViewBoundary key={plugin.id + ":" + plugin.version}>
      <Suspense fallback={<Loading />}>
        <Module
          pluginId={plugin.id}
          configuration={structuredClone(configuration)}
          state={plugin.state}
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
    <>
      <PageHeader
        title={settings ? "Einstellungen" : (plugin.view?.title ?? plugin.id)}
        description={`${plugin.id} · Version ${plugin.version} · ${states[plugin.state]}`}
      />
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
          key={plugin.id + ":" + plugin.version}
          plugin={plugin}
          initial={query.data}
          readOnly={stale || query.isError || query.isPaused}
        />
      ) : (
        <View plugin={plugin} configuration={query.data?.configuration ?? {}} />
      )}
    </>
  );
}
