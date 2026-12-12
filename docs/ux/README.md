# Kaleido UX und UI Kit

[UX-01](https://github.com/Levtos/kaleido/issues/8) setzt die Umbrella-UX aus [ADR 0003](https://github.com/Levtos/control/blob/main/docs/adr/0003-kaleido-app.md) und [Lastenheft §4.8](../lastenheft.md) im vorhandenen Ingress-Frontend um. [ADR 0001](https://github.com/Levtos/control/blob/main/docs/adr/0001-ux-frontend-standard.md) und [control#17](https://github.com/Levtos/control/issues/17) liefern die Regeln für gemeinsame Komponenten, Zustände, Tastatur, Datensparsamkeit und Kontrast. Die konkrete visuelle Richtung dieses Auftrags gilt für Kaleido. Der Testbetrieb von E0 bleibt bestehen.

## Visuelle Referenz

Die Aufnahmen zeigen das gebaute Frontend in Chromium mit synthetischen API-Antworten. Die Version, die Verbindungsmeldungen und das Testplugin im Bild sind Testdaten. Der Build enthält diese Daten nicht.

| Ansicht | Hell | Dunkel |
| --- | --- | --- |
| Status | [Vollbild](status-light.png) | [Vollbild](status-dark.png) |
| Erscheinungsbild | [Vollbild](appearance-light.png) | [Vollbild](appearance-dark.png) |

![Systemstatus im dunklen Modus](status-dark.png)

![Erscheinungsbild im hellen Modus](appearance-light.png)

[Mobile Ansicht bei 360 CSS-Pixeln](mobile.png)

Die Informationsdichte orientiert sich an Linear, die Aufteilung an Chronicle. Eine ruhige Fläche, klare Schriftgrößen und feine Linien gruppieren zusammengehörige Einstellungen. Glas bleibt auf die Navigation beschränkt. Pro Seite gibt es eine Hauptüberschrift. Aktionen stehen bei ihrem Gegenstand. Status kombiniert ein Symbol mit einem Wort. Lucide-Icons bleiben einfarbig. Animationen beschränken sich auf Ladefeedback und respektieren die Bewegungseinstellung des Browsers.

## Aufbau und Navigation

- [Einstieg](../../frontend/src/main.tsx) lädt TanStack Query, den Toast-Provider und die gemeinsamen Styles einmal. React 19, TypeScript, Vite 8 und Tailwind 4 erzeugen ein statisches Bundle. Alle Schriften kommen vom System.
- [AppShell](../../frontend/src/shell.tsx) erhält Module, Reiter und Inhalt getrennt. Die Liste links stammt aus `GET api/v1/plugins`. Der Service liefert aktuell IDs, Version, Status, Störungen und Ressourcen. Deshalb nutzt jeder registrierte Eintrag ein gemeinsames Paket-Icon und öffnet über `#module/<kodierte ID>` seine vorhandene Verwaltung. Auch ein pausiertes Plugin bleibt erreichbar. Es gibt keine fest eingetragenen Fachmodule.
- Die Modulliste scrollt eigenständig. Kaleido steht im Systembereich unter der Trennlinie. Die Icon-Leiste zeigt Namen bei Fokus und Hover. Unter 901 px übernimmt ein per Tastatur bedienbarer Dialog die Modulwahl. Die Reiter sind echte Hash-Links mit `aria-current` und auf schmalen Flächen horizontal scrollbar.
- [Systemseiten](../../frontend/src/pages.tsx) verwenden weiterhin `#status`, `#plugins`, `#authority` und `#journal`. [Erscheinungsbild](../../frontend/src/theme.tsx) nutzt `#appearance`. Unbekannte Ziele fallen auf Status zurück. Das Journal zeigt 50 Datensätze je Seite, Zeit in Europe/Berlin und aufklappbare Originaldaten. Die Bestands-API kennt den Cursor `before` sowie den Rücksprung zum neuesten Stand. Sie hat keinen Datums- oder Pluginfilter.
- [API und Befehle](../../frontend/src/api.tsx) behalten `document.baseURI`, die dreisekündige Aktualisierung und die beiden PUT-Pfade bei. Der Host setzt für einen gültigen Ingress-Pfad das Basis-Element. Vite baut mit `base: "./"`. Keine absoluten Asset-URLs, fremden Hosts oder Zugangsdaten einführen.
- Der Server entscheidet über Aktivierung, Senden und Hoheit. Schalter zeigen die bestätigte Antwort nach der Aktualisierung. Bei fehlender Datenbank bleibt die Sendefreigabe gesperrt. Konflikte zeigen einen Hinweis. Veraltete Ergebnisse werden markiert, bei fehlgeschlagener Abfrage bleiben die betroffenen Schalter gesperrt. Die Hoheitsliste ist lesend. Bei einem Fehler keine erfolgreiche Aktion oder leere Freigabe erfinden.

## Tokens und persönliche Darstellung

[Gemeinsames CSS](../../packages/design-system/style.css) enthält die semantischen Werte. Die Klasse `.kd-root` sitzt auf dem Dokument des Ingress-Frames. Dadurch erben auch Base-UI-Portale die Farben. Bei einer späteren Shadow-Root-Grenze müssen Styles und Portalziel innerhalb der betreffenden Grenze geprüft werden.

| Bereich | Tokens und Regeln |
| --- | --- |
| Flächen | `--background`, `--foreground`, `--sidebar`, `--surface`, `--popover`, `--muted`, `--muted-foreground` |
| Bedienung | `--primary`, `--primary-foreground`, `--secondary` für Hover-Flächen, `--accent` für Textauswahl, `--indicator` für aktive Markierungen, `--selection`, `--hover` |
| Grenzen und Fokus | `--border`, `--input`, `--ring` |
| Meldungen | `--success`, `--warning`, `--error`, `--info` sowie neutraler Text |
| Form und Schrift | `--radius` 8 px, `--radius-panel` 12 px, `--shadow`, `--shadow-popover`, `--font`, `--mono`, `--text-sm`, `--space` im 4-px-Raster, `--control` mit 44 px auf Touch-Geräten |

Die [von Benni gewählte TweakCN-Vorlage](https://tweakcn.com/themes/cmlmbzwyz000004l72j9s6i76) liefert im [Registry-Export](https://tweakcn.com/r/themes/cmlmbzwyz000004l72j9s6i76) den Namen `poppy-1`. Die drei editierbaren Farben sind aus OKLCH in sRGB-Hex umgerechnet. Die Werte sind lokal hinterlegt.

| Poppy One | Hell | Dunkel |
| --- | --- | --- |
| Primär | `#4f46e5` | `#818cf8` |
| Sekundär | `#14b8a6` | `#2dd4bf` |
| Akzent | `#f59e0b` | `#fcd34d` |

Kaleido verwendet eigene neutrale Hintergründe, feinere Konturen, kleinere Radien, Systemschrift und kontrastreiche Signal- und Fokusfarben. Primärtext auf Farbflächen wechselt anhand der relativen Helligkeit. Bei sehr geringem Kontrast übernimmt die Fokusfarbe die Markierung der aktiven Navigation. Lampen- und andere fachliche Farben sind Daten des jeweiligen Plugins.

Standard ist Poppy One mit Systemmodus. Die zweite Vorlage Graphit ist eine lokale Alternative. Ein Vorlagenwechsel verwirft individuelle Farben beider Modi. Farbwähler, Palette und Eingabe in `#RRGGBB` ändern sofort den sichtbaren Modus. Ungültige Texte werden nicht gespeichert. Der Pfeil setzt eine Farbe zurück. Der bestätigte Gesamtreset stellt Poppy One und Systemmodus wieder her.

Nur Darstellungseinstellungen liegen im lokalen Browserspeicher unter `kaleido.appearance.v1` und `kaleido.compact`. Sie gelten je Browserprofil und Origin, auch bei wechselndem Ingress-Pfad. Mehrere HA-Konten im selben Profil teilen sie. Bei blockiertem Speicher gilt der Zustand bis zum Neuladen. Es gibt keine serverseitige Synchronisierung.

## Gemeinsame Komponenten

[Öffentlicher Einstieg](../../packages/design-system/index.tsx) ist das versionierte, lokale Paket `@kaleido/design-system`. Die Fachoberfläche entscheidet über den Inhalt und kann zum Beispiel eine Liste, eine Zeitachse oder ein mehrspaltiges Formular an die Shell übergeben.

| Datei | Exporte |
| --- | --- |
| [controls](../../packages/design-system/controls.tsx) | Button, IconButton, Switch, Toggle, Checkbox, RadioGroup, RadioButton, Slider, Input, Textarea, Select, Combobox, Tabs, Separator |
| [display](../../packages/design-system/display.tsx) | PageHeader, SectionHeader, SettingsGroup, SettingsRow, Panel, Table, Badge, StatusBadge, Alert, Progress, Loading, EmptyState, ErrorState |
| [overlays](../../packages/design-system/overlays.tsx) | Tooltip, DropdownMenu, Dialog, ConfirmDialog, ToastProvider, useToast |
| [colors](../../packages/design-system/colors.tsx) | ColorPicker, ColorPalette, isHex |

### Beispiel für eine Plugin-Ansicht

Dieses Beispiel zeigt einen Entwurf im Plugin. Den gespeicherten Zustand, die Validierung und die Bedeutung der Einstellung verantwortet das Fachmodul.

```tsx
import { PageHeader, SettingsGroup, SettingsRow, Switch } from "@kaleido/design-system";

export function DisplayOptions({ details, change }: {
  details: boolean;
  change: (next: boolean) => void;
}) {
  return (
    <>
      <PageHeader title="Ansicht" />
      <SettingsGroup title="Liste">
        <SettingsRow label="Details einblenden">
          <Switch aria-label="Details einblenden" checked={details} onCheckedChange={change} />
        </SettingsRow>
      </SettingsGroup>
    </>
  );
}
```

Ein Plugin mit einer Zeitleiste könnte stattdessen `PageHeader`, eine eigene Zeitachse und `EmptyState` verwenden. Die spätere Laufzeit für separate Plugin-Ansichten und deren Versionsprüfung ist im Lastenheft beschrieben und gehört zu E1. Das Beispiel führt keine Registrierung ein.

## Entwicklung und Abnahme

Im Verzeichnis `frontend/` mit Node 24 ausführen.

```sh
npm ci
npx playwright install --only-shell chromium
npm run check
npm run lint
npm run build
npm test
npm run dev -- --host 127.0.0.1
```

Das lokale Datei-Paket wird bei der Installation kopiert. Nach Änderungen in `packages/design-system/` erneut `npm ci` ausführen und Vite neu starten. Tailwind erfasst das Paket über `@source`. Weitere Base-UI-Importe gegebenenfalls in [Vites Vorbündelung](../../frontend/vite.config.ts) ergänzen. Die Entwicklungsseite unter [#ui-kit](http://127.0.0.1:5173/#ui-kit) zeigt die [interaktive Referenz](../../frontend/src/reference.tsx) für Normal-, Hover-, Fokus-, Aktiv-, Deaktiviert-, Lade- und Signalzustände. Der Produktionsbuild enthält die Referenz nicht.

[Playwright](../../frontend/tests/ux.spec.ts) startet Preview und Entwicklungsserver selbst. Die Tests verwenden kontrollierte API-Antworten, prüfen Requests unter verschachteltem Ingress-Pfad, beide PUTs, Fehler, responsives Layout, Bedienung und Persistenz. axe prüft Status und Editor in beiden Modi. Screenshots nach einem Build mit `$env:UX_SCREENSHOTS="1"` und `npm test` in PowerShell neu erzeugen. Das ersetzt keine Live-Abnahme im HA-Frame.

### Für folgende Codex-Aufträge

1. Issue, aktuellen API-Vertrag, Lastenheft, diese Referenz und [Lizenzen](licenses.md) prüfen. Vorhandene Kit-Exporte bevorzugen.
2. Keine zweite Shell, keine Plugin-Grundpalette, keine separaten React-Kopien und keine Zugangsdaten im Browser. Domänenlogik und Gerätefarben bleiben im Plugin. Neue gemeinsame Bedienelemente im Kit ergänzen und in der Entwicklungsreferenz zeigen.
3. Deutsche Du-Form, aussagekräftige Namen, Tastaturfokus, Touch, reduzierte Bewegung, lange IDs, Hell und Dunkel prüfen. Fehlend, leer, blockiert und veraltet getrennt darstellen. Für neue Schreibwege ist ein eigener fachlicher Auftrag erforderlich.
4. UI-Änderungen an der realen Seite prüfen, Tests und betroffene Referenzbilder pflegen. Die CI prüft zusätzlich Backend und Image. Ein PR ist keine Freigabe für echte Steuerung. Ein Rückbau dieses Frontend-Stands erfordert keine Datenbankmigration.
