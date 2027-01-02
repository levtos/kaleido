import { PageHeader, SettingsGroup, SettingsRow } from "@kaleido/design-system";
import { Control, useData, type Status } from "./api";

export function AssistantAccess() {
  const status = useData<Status>("status");
  return (
    <>
      <PageHeader title="KI-Zugang" />
      <SettingsGroup title="Erlaubnis">
        <SettingsRow
          label="KI darf auf meinen Auftrag handeln"
          description="Wenn du ausdrücklich darum bittest, darf deine KI über MCP unterstützte Lampen schalten, Übersichten bearbeiten und Moduleinstellungen ändern. Wer den MCP-Schlüssel besitzt, kann bei eingeschalteter Erlaubnis solche Aufträge übermitteln."
        >
          <Control
            path="mcp-actions"
            enabled={status.data?.mcp_actions === true}
            disabled={!status.data?.database || status.isError || status.isPaused}
            label="KI darf auf meinen Auftrag handeln"
          />
        </SettingsRow>
      </SettingsGroup>
    </>
  );
}
