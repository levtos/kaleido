import { Button, Combobox, Input } from "@kaleido/design-system";
import { useQuery } from "@tanstack/react-query";
import { createContext, useContext, useState } from "react";
import { pluginName } from "./api";
import "./device-picker.css";

export type DeviceType = "resource.light" | "resource.cover";
export type Device = {
  resource: string;
  name: string | null;
  device: string | null;
  permission: "granted" | "only_on" | "missing" | "rejected" | "unknown";
  reason?: string;
};
type Devices = { ready: boolean; pending: number; devices: Device[] };
export type DevicePickerProps = {
  value: string;
  onChange: (value: string) => void;
  label: string;
  type?: DeviceType;
  disabled?: boolean;
  /** Resources chosen elsewhere in the same list. */
  exclude?: string[];
};

/** The plugin whose settings are shown. Its permissions decide the sentence below a lamp. */
export const PluginContext = createContext("");

const WORDS = {
  "resource.light": { one: "Lampe", switches: "schalten", on: "einschalten" },
  "resource.cover": { one: "Rollo", switches: "bewegen", on: "öffnen" },
};
const CONTRACT = "[a-z][a-z0-9_.\\-]{0,127}";

export function DevicePicker({
  value,
  onChange,
  label,
  type = "resource.light",
  disabled,
  exclude = [],
}: DevicePickerProps) {
  const plugin = useContext(PluginContext);
  // Once somebody types, a list that becomes reachable must not replace the field.
  const [typing, setTyping] = useState(false);
  const query = useDevices(plugin, type);
  const devices = query.data?.ready ? query.data.devices : undefined;
  const known = new Map(devices?.map((item) => [item.resource, item]));
  const current = known.get(value);
  const manual = typing || (!query.isPending && !devices);
  const items = (devices ?? [])
    .map((item) => item.resource)
    .filter((id) => id === value || !exclude.includes(id));
  if (value && !known.has(value)) items.push(value);
  const words = WORDS[type];
  const owner = `kaleido:${plugin}`;

  function note(): [string, string] | null {
    if (query.isPending) return ["neutral", "Liste wird geladen …"];
    if (!devices)
      return ["neutral", "Die Liste ist gerade nicht erreichbar. Du kannst die Kennung eintippen."];
    if (!value)
      return devices.length
        ? null
        : ["neutral", `Prisma veröffentlicht noch kein passendes Gerät (${words.one}).`];
    if (!current) return ["warning", "Prisma veröffentlicht nichts mit dieser Kennung."];
    const who = pluginName(plugin);
    const device = current.device ? `das Gerät „${current.device}“` : "das zugehörige Gerät";
    switch (current.permission) {
      case "granted":
        return [
          "success",
          `${who} darf ${words.one === "Lampe" ? "diese Lampe" : "dieses Rollo"} ${words.switches}.`,
        ];
      case "only_on":
        return ["success", `${who} darf hier nur ${words.on}.`];
      case "rejected":
        return ["warning", `Freigegeben, aber gesperrt: ${current.reason}`];
      case "missing":
        return [
          "warning",
          `Noch keine Freigabe: Trage ${device} in den App-Optionen von Kaleido unter „authority“ mit owner „${owner}“ und registry_id ein. Starte Kaleido danach neu.`,
        ];
      default:
        return [
          "neutral",
          query.data?.pending
            ? "Die Freigabe wird noch geprüft …"
            : "Die Freigabe ist gerade nicht prüfbar.",
        ];
    }
  }
  const message = note();

  return (
    <div className="device-picker">
      <div className="device-picker-field">
        {manual ? (
          <Input
            type="text"
            required
            pattern={CONTRACT}
            maxLength={128}
            autoCapitalize="none"
            spellCheck={false}
            aria-label={label}
            placeholder="Kennung"
            value={value}
            disabled={disabled}
            onFocus={() => setTyping(true)}
            onChange={(event) => onChange(event.target.value)}
          />
        ) : (
          <Combobox
            label={label}
            placeholder="Aus der Liste wählen"
            required
            disabled={disabled}
            items={items}
            value={value || null}
            onChange={(next) => onChange(next ?? "")}
            itemLabel={(id) => known.get(id)?.name || id}
            itemDescription={(id) => {
              const item = known.get(id);
              if (!item) return undefined;
              const locked = item.permission === "missing" || item.permission === "rejected";
              return [item.name ? id : "", locked ? "ohne Freigabe" : ""].filter(Boolean).join(" · ");
            }}
          />
        )}
        {(devices || typing) && (
          <Button type="button" variant="ghost" disabled={disabled} onClick={() => setTyping(!typing)}>
            {manual ? "Aus Liste wählen" : "Eintippen"}
          </Button>
        )}
      </div>
      {!manual && current?.name && <code className="kd-muted">{value}</code>}
      {manual && current?.name && <span className="kd-muted">{current.name}</span>}
      {message && (
        <span className="device-picker-note" data-tone={message[0]}>
          {message[0] === "warning" && "⚠ Achtung! "}
          {message[1]}
        </span>
      )}
      {!!query.data?.pending && <span className="kd-muted">Namen werden noch geladen …</span>}
    </div>
  );
}

export function useDevices(plugin: string, type: DeviceType | "resource.switch", enabled = true) {
  return useQuery<Devices>({
    queryKey: ["devices", plugin, type],
    queryFn: async ({ signal }) => {
      const url = new URL(`api/v1/plugins/${encodeURIComponent(plugin)}/devices`, document.baseURI);
      url.searchParams.set("type", type);
      const response = await fetch(url, { signal, cache: "no-store" });
      if (!response.ok) throw Error("Geräteliste nicht verfügbar");
      return response.json();
    },
    retry: false,
    enabled,
    // Names arrive one by one. Permissions change after a swap in Prisma or a restart.
    refetchInterval: (current) => (current.state.data?.pending ? 3000 : 15000),
  });
}
