import {
  Alert,
  Mantine,
  PageHeader,
  RadioButton,
  RadioGroup,
  SettingsGroup,
  SettingsRow,
} from "@kaleido/design-system";
import { Monitor, Moon, Sun } from "lucide-react";
import { modes, setLook, useLook, type Mode } from "./appearance";

const modeViews = {
  system: { label: "System", icon: Monitor },
  light: { label: "Hell", icon: Sun },
  dark: { label: "Dunkel", icon: Moon },
};
const palettes = { poppy: "Poppy One", graphit: "Graphit" };

export function ModeMenu() {
  const { mode } = useLook();
  const Current = modeViews[mode].icon;
  return (
    <Mantine.Menu position="bottom-end">
      <Mantine.Menu.Target>
        <Mantine.ActionIcon variant="default" size={44} aria-label="Farbmodus wählen">
          <Current />
        </Mantine.ActionIcon>
      </Mantine.Menu.Target>
      <Mantine.Menu.Dropdown>
        {modes.map((key) => {
          const { icon: Icon, label } = modeViews[key];
          return (
            <Mantine.Menu.Item key={key} leftSection={<Icon />} onClick={() => setLook({ mode: key })}>
              {label}
            </Mantine.Menu.Item>
          );
        })}
      </Mantine.Menu.Dropdown>
    </Mantine.Menu>
  );
}

export function Appearance() {
  const { mode, palette, calm, resolved, world, temporary } = useLook();
  return (
    <>
      <PageHeader
        title="Erscheinungsbild"
        description={
          temporary
            ? "Änderungen gelten für diese Sitzung."
            : "Gilt sofort in Kaleido und Prisma, gespeichert in diesem Browser."
        }
      />
      {temporary && <Alert tone="warning">Der Browser lässt keine dauerhafte Speicherung zu.</Alert>}
      <SettingsGroup title="Darstellung">
        <SettingsRow label="Farbmodus" description={`Aktuell ${modeViews[resolved].label}`}>
          <RadioGroup
            className="mode-options"
            aria-label="Farbmodus"
            value={mode}
            onValueChange={(value) => setLook({ mode: value as Mode })}
          >
            {modes.map((key) => {
              const { icon: Icon, label } = modeViews[key];
              return (
                <label key={key} htmlFor={`mode-${key}`}>
                  <RadioButton id={`mode-${key}`} value={key} />
                  <Icon />
                  {label}
                </label>
              );
            })}
          </RadioGroup>
        </SettingsRow>
        <SettingsRow
          label="Farben"
          description={
            palette.startsWith("own:")
              ? `Eigene Farbwelt${world ? ` „${world.name}“` : ""}. Du änderst sie in Prisma unter Aussehen.`
              : "Eigene Farbwelten legst du in Prisma unter Aussehen an."
          }
        >
          <RadioGroup
            className="mode-options"
            aria-label="Farben"
            value={palette}
            onValueChange={(value) => setLook({ palette: value as string })}
          >
            {Object.entries(palettes).map(([key, label]) => (
              <label key={key} htmlFor={`palette-${key}`}>
                <RadioButton id={`palette-${key}`} value={key} />
                {label}
              </label>
            ))}
          </RadioGroup>
        </SettingsRow>
        <SettingsRow label="Weniger Bewegung">
          <Mantine.Switch
            aria-label="Weniger Bewegung"
            checked={calm === true}
            onChange={(event) => setLook({ calm: event.currentTarget.checked })}
          />
        </SettingsRow>
      </SettingsGroup>
    </>
  );
}
