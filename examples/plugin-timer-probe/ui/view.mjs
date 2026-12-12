import { createElement as h } from "react";
import { SettingsGroup, SettingsRow, StatusBadge } from "@kaleido/design-system";

const labels = {
  setup: "Einrichtung",
  active: "Aktiv",
  paused: "Pausiert",
  faulted: "Gestört",
};

export default function TimerProbe({ pluginId, configuration, state }) {
  const tone = state === "faulted" ? "error" : state === "active" ? "success" : "neutral";
  return h(
    SettingsGroup,
    {
      title: "Zeitprüfung",
      description: "Das Testmodul misst die Dauer eines Signals. Es steuert keine Geräte.",
    },
    h(SettingsRow, { label: "Modul", description: pluginId },
      h(StatusBadge, { tone }, labels[state] ?? "Unbekannt")),
    h(SettingsRow, { label: "Wartezeit", description: "Der Startzeitpunkt bleibt bei einem Neustart erhalten." },
      `${configuration.delay_seconds ?? 5} s`),
  );
}
