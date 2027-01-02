import { Mantine } from "@kaleido/design-system";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Grip, Pencil, Plus } from "lucide-react";
import { useState } from "react";
import GridLayout, { noCompactor, useContainerWidth, type Layout } from "react-grid-layout";
import { pluginName, request, states, useData, type Plugin, type Status } from "./api";
import { ProviderContent } from "./dashboard-provider";
import { SystemResources } from "./dashboard-resources";
import "react-grid-layout/css/styles.css";
import "./dashboard.css";

type Surface = "desktop" | "mobile";
type Position = { x: number; y: number; w: number; h: number };
type Tile = {
  id: string;
  source: string;
  display: string;
  desktop: Position;
  mobile: Position;
};
type Configuration = { version: 1; tiles: Tile[] };
type Saved = { revision: number; configuration: Configuration | null };
type Source = { id: string; label: string; display?: string };
const system: Source = { id: "system:connections", label: "Verbindungen" };
const resources: Source = { id: "system:resources", label: "Systemressourcen" };
const moduleSource = (id: string): Source => ({
  id: `plugin:${id}/status`,
  label: pluginName(id),
});
const mobileWidth = 640;
const columns: Record<Surface, number> = { desktop: 12, mobile: 4 };
const providers = (plugin: Plugin): Source[] => [
  ...(plugin.activity ? [{id: `plugin:${plugin.id}/activity`, label: `Aktivität · ${pluginName(plugin.id)}`, display:"timeline"}] : []),
  ...Object.entries(plugin.dashboard ?? {}).map(([key, element]) => ({
    id: `plugin:${plugin.id}/element/${key}`,
    label: element.label,
    display: element.display,
  })),
];
const displays: Record<string, string> = {
  status: "Kurzansicht",
  progress: "Fortschritt",
  timeline: "Verlauf",
};

function position(tiles: Tile[], surface: Surface): Position {
  const y = Math.max(0, ...tiles.map((tile) => tile[surface].y + tile[surface].h));
  return { x: 0, y, w: surface === "desktop" ? 6 : 4, h: 4 };
}

function defaultLayout(sources: Source[]): Configuration {
  return {
    version: 1,
    tiles: sources.slice(0, 12).map(({ id, display }, index) => ({
      id,
      source: id,
      display: display ?? "status",
      desktop: { x: (index % 2) * 6, y: Math.floor(index / 2) * 4, w: 6, h: 4 },
      mobile: { x: 0, y: index * 4, w: 4, h: 4 },
    })),
  };
}

function Connections() {
  const status = useData<Status>("status");
  if (!status.data || status.isError) return <Mantine.Text>Stand nicht verfügbar.</Mantine.Text>;
  return (
    <dl className="dashboard-connections">
      {(
        [
          ["Prisma", status.data.prisma],
          ["Home Assistant", status.data.home_assistant],
          ["Datenbank", status.data.database],
        ] as const
      ).map(([name, ready]) => (
        <div key={name}>
          <dt>{name}</dt>
          <dd>
            <Mantine.Badge variant="default">{ready ? "Verbunden" : "Wartet"}</Mantine.Badge>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function TileContent({
  source,
  display,
  plugins,
  failed,
}: {
  source: string;
  display: string;
  plugins: Plugin[];
  failed: boolean;
}) {
  if (source === system.id) return <Connections />;
  if (source === resources.id) return <SystemResources />;
  if (source.startsWith("prisma:")) {
    const key = encodeURIComponent(source.slice("prisma:".length));
    const query = display === "timeline" ? "?history=1" : "";
    return <ProviderContent path={`dashboard-prisma/${key}${query}`} display={display} />;
  }
  const activity = /^plugin:([a-z0-9_]+)\/activity$/.exec(source);
  if (activity && !failed && plugins.some(({ id, activity: enabled }) => enabled && id === activity[1])) {
    return <ProviderContent path={`dashboard-activity/${activity[1]}`} display={display} />;
  }
  const provided = /^plugin:([a-z0-9_]+)\/element\/([a-z0-9_-]+)$/.exec(source);
  if (
    provided &&
    !failed &&
    plugins.some(({ id, dashboard }) => id === provided[1] && dashboard?.[provided[2]])
  ) {
    return <ProviderContent path={`plugins/${provided[1]}/dashboard/${provided[2]}`} display={display} />;
  }
  const plugin = plugins.find(({ id }) => moduleSource(id).id === source);
  if (failed || !plugin) return <Mantine.Text>Dieses Modul ist derzeit nicht verfügbar.</Mantine.Text>;
  return (
    <Mantine.Stack gap="xs">
      <Mantine.Badge variant="default">{states[plugin.state]}</Mantine.Badge>
      <Mantine.Button component="a" variant="default" href={`#module/${plugin.id}`}>
        Modul öffnen
      </Mantine.Button>
    </Mantine.Stack>
  );
}

async function write(path: string, method: "PUT" | "POST", payload: object) {
  const response = await fetch(new URL(`api/v1/${path}`, document.baseURI), {
    method,
    headers: { "Content-Type": "application/json", "X-Kaleido-Request": "1" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw Error(String(response.status));
}

export default function Dashboard({ plugin }: { plugin?: string }) {
  const scope = plugin ? `module:${plugin}` : "home";
  const path = `dashboards/${scope}`;
  const cache = useQueryClient();
  const saved = useQuery({ queryKey: [path], queryFn: () => request<Saved>(path), retry: false });
  const modules = useData<Plugin[]>("plugins");
  const plugins = modules.data ?? [];
  const moduleSources = [system, resources, ...plugins.flatMap((item) => [moduleSource(item.id), ...providers(item)])];
  const currentPlugin = plugins.find(({ id }) => id === plugin);
  const defaults = defaultLayout(
    plugin ? [moduleSource(plugin), ...(currentPlugin ? providers(currentPlugin) : [])] : moduleSources,
  );
  const { width, containerRef, mounted } = useContainerWidth();
  const [draft, setDraft] = useState<Configuration | null>(null);
  const [revision, setRevision] = useState(0);
  const [surface, setSurface] = useState<Surface>();
  const [source, setSource] = useState(system.id);
  const [selected, setSelected] = useState("");
  const [review, setReview] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const [restoreTo, setRestoreTo] = useState("0");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const view = saved.data?.configuration ?? defaults;
  const config = draft ?? view;
  const prismaCatalog = useQuery({
    queryKey: ["dashboard-prisma"],
    queryFn: () => request<{ items: Source[] }>("dashboard-prisma"),
    enabled: draft !== null || view.tiles.some(({ source }) => source.startsWith("prisma:")),
    staleTime: 30000,
    retry: false,
  });
  const sources = [...moduleSources, ...(prismaCatalog.data?.items ?? [])];
  const device = (draft && surface) || (width < mobileWidth ? "mobile" : "desktop");
  const active = draft?.tiles.find(({ id }) => id === selected);
  const specialized = sources.find(({ id }) => id === active?.source)?.display ?? "status";
  const history = useQuery({
    queryKey: [path, "history"],
    queryFn: () => request<{ revisions: number[] }>(`${path}/history`),
    enabled: restoring,
  });
  const name = (id: string) => sources.find((item) => item.id === id)?.label ?? "Quelle fehlt";

  function start() {
    if (!saved.data) return;
    setRevision(saved.data.revision);
    setSurface(device);
    setDraft(view);
    setSelected(view.tiles[0]?.id ?? "");
    setNotice("");
  }

  function add() {
    if (!draft || draft.tiles.length >= 32) return;
    const tile = {
      id: Array.from(crypto.getRandomValues(new Uint32Array(4)), (part) => part.toString(16)).join("-"),
      source,
      display: sources.find(({ id }) => id === source)?.display ?? "status",
      desktop: position(draft.tiles, "desktop"),
      mobile: position(draft.tiles, "mobile"),
    };
    setDraft({ ...draft, tiles: [...draft.tiles, tile] });
    setSelected(tile.id);
  }

  function updateLayout(layout: Layout) {
    if (!draft) return;
    const locations = new Map(layout.map(({ i, x, y, w, h }) => [i, { x, y, w, h }]));
    setDraft(
      (current) =>
        current && {
          ...current,
          tiles: current.tiles.map((tile) => ({
            ...tile,
            [device]: locations.get(tile.id) ?? tile[device],
          })),
        },
    );
  }

  function editPosition(key: keyof Position, value: string) {
    if (!active || value === "") return;
    const bounds = {
      x: [0, columns[device] - active[device].w],
      y: [0, 512],
      w: [1, columns[device] - active[device].x],
      h: [1, 24],
    };
    const [min, max] = bounds[key];
    const number = Number(value) - (key === "x" || key === "y" ? 1 : 0);
    if (!Number.isInteger(number) || number < min || number > max) return;
    const next = { ...active[device], [key]: number };
    const overlaps = config.tiles.some((tile) => {
      if (tile.id === selected) return false;
      const other = tile[device];
      return (
        next.x < other.x + other.w &&
        other.x < next.x + next.w &&
        next.y < other.y + other.h &&
        other.y < next.y + next.h
      );
    });
    if (!overlaps) {
      updateLayout([{ i: selected, ...next }]);
      setNotice("");
    } else setNotice("An dieser Stelle steht schon ein Element.");
  }

  async function commit(restore = false) {
    if (busy) return;
    setBusy(true);
    setNotice("");
    try {
      if (restore) {
        await write(`${path}/restore`, "POST", { revision, restore_revision: Number(restoreTo) });
      } else {
        await write(path, "PUT", { revision, configuration: draft });
      }
      await Promise.all([saved.refetch(), cache.invalidateQueries({ queryKey: [path, "history"] })]);
      setDraft(null);
      setReview(false);
      setRestoring(false);
      setNotice(restore ? "Ansicht wiederhergestellt." : "Ansicht gespeichert.");
    } catch (error) {
      const conflict = error instanceof Error && error.message === "409";
      setReview(false);
      setRestoring(false);
      if (conflict) await saved.refetch();
      setNotice(
        conflict
          ? "Die Ansicht wurde anderswo geändert. Verwirf deinen Entwurf und öffne die Bearbeitung erneut."
          : "Die Änderung konnte nicht gespeichert werden.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Mantine.Stack gap="md">
      <Mantine.Group justify="space-between">
        <Mantine.Title order={1}>
          {plugin ? `Übersicht · ${pluginName(plugin)}` : "Übersicht"}
        </Mantine.Title>
        <Mantine.Group gap="xs">
          {!draft && (
            <Mantine.ActionIcon
              variant="default"
              size={44}
              onClick={start}
              disabled={!saved.data}
              aria-label="Ansicht bearbeiten"
            >
              <Pencil size={20} />
            </Mantine.ActionIcon>
          )}
          {!draft && (
            <Mantine.Button
              variant="default"
              disabled={!saved.data}
              onClick={() => {
                setRevision(saved.data?.revision ?? 0);
                setRestoreTo("0");
                setRestoring(true);
              }}
            >
              Wiederherstellen
            </Mantine.Button>
          )}
        </Mantine.Group>
      </Mantine.Group>
      {saved.isError && (
        <Mantine.Text role="status">Die gespeicherte Ansicht ist gerade nicht verfügbar.</Mantine.Text>
      )}
      {notice && <Mantine.Text role="status">{notice}</Mantine.Text>}
      {draft && (
        <Mantine.Paper withBorder p="md">
          <Mantine.Stack>
            <Mantine.Group align="end">
              <Mantine.NativeSelect
                label="Anordnung"
                value={device}
                onChange={(event) => setSurface(event.currentTarget.value as Surface)}
                data={[
                  { value: "desktop", label: "Desktop" },
                  { value: "mobile", label: "Handy" },
                ]}
              />
              <Mantine.NativeSelect
                label="Datenquelle"
                value={source}
                onChange={(event) => setSource(event.currentTarget.value)}
                data={sources.map(({ id, label }) => ({ value: id, label }))}
              />
              <Mantine.Button
                leftSection={<Plus size={16} />}
                onClick={add}
                disabled={draft.tiles.length >= 32}
              >
                Hinzufügen
              </Mantine.Button>
            </Mantine.Group>
            {active && (
              <Mantine.Group align="end">
                <Mantine.NativeSelect
                  label="Element"
                  value={selected}
                  onChange={(event) => setSelected(event.currentTarget.value)}
                  data={draft.tiles.map((tile, index) => ({
                    value: tile.id,
                    label: `${name(tile.source)} (${index + 1})`,
                  }))}
                />
                {specialized !== "status" && (
                  <Mantine.NativeSelect
                    label="Darstellung"
                    value={active.display}
                    data={["status", specialized].map((value) => ({ value, label: displays[value] }))}
                    onChange={(event) => {
                      const display = event.currentTarget.value;
                      setDraft({
                        ...draft,
                        tiles: draft.tiles.map((tile) =>
                          tile.id === selected ? { ...tile, display } : tile,
                        ),
                      });
                    }}
                  />
                )}
                {(
                  [
                    ["x", "Spalte"],
                    ["y", "Zeile"],
                  ] as const
                ).map(([key, label]) => (
                  <Mantine.TextInput
                    key={key}
                    type="number"
                    w={82}
                    label={label}
                    value={active[device][key] + (key === "x" || key === "y" ? 1 : 0)}
                    onChange={(event) => editPosition(key, event.currentTarget.value)}
                  />
                ))}
                <Mantine.NativeSelect
                  label="Breite"
                  value={String(active[device].w)}
                  data={Array.from({ length: columns[device] - active[device].x }, (_, index) =>
                    String(index + 1),
                  )}
                  onChange={(event) => editPosition("w", event.currentTarget.value)}
                />
                <Mantine.NativeSelect
                  label="Höhe"
                  value={String(active[device].h)}
                  data={Array.from({ length: 24 }, (_, index) => String(index + 1))}
                  onChange={(event) => editPosition("h", event.currentTarget.value)}
                />
                <Mantine.Button
                  variant="default"
                  onClick={() => {
                    const tiles = draft.tiles.filter(({ id }) => id !== selected);
                    setSelected(tiles[0]?.id ?? "");
                    setDraft({ ...draft, tiles });
                  }}
                >
                  Entfernen
                </Mantine.Button>
              </Mantine.Group>
            )}
            <Mantine.Group>
              <Mantine.Button onClick={() => setReview(true)}>Änderungen prüfen</Mantine.Button>
              <Mantine.Button
                variant="default"
                onClick={() => {
                  setDraft(null);
                  setNotice("");
                }}
              >
                Verwerfen
              </Mantine.Button>
            </Mantine.Group>
          </Mantine.Stack>
        </Mantine.Paper>
      )}
      {saved.isPending && <Mantine.Text role="status">Die Übersicht wird geladen.</Mantine.Text>}
      {saved.data && !config.tiles.length && <Mantine.Text>Deine Übersicht ist leer.</Mantine.Text>}
      <div ref={containerRef}>
        {mounted && saved.data && (
          <GridLayout
            key={device}
            width={width}
            gridConfig={{ cols: columns[device], rowHeight: 39, maxRows: 536 }}
            layout={config.tiles.map((tile) => ({ i: tile.id, ...tile[device], minH: 2, maxH: 24 }))}
            compactor={noCompactor}
            dragConfig={{ enabled: !!draft, handle: ".dashboard-handle" }}
            resizeConfig={{ enabled: !!draft }}
            onDragStop={updateLayout}
            onResizeStop={updateLayout}
          >
            {config.tiles.map((tile) => (
              <div key={tile.id} className="dashboard-element">
                <Mantine.Card withBorder padding="sm">
                  <Mantine.Group gap="xs" wrap="nowrap">
                    {draft && (
                      <span className="dashboard-handle" aria-hidden="true">
                        <Grip size={20} />
                      </span>
                    )}
                    <Mantine.Title order={2} size="h4">
                      {name(tile.source)}
                    </Mantine.Title>
                  </Mantine.Group>
                  <TileContent
                    source={tile.source}
                    display={tile.display}
                    plugins={plugins}
                    failed={modules.isError}
                  />
                </Mantine.Card>
              </div>
            ))}
          </GridLayout>
        )}
      </div>
      <Mantine.Modal title="Änderungen prüfen" opened={review} onClose={() => !busy && setReview(false)}>
        <Mantine.Stack>
          <Mantine.Text>
            {draft?.tiles.length ?? 0} Elemente. Die Anordnungen für Desktop und Handy werden gemeinsam
            gespeichert.
          </Mantine.Text>
          <Mantine.Button loading={busy} leftSection={<Check size={18} />} onClick={() => void commit()}>
            Speichern
          </Mantine.Button>
        </Mantine.Stack>
      </Mantine.Modal>
      <Mantine.Modal
        title="Ansicht wiederherstellen"
        opened={restoring}
        onClose={() => !busy && setRestoring(false)}
      >
        <Mantine.Stack>
          <Mantine.NativeSelect
            label="Stand"
            value={restoreTo}
            onChange={(event) => setRestoreTo(event.currentTarget.value)}
            data={[
              { value: "0", label: "Standardansicht" },
              ...(history.data?.revisions ?? [])
                .filter((id) => id !== revision)
                .map((id) => ({ value: String(id), label: `Gespeicherter Stand ${id}` })),
            ]}
          />
          {history.isError && <Mantine.Text>Frühere Stände sind gerade nicht verfügbar.</Mantine.Text>}
          <Mantine.Button loading={busy} onClick={() => void commit(true)}>
            Diese Ansicht übernehmen
          </Mantine.Button>
        </Mantine.Stack>
      </Mantine.Modal>
    </Mantine.Stack>
  );
}
