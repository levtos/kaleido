import { useState } from "react";
import { Settings } from "lucide-react";
import {
  Alert,
  Badge,
  Button,
  Checkbox,
  ColorPalette,
  ColorPicker,
  Combobox,
  ConfirmDialog,
  Dialog,
  DropdownMenu,
  EmptyState,
  ErrorState,
  IconButton,
  Input,
  Loading,
  PageHeader,
  Progress,
  RadioButton,
  RadioGroup,
  Select,
  Separator,
  SettingsGroup,
  SettingsRow,
  Slider,
  StatusBadge,
  Switch,
  Table,
  Tabs,
  Textarea,
  Tooltip,
  useToast,
} from "@kaleido/design-system";

export default function Reference() {
  const toast = useToast();
  const notify = () => toast.add({ title: "Auswahl gespeichert" });
  const [color, setColor] = useState(
    getComputedStyle(document.documentElement).getPropertyValue("--primary").trim(),
  );
  return (
    <>
      <PageHeader
        title="UI Kit"
        description="Interne Entwicklungsreferenz · Änderungen bleiben auf dieser Seite."
      />
      <SettingsGroup title="Bedienzustände">
        <SettingsRow label="Schaltflächen">
          <Button onClick={notify}>Normal</Button>
          <Button data-preview="hover">Hover</Button>
          <Button data-preview="focus">Fokus</Button>
          <Button data-preview="active">Aktiv</Button>
          <Button disabled>Deaktiviert</Button>
          <Button loading>Laden</Button>
          <Tooltip label="Einstellungen">
            <IconButton label="Einstellungen">
              <Settings />
            </IconButton>
          </Tooltip>
        </SettingsRow>
        <SettingsRow label="Auswahl">
          <Switch aria-label="Schalter" defaultChecked />
          <Switch aria-label="Gesperrt" disabled />
          <Checkbox aria-label="Mehrfachauswahl" defaultChecked />
          <RadioGroup aria-label="Einzelauswahl" defaultValue="a" className="flex gap-6">
            <RadioButton value="a" aria-label="Erste" />
            <RadioButton value="b" aria-label="Zweite" />
          </RadioGroup>
          <Slider label="Wert" defaultValue={60} />
        </SettingsRow>
        <SettingsRow label="Eingaben">
          <Input aria-label="Name" placeholder="Name" />
          <Textarea aria-label="Notiz" placeholder="Notiz" />
          <Select aria-label="Intervall">
            <option>Täglich</option>
            <option>Wöchentlich</option>
          </Select>
          <Combobox label="Suchen" items={["Morgen", "Mittag", "Abend"]} />
        </SettingsRow>
        <SettingsRow label="Farben">
          <ColorPicker label="Farbe" value={color} onChange={setColor} />
          <ColorPalette
            label="Farbe"
            colors={["primary", "secondary", "accent"].map((key) =>
              getComputedStyle(document.documentElement).getPropertyValue(`--${key}`).trim(),
            )}
            value={color}
            onChange={setColor}
          />
        </SettingsRow>
        <SettingsRow label="Menüs und Dialoge">
          <DropdownMenu
            trigger={<Button variant="outline">Menü</Button>}
            items={[{ label: "Speichern", onClick: notify }]}
          />
          <Dialog
            trigger={<Button variant="outline">Dialog</Button>}
            title="Details"
            description="Dialog mit Fokusführung"
          >
            <Separator />
          </Dialog>
          <ConfirmDialog
            trigger={<Button variant="outline">Bestätigung</Button>}
            title="Auswahl speichern?"
            description="Diese Aktion ist lokal."
            confirm="Speichern"
            onConfirm={notify}
          />
          <Button variant="ghost" onClick={notify}>
            Toast
          </Button>
        </SettingsRow>
      </SettingsGroup>
      <SettingsGroup title="Rückmeldungen">
        <SettingsRow label="Status">
          <Badge>Neutral</Badge>
          <StatusBadge tone="success">Erfolg</StatusBadge>
          <StatusBadge tone="warning">Warnung</StatusBadge>
          <StatusBadge tone="error">Fehler</StatusBadge>
          <StatusBadge tone="info">Information</StatusBadge>
        </SettingsRow>
        <SettingsRow label="Fortschritt">
          <Progress label="Fortschritt" value={65} max={100} />
        </SettingsRow>
        <Table aria-label="Beispieltabelle">
          <thead>
            <tr>
              <th>Komponente</th>
              <th>Zustand</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Schalter</td>
              <td>Aktiv</td>
            </tr>
          </tbody>
        </Table>
      </SettingsGroup>
      <Tabs
        label="Zustände"
        items={[
          { label: "Laden", value: "busy", content: <Loading /> },
          { label: "Leer", value: "empty", content: <EmptyState title="Keine Daten" /> },
          { label: "Fehler", value: "error", content: <ErrorState /> },
          {
            label: "Warnung",
            value: "warning",
            content: <Alert tone="warning">Verbindung unterbrochen</Alert>,
          },
          { label: "Deaktiviert", value: "disabled", disabled: true, content: null },
        ]}
      />
    </>
  );
}
