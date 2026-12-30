import { Alert, Button, Input, SettingsGroup, SettingsRow, StatusBadge } from "@kaleido/design-system";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { PackageOpen, Download } from "lucide-react";
import { useState } from "react";
import { pluginName, ownerName, useData, type Plugin } from "./api";

async function put(path: string, data: object) {
  const result = await fetch(new URL("api/v1/" + path, document.baseURI), {
    method: "PUT",
    headers: { "X-Kaleido-Request": "1", "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  if (!result.ok) throw new Error(String(result.status));
}

type Offer = {
  plugin: string;
  name: string;
  description: string;
  changes: string;
  installed: string | null;
  version: string;
  digest: string;
  online: boolean;
  icon?: string;
};
export function Packages() {
  const query = useData<{
    items: Offer[];
    failed: number;
    offline: boolean;
    restored?: Record<string, string>;
  }>("packages");
  const client = useQueryClient();
  const action = useMutation({
    mutationFn: (offer: Offer) => put("packages", { plugin: offer.plugin, digest: offer.digest }),
    onSettled: () => client.invalidateQueries(),
  });
  if (!query.data?.items)
    return query.isError ? (
      <Alert tone="warning">
        Der Ordner lässt sich gerade nicht öffnen. Prüfe die Freigabe und warte kurz.
      </Alert>
    ) : null;
  return (
    <SettingsGroup title="Plugins hinzufügen">
      <div className="grid gap-3 p-4">
        <p>
          Lege die Plugin-Datei im Netzwerkordner <strong>share → Kaleido</strong> ab. Sie erscheint hier
          von selbst. Aktiviere nur Dateien aus einer Quelle, der du vertraust.
        </p>
        {Object.entries(query.data.restored ?? {}).map(([name, version]) => (
          <Alert key={name} tone="warning">
            {pluginName(name)} konnte nicht starten. Kaleido hat Version {version} wiederhergestellt.
          </Alert>
        ))}
        {query.data.offline && (
          <p>Die Online-Suche ist gerade nicht möglich. Der Ordner funktioniert weiter.</p>
        )}
        {query.data.failed > 0 && (
          <Alert tone="warning">
            Eine Datei ist unvollständig oder passt nicht. Warte, bis sie fertig kopiert ist. Wenn das
            nicht hilft, lade sie erneut herunter.
          </Alert>
        )}
        {action.isError && (
          <Alert tone="error">
            {action.variables.installed
              ? "Das Update hat nicht geklappt. Prüfe unten, welche Version läuft."
              : "Die Datei konnte nicht gestartet werden. Prüfe die Version und lade sie erneut herunter."}
          </Alert>
        )}
        {action.isSuccess && (
          <Alert tone="success">
            {action.variables.name} {action.variables.version} ist da.{" "}
            {action.variables.installed
              ? "Die Einstellungen bleiben erhalten."
              : "Öffne das Plugin, um es einzurichten. Es darf noch nichts schalten."}
          </Alert>
        )}
        {query.data.items.map((item) => (
          <div
            className="grid gap-3 justify-items-start"
            key={item.digest}
            style={{ overflowWrap: "anywhere" }}
          >
            <SettingsRow
              icon={
                item.icon ? (
                  <img alt="" width="32" height="32" src={"data:image/png;base64," + item.icon} />
                ) : item.online ? (
                  <Download />
                ) : (
                  <PackageOpen />
                )
              }
              label={item.name}
              description={item.description}
            >
              <StatusBadge tone={item.installed ? "success" : "info"}>
                {item.installed ? "Update verfügbar" : "Im Ordner gefunden"}
              </StatusBadge>
            </SettingsRow>
            <p>
              {item.installed ? "Installiert: " + item.installed + " · Neu: " : "Version "}
              {item.version}
            </p>
            <details>
              <summary>Was ist neu?</summary>
              <p style={{ whiteSpace: "pre-wrap" }}>{item.changes}</p>
            </details>
            <p>
              {item.installed
                ? "Beim Update startet nur dieses Plugin neu. Schlägt der Starttest fehl, bleibt die alte Version."
                : "Danach kannst du das Plugin einrichten. Kaleido muss nicht neu starten."}
            </p>
            <Button
              disabled={action.isPending}
              loading={action.isPending && action.variables.digest === item.digest}
              onClick={() => action.mutate(item)}
            >
              {item.installed ? "Aktualisieren" : "Aktivieren"}
            </Button>
          </div>
        ))}
      </div>
    </SettingsGroup>
  );
}

type Access = {
  resource: string;
  name: string;
  owner: string;
  kind: string;
  reference: string;
  limited: boolean;
};
type Choices = { revision: number; items: Access[] };
export function Permission({ plugin, resource }: { plugin: string; resource: string }) {
  const query = useData<Choices>("permissions");
  const row = query.data?.items?.find((d) => d.resource === resource);
  const client = useQueryClient();
  const change = useMutation({
    mutationFn: async () => {
      if (!row || !query.data) return;
      await put("permissions", {
        resource,
        plugin,
        revision: query.data.revision,
        reference: row.reference,
        allow: row.owner === "keiner",
      });
    },
    onSettled: () => client.invalidateQueries(),
  });
  if (!row)
    return <p>Die Freigabe kann noch nicht geprüft werden. Prüfe die Verbindung unter „Status“.</p>;
  const granted = row.owner === "kaleido:" + plugin;
  if (!granted && row.owner !== "keiner")
    return <p>{ownerName(row.owner)} hat die Erlaubnis. Nimm sie zuerst in der Hoheitsliste zurück.</p>;
  return (
    <div className="grid gap-2 justify-items-start p-4">
      <p>
        {granted
          ? pluginName(plugin) + " darf dieses Gerät schalten."
          : "Darf " +
            pluginName(plugin) +
            (row.kind === "light" ? " diese Lampe" : " diesen Schalter") +
            " schalten?"}
      </p>
      {row.limited && <p>Nur Einschalten ist erlaubt.</p>}
      <Button
        type="button"
        variant={granted ? "outline" : "default"}
        loading={change.isPending}
        onClick={() => change.mutate()}
      >
        {granted ? "Erlaubnis zurücknehmen" : "Erlauben"}
      </Button>
      {change.isError && (
        <Alert tone="warning">
          Das ging nicht. Prüfe die Verbindung und wähle ein einzelnes Gerät. Die Liste wird neu geladen.
        </Alert>
      )}
    </div>
  );
}

export function Permissions() {
  const plugins = useData<Plugin[]>("plugins");
  const devices = useData<Choices>("permissions");
  const [plugin, choose] = useState("");
  const [resource, select] = useState("");
  const selected = plugin || plugins.data?.[0]?.id;
  if (!selected) return null;
  return (
    <SettingsGroup title="Erlaubnis ändern">
      <SettingsRow label="Plugin">
        <select
          data-slot="input"
          aria-label="Plugin wählen"
          value={selected}
          onChange={(event) => choose(event.target.value)}
        >
          {plugins.data?.map((item) => (
            <option key={item.id} value={item.id}>
              {pluginName(item.id)}
            </option>
          ))}
        </select>
      </SettingsRow>
      {devices.data?.items?.length ? (
        <SettingsRow label="Gerät">
          <select
            data-slot="input"
            aria-label="Gerät wählen"
            value={resource}
            onChange={(event) => select(event.target.value)}
          >
            <option value="">Bitte auswählen</option>
            {devices.data.items.map((row) => (
              <option key={row.resource} value={row.resource}>
                {row.name}
              </option>
            ))}
          </select>
        </SettingsRow>
      ) : (
        <p className="p-4">
          Noch kein Gerät gefunden. Lege es in Prisma an und prüfe die Verbindung unter „Status“.
        </p>
      )}
      {resource && <Permission key={resource + selected} plugin={selected} resource={resource} />}
    </SettingsGroup>
  );
}

export function DatabaseSetup() {
  const [checked, mark] = useState(false);
  const query = useQueryClient();
  const action = useMutation({
    mutationFn: async ({ form, save }: { form: HTMLFormElement; save: boolean }) => {
      const fields = new FormData(form);
      await put("database", { ...Object.fromEntries(fields.entries()), tls: fields.has("tls"), save });
    },
    onSuccess: (_, v) => {
      mark(!v.save);
      if (v.save) query.invalidateQueries();
    },
  });
  return (
    <SettingsGroup title="Datenbank verbinden">
      <div className="grid gap-3 p-4">
        <p>
          Hier merkt sich Kaleido deine Einstellungen. Gib die Zugangsdaten deiner PostgreSQL-Datenbank
          ein.
        </p>
        <form
          className="grid gap-3"
          onChange={() => mark(false)}
          onSubmit={(event) => {
            event.preventDefault();
            action.mutate({ form: event.currentTarget, save: checked });
          }}
        >
          {(
            [
              ["host", "Server", ""],
              ["port", "Port", "5432"],
              ["database", "Datenbank", "kaleido"],
              ["user", "Benutzername", "kaleido"],
              ["password", "Passwort", ""],
            ] as const
          ).map(([field, label, initial]) => (
            <SettingsRow key={field} label={label}>
              <Input
                name={field}
                type={field === "password" ? "password" : field === "port" ? "number" : "text"}
                aria-label={label}
                required
                defaultValue={initial}
              />
            </SettingsRow>
          ))}
          <label>
            <input name="tls" type="checkbox" defaultChecked /> Verbindung verschlüsseln
          </label>
          {action.isError && (
            <Alert tone="warning">Keine Verbindung. Prüfe Server, Passwort und Verschlüsselung.</Alert>
          )}
          {checked && <p>Verbindung erfolgreich. Du kannst jetzt speichern.</p>}
          <div>
            <Button type="submit" loading={action.isPending}>
              {checked ? "Speichern und starten" : "Verbindung testen"}
            </Button>
          </div>
        </form>
      </div>
    </SettingsGroup>
  );
}
