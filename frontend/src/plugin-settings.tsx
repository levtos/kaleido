import {
  Alert,
  Badge,
  Button,
  IconButton,
  Input,
  Select,
  SettingsGroup,
  SettingsRow,
  Switch,
  Textarea,
} from "@kaleido/design-system";
import { useQueryClient } from "@tanstack/react-query";
import { Download, RotateCcw, Upload } from "lucide-react";
import { useRef, useState, type FormEvent, type ReactNode } from "react";
import type { Plugin } from "./api";
import { DevicePicker, type DeviceType } from "./device-picker";
import "./plugin-settings.css";

type Values = Record<string, unknown>;
type Field = {
  title?: string;
  description?: string;
  type?: string;
  enum?: unknown[];
  default?: unknown;
  minimum?: number;
  maximum?: number;
  multipleOf?: number;
  minLength?: number;
  maxLength?: number;
  "x-unit"?: string;
  "x-group"?: string;
  "x-advanced"?: boolean;
  /** A string that names a Prisma lamp or cover is chosen from a list. */
  "x-contract"?: DeviceType;
};
export type PluginSettings = {
  plugin: string;
  revision: number;
  schema_version: number;
  schema: { properties?: Record<string, Field>; required?: string[] };
  configuration: Values;
};
const stringify = (values: unknown) => JSON.stringify(values, null, 2);
const structured = (field: Field) =>
  !field.enum && !["boolean", "string", "integer", "number"].includes(field.type ?? "");

function download(saved: PluginSettings) {
  const { plugin, schema_version, configuration } = saved;
  const url = URL.createObjectURL(
    new Blob([stringify({ plugin, schema_version, configuration })], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = `${plugin}-v${schema_version}.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function valueEditor(
  name: string,
  field: Field,
  value: unknown,
  required: boolean,
  update: (next: unknown) => void,
) {
  const label = field.title || name;
  if (field["x-contract"] && field.type === "string") {
    return (
      <DevicePicker
        label={label}
        type={field["x-contract"]}
        value={String(value ?? "")}
        onChange={(next) => update(next || undefined)}
      />
    );
  }
  if (field.enum) {
    return (
      <Select
        aria-label={label}
        required={required}
        value={JSON.stringify(value) ?? ""}
        onChange={(event) => update(event.target.value ? JSON.parse(event.target.value) : undefined)}
      >
        <option value="">Bitte wählen</option>
        {field.enum.map((item) => (
          <option key={JSON.stringify(item)} value={JSON.stringify(item)}>
            {String(item)}
          </option>
        ))}
      </Select>
    );
  }
  if (field.type === "boolean")
    return (
      <Switch
        aria-label={label}
        checked={value === true}
        onCheckedChange={(checked) => update(checked)}
      />
    );
  if (structured(field))
    return (
      <Textarea
        aria-label={label}
        rows={4}
        required={required}
        value={String(value ?? "")}
        onChange={(event) => update(event.target.value)}
      />
    );
  const numeric = field.type === "integer" || field.type === "number";
  return (
    <Input
      aria-label={label}
      type={numeric ? "number" : "text"}
      required={required}
      min={field.minimum}
      max={field.maximum}
      minLength={field.minLength}
      maxLength={field.maxLength}
      step={field.multipleOf ?? (field.type === "integer" ? 1 : "any")}
      value={String(value ?? "")}
      onChange={(event) =>
        update(
          numeric
            ? event.target.value === ""
              ? undefined
              : event.target.valueAsNumber
            : event.target.value,
        )
      }
    />
  );
}

export function ConfigurationEditor({
  plugin,
  initial,
  readOnly,
}: {
  plugin: Plugin;
  initial: PluginSettings;
  readOnly: boolean;
}) {
  const client = useQueryClient();
  const file = useRef<HTMLInputElement>(null);
  const [saved, setSaved] = useState(initial);
  const properties = saved.schema.properties ?? {};
  const fields: Record<string, Field> = Object.keys(properties).length
    ? properties
    : { $: { title: "Einstellungen" } };
  const raw = !Object.keys(properties).length;
  function toDraft(configuration: Values) {
    if (raw) return { $: stringify(configuration) };
    const result = { ...configuration };
    for (const [name, definition] of Object.entries(fields)) {
      if (!Object.hasOwn(result, name) && Object.hasOwn(definition, "default"))
        result[name] = definition.default;
      if (structured(definition)) result[name] = stringify(result[name]);
    }
    return result;
  }
  const [draft, setDraft] = useState<Values>(() => toDraft(initial.configuration));
  const [importedSchema, setImportedSchema] = useState(initial.schema_version);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "success" | "error" | "info"; text: string }>();
  const [conflict, setConflict] = useState(false);
  const disabled = busy || readOnly;
  function change(values: Values, revision = importedSchema) {
    setDraft(values);
    setImportedSchema(revision);
    setMessage(undefined);
    setDirty(true);
  }
  async function importSettings(selected: File) {
    setBusy(true);
    try {
      if (selected.size > 64 * 1024) throw Error();
      const data = JSON.parse(await selected.text());
      if (
        data.plugin !== plugin.id ||
        !Number.isSafeInteger(data.schema_version) ||
        data.schema_version < 1 ||
        data.schema_version > saved.schema_version ||
        !data.configuration ||
        Array.isArray(data.configuration) ||
        typeof data.configuration !== "object" ||
        Object.keys(data).some((key) => !["plugin", "schema_version", "configuration"].includes(key))
      )
        throw Error();
      change(toDraft(data.configuration), data.schema_version);
      setMessage({
        tone: "info",
        text: "Import zur Prüfung geladen. Erst Speichern übernimmt die Werte.",
      });
    } catch {
      setMessage({
        tone: "error",
        text: "Die Datei passt nicht zu diesem Plugin oder zu dieser Version.",
      });
    } finally {
      setBusy(false);
    }
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    if (disabled || !dirty || conflict) return;
    setBusy(true);
    setMessage(undefined);
    try {
      const values = { ...draft };
      for (const [name, field] of Object.entries(fields)) {
        if (structured(field)) values[name] = draft[name] ? JSON.parse(String(draft[name])) : undefined;
      }
      const response = await fetch(
        new URL(`api/v1/plugins/${encodeURIComponent(plugin.id)}/settings`, document.baseURI),
        {
          method: "PUT",
          headers: { "Content-Type": "application/json", "X-Kaleido-Request": "1" },
          body: JSON.stringify({
            plugin: plugin.id,
            revision: saved.revision,
            schema_version: importedSchema,
            configuration: raw ? values.$ : values,
          }),
        },
      );
      if (response.status === 409) {
        setConflict(true);
        setMessage({
          tone: "error",
          text: "Die Einstellungen wurden woanders geändert. Lade den neuen Stand, bevor du weiterarbeitest.",
        });
        return;
      }
      if (!response.ok) throw Error();
      const updated: PluginSettings = await response.json();
      setSaved(updated);
      setDraft(toDraft(updated.configuration));
      setImportedSchema(updated.schema_version);
      setDirty(false);
      client.setQueryData(["settings", plugin.id, plugin.version], updated);
      setMessage({ tone: "success", text: "Einstellungen gespeichert." });
    } catch {
      setMessage({
        tone: "error",
        text: "Speichern hat nicht geklappt. Prüfe deine Eingaben und die Verbindung.",
      });
    } finally {
      setBusy(false);
    }
  }

  const groups = new Map<string, ReactNode[]>();
  for (const [name, field] of Object.entries(fields)) {
    const group = field["x-advanced"] ? "Erweitert" : (field["x-group"] ?? "Allgemein");
    const label = field.title || name;
    const hint = [
      field.description,
      field.minimum !== undefined && field.maximum !== undefined
        ? `${field.minimum} bis ${field.maximum} ${field["x-unit"] ?? ""}`
        : "",
      field.default !== undefined
        ? `Vorgabe: ${typeof field.default === "boolean" ? (field.default ? "Ein" : "Aus") : JSON.stringify(field.default)}`
        : "",
    ]
      .filter(Boolean)
      .join(" · ");
    const items = groups.get(group) ?? [];
    const update = (value: unknown) => change({ ...draft, [name]: value });
    const required = raw || saved.schema.required?.includes(name) === true;
    items.push(
      <SettingsRow key={name} label={label} description={hint}>
        <div className="parameter">
          {valueEditor(name, field, draft[name], required, update)}
          {field["x-unit"] && <span className="kd-muted">{field["x-unit"]}</span>}
          <IconButton
            type="button"
            label={`${label} zurücksetzen`}
            onClick={() => update(raw ? "{}" : toDraft({})[name])}
          >
            <RotateCcw />
          </IconButton>
        </div>
      </SettingsRow>,
    );
    groups.set(group, items);
  }

  return (
    <form className="plugin-form" onSubmit={save}>
      <div className="parameter-toolbar">
        <Badge>Stand {saved.revision}</Badge>
        {dirty && <Badge tone="warning">Ungespeichert</Badge>}
        <Button type="button" variant="outline" onClick={() => download(saved)}>
          <Download />
          Exportieren
        </Button>
        <input
          hidden
          ref={file}
          type="file"
          accept=".json,application/json"
          aria-label="Einstellungsdatei"
          onChange={(event) => {
            const selected = event.target.files?.[0];
            event.target.value = "";
            if (selected) void importSettings(selected);
          }}
        />
        <Button
          type="button"
          variant="outline"
          disabled={disabled || conflict}
          onClick={() => file.current?.click()}
        >
          <Upload />
          Importieren
        </Button>
      </div>
      <fieldset disabled={disabled || conflict}>
        {[...groups].map(([group, items]) =>
          group === "Erweitert" ? (
            <details key={group}>
              <summary>Erweitert</summary>
              <SettingsGroup title="Erweiterte Einstellungen">{items}</SettingsGroup>
            </details>
          ) : (
            <SettingsGroup key={group} title={group}>
              {items}
            </SettingsGroup>
          ),
        )}
      </fieldset>
      {message && <Alert tone={message.tone}>{message.text}</Alert>}
      {conflict ? (
        <Button type="button" onClick={() => location.reload()}>
          Aktuellen Stand laden
        </Button>
      ) : (
        <div className="parameter-toolbar">
          <Button
            type="button"
            variant="ghost"
            disabled={disabled}
            onClick={() => change(toDraft({}), saved.schema_version)}
          >
            <RotateCcw />
            Alle zurücksetzen
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={!dirty || disabled}
            onClick={() => {
              setDraft(toDraft(saved.configuration));
              setDirty(false);
              setMessage(undefined);
              setImportedSchema(saved.schema_version);
            }}
          >
            Verwerfen
          </Button>
          <Button type="submit" disabled={!dirty || disabled} loading={busy}>
            Speichern
          </Button>
        </div>
      )}
    </form>
  );
}
