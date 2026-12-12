import {
  Alert,
  Button,
  ColorPalette,
  ColorPicker,
  ConfirmDialog,
  isHex,
  PageHeader,
  RadioButton,
  RadioGroup,
  SettingsGroup,
  SettingsRow,
  useToast,
} from "@kaleido/design-system";
import { Monitor, Moon, RotateCcw, Sun } from "lucide-react";
import { useLayoutEffect, useState, useSyncExternalStore } from "react";

export const modes = {
  system: { label: "System", icon: Monitor },
  light: { label: "Hell", icon: Sun },
  dark: { label: "Dunkel", icon: Moon },
};
const fields = { primary: "Primärfarbe", secondary: "Sekundärfarbe", accent: "Akzentfarbe" };
const keys = Object.keys(fields) as (keyof typeof fields)[];
type Colors = Record<keyof typeof fields, string>;
type Mode = keyof typeof modes;
const templates = {
  poppy: {
    name: "Poppy One",
    light: { primary: "#4f46e5", secondary: "#14b8a6", accent: "#f59e0b" },
    dark: { primary: "#818cf8", secondary: "#2dd4bf", accent: "#fcd34d" },
  },
  graphite: {
    name: "Graphit",
    light: { primary: "#334155", secondary: "#64748b", accent: "#0284c7" },
    dark: { primary: "#cbd5e1", secondary: "#94a3b8", accent: "#7dd3fc" },
  },
};
type Preferences = {
  mode: Mode;
  template: keyof typeof templates;
  light: Partial<Colors>;
  dark: Partial<Colors>;
};
const defaults: Preferences = { mode: "system", template: "poppy", light: {}, dark: {} };
const storageKey = "kaleido.appearance.v1";
const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
function subscribe(callback: () => void) {
  systemDark.addEventListener("change", callback);
  return () => systemDark.removeEventListener("change", callback);
}
function restore(): Preferences {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) ?? "null");
    if (
      !saved ||
      typeof saved.mode !== "string" ||
      !Object.hasOwn(modes, saved.mode) ||
      typeof saved.template !== "string" ||
      !Object.hasOwn(templates, saved.template)
    )
      return defaults;
    const valid = (colors: Partial<Colors>) =>
      Object.fromEntries(keys.filter((k) => isHex(colors?.[k])).map((k) => [k, colors[k]]));
    return {
      mode: saved.mode,
      template: saved.template,
      light: valid(saved.light),
      dark: valid(saved.dark),
    };
  } catch {
    return defaults;
  }
}

// WCAG relative luminance chooses contrasting text even for a custom primary.
function luminance(hex: string) {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const v = Number.parseInt(hex.slice(i, i + 2), 16) / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
export function useTheme() {
  const [prefs, setPrefs] = useState(restore);
  const [temporary, setTemporary] = useState(false);
  const dark = useSyncExternalStore(subscribe, () => systemDark.matches);
  const mode = prefs.mode === "system" ? (dark ? "dark" : "light") : prefs.mode;
  const colors = { ...templates[prefs.template][mode], ...prefs[mode] };
  useLayoutEffect(() => {
    const root = document.documentElement;
    root.dataset.mode = mode;
    const current = { ...templates[prefs.template][mode], ...prefs[mode] };
    for (const key of keys) root.style.setProperty(`--${key}`, current[key]);
    const lightness = luminance(current.primary);
    root.style.setProperty("--primary-foreground", lightness > 0.179 ? "#000000" : "#ffffff");
    // Preserve visible navigation marks even for white-on-light or black-on-dark overrides.
    const lowContrast = mode === "dark" ? lightness < 0.18 : lightness > 0.27;
    root.style.setProperty("--indicator", lowContrast ? "var(--ring)" : current.primary);
    try {
      localStorage.setItem(storageKey, JSON.stringify(prefs));
      setTemporary(false);
    } catch {
      setTemporary(true);
    }
  }, [mode, prefs]);
  function setMode(value: Mode) {
    setPrefs((prev) => ({ ...prev, mode: value }));
  }
  function customize(key: keyof Colors, value?: string) {
    setPrefs((prev) => {
      const overrides = { ...prev[mode] };
      if (value) overrides[key] = value;
      else delete overrides[key];
      return { ...prev, [mode]: overrides };
    });
  }
  return { prefs, colors, mode, temporary, setMode, customize, setPrefs };
}
export type Theme = ReturnType<typeof useTheme>;

export function Appearance({ theme }: { theme: Theme }) {
  const { prefs, colors, mode, setMode, customize, setPrefs, temporary } = theme;
  const toast = useToast();
  return (
    <>
      <PageHeader
        title="Erscheinungsbild"
        description={
          temporary
            ? "Änderungen gelten für diese Sitzung."
            : "Änderungen werden sofort in diesem Browser gespeichert."
        }
      />
      {temporary && <Alert tone="warning">Der Browser lässt keine dauerhafte Speicherung zu.</Alert>}
      <SettingsGroup title="Darstellung">
        <SettingsRow label="Farbmodus" description={`Aktuell ${modes[mode].label}`}>
          <RadioGroup
            className="mode-options"
            aria-label="Farbmodus"
            value={prefs.mode}
            onValueChange={(value) => setMode(value as Mode)}
          >
            {Object.entries(modes).map(([key, { icon: Icon, label }]) => (
              <label key={key} htmlFor={`mode-${key}`}>
                <RadioButton id={`mode-${key}`} value={key} />
                <Icon />
                {label}
              </label>
            ))}
          </RadioGroup>
        </SettingsRow>
        <SettingsRow
          label="Vorlage"
          description="Ein Wechsel ersetzt die Farbanpassungen in beiden Modi."
        >
          <RadioGroup
            className="mode-options"
            aria-label="Vorlage"
            value={prefs.template}
            onValueChange={(value) =>
              setPrefs({ ...defaults, mode: prefs.mode, template: value as Preferences["template"] })
            }
          >
            {Object.entries(templates).map(([key, item]) => (
              <label key={key} htmlFor={`template-${key}`}>
                <RadioButton id={`template-${key}`} value={key} />
                {item.name}
                <span className="flex gap-1">
                  {keys.map((field) => (
                    <i key={field} style={{ background: item[mode][field] }} />
                  ))}
                </span>
              </label>
            ))}
          </RadioGroup>
        </SettingsRow>
      </SettingsGroup>
      <SettingsGroup
        title={`Farben · ${modes[mode].label}`}
        description="Helle und dunkle Farben lassen sich getrennt anpassen."
      >
        {keys.map((key) => (
          <SettingsRow key={key} label={fields[key]}>
            <ColorPalette
              label={fields[key]}
              colors={Object.values(templates).flatMap((t) => Object.values(t[mode]))}
              value={colors[key]}
              onChange={(v) => customize(key, v)}
            />
            <ColorPicker
              key={prefs.template + mode}
              label={fields[key]}
              value={colors[key]}
              onChange={(v) => customize(key, v)}
              onReset={() => customize(key)}
            />
          </SettingsRow>
        ))}
      </SettingsGroup>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <span className="kd-muted">Signal- und Gerätefarben bleiben unverändert.</span>
        <ConfirmDialog
          title="Theme zurücksetzen?"
          description="Beide Farbmodi werden auf Poppy One zurückgesetzt. Der Farbmodus folgt wieder dem System."
          trigger={
            <Button variant="outline">
              <RotateCcw />
              Theme zurücksetzen
            </Button>
          }
          confirm="Zurücksetzen"
          onConfirm={() => {
            setPrefs(defaults);
            toast.add({ title: "Theme zurückgesetzt" });
          }}
        />
      </div>
    </>
  );
}
