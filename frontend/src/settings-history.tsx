import { Mantine } from "@kaleido/design-system";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { pluginName, request } from "./api";

type History = { revision: number; revisions: number[] };

export function SettingsHistory({ plugin }: { plugin: string }) {
  const endpoint = `plugins/${encodeURIComponent(plugin)}/settings`;
  const cache = useQueryClient();
  const history = useQuery({
    queryKey: [endpoint, "history"],
    queryFn: () => request<History>(`${endpoint}/history`),
    retry: false,
  });
  const [selected, setSelected] = useState<number>();
  const [expected, setExpected] = useState(0);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function restore() {
    if (selected === undefined || busy) return;
    setBusy(true);
    try {
      const response = await fetch(new URL(`api/v1/${endpoint}/restore`, document.baseURI), {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Kaleido-Request": "1" },
        body: JSON.stringify({ revision: expected, restore_revision: selected }),
      });
      if (response.status === 409) {
        await history.refetch();
        setMessage("Die Einstellungen wurden geändert. Wähle den gewünschten Stand erneut.");
      } else if (response.ok) {
        await Promise.all([
          history.refetch(),
          cache.invalidateQueries({ queryKey: ["settings", plugin] }),
        ]);
        setSelected(undefined);
        setMessage("Einstellungen wiederhergestellt.");
      } else {
        setMessage("Dieser Stand ließ sich nicht wiederherstellen.");
      }
    } catch {
      setMessage("Der Ausgang ist unklar. Prüfe zuerst den aktuellen Stand.");
      await history.refetch();
    } finally {
      setBusy(false);
      setConfirming(false);
    }
  }

  return (
    <Mantine.Stack>
      <Mantine.Title order={1}>Einstellungsverlauf · {pluginName(plugin)}</Mantine.Title>
      {message && <Mantine.Text role="status">{message}</Mantine.Text>}
      {history.isPending && (
        <Mantine.Text role="status">Die früheren Stände werden geladen.</Mantine.Text>
      )}
      {history.isError && (
        <Mantine.Text role="status">Der Einstellungsverlauf ist gerade nicht erreichbar.</Mantine.Text>
      )}
      {history.data?.revisions.length === 0 && (
        <Mantine.Text>Noch keine frühere Einstellung vorhanden.</Mantine.Text>
      )}
      {history.data && history.data.revisions.length > 0 && (
        <Mantine.Paper withBorder p="md">
          <Mantine.Group align="end">
            <Mantine.NativeSelect
              label="Früherer Stand"
              value={selected === undefined ? "" : String(selected)}
              onChange={(event) => {
                const next = event.currentTarget.value;
                setSelected(next === "" ? undefined : Number(next));
              }}
              data={[
                { label: "Stand auswählen", value: "" },
                ...history.data.revisions.map((id) => ({ label: `Stand ${id}`, value: String(id) })),
              ]}
            />
            <Mantine.Button
              disabled={selected === undefined}
              onClick={() => {
                setExpected(history.data?.revision ?? 0);
                setConfirming(true);
              }}
            >
              Wiederherstellen
            </Mantine.Button>
          </Mantine.Group>
        </Mantine.Paper>
      )}
      <Mantine.Modal
        title="Einstellungen wiederherstellen"
        opened={confirming}
        onClose={() => !busy && setConfirming(false)}
      >
        <Mantine.Stack>
          <Mantine.Text>
            Stand {selected} ersetzt die aktuellen Einstellungen von {pluginName(plugin)}.
          </Mantine.Text>
          <Mantine.Button loading={busy} onClick={() => void restore()}>
            Diesen Stand übernehmen
          </Mantine.Button>
        </Mantine.Stack>
      </Mantine.Modal>
    </Mantine.Stack>
  );
}
