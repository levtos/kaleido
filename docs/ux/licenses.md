# Quellen und Lizenzen der Kaleido-UX

Die [Lizenztexte und Copyright-Hinweise](../../frontend/public/assets/third-party-notices.txt) werden als lokale Datei `assets/third-party-notices.txt` mit dem Frontend ausgeliefert. Die genauen npm-Versionen sind in [package-lock.json](../../frontend/package-lock.json) festgeschrieben.

## Selektive Übernahmen

- [Chronicle von ShadcnStore](https://shadcnstore.com/templates/dashboards/chronicle), MIT, Copyright 2025–2026 ShadcnStore. Die [Vite-Fassung des BaseLayout](https://github.com/shadcnstore/shadcn-dashboard-landing-template/blob/f12bbecb7e9f9df77c49e4d27b02433f110de0e8/vite-version/src/components/layouts/base-layout.tsx) liefert die Aufteilung in Sidebar, Header und freien Inhalt. Die [aktuelle AppSidebar](https://github.com/shadcnstore/shadcn-dashboard-landing-template/blob/89c1565641cf0ee75d3ce57592dc863b7bfb541f/kit/shell/app-sidebar.tsx) liefert die Struktur der Gruppen, den separaten Systembereich und das Schließen nach mobiler Auswahl. Kaleido verwendet Hash-Links und seine API. Chronicle v3 bietet laut [Versionshinweis](https://github.com/shadcnstore/shadcn-dashboard-landing-template/blob/89c1565641cf0ee75d3ce57592dc863b7bfb541f/vite-version/README.md) bisher nur die Next.js-App. Das Repository übernimmt weder deren Framework noch Demo-Seiten oder Daten.
- [shadcn/ui für Base UI](https://ui.shadcn.com/docs/components/base/button), [MIT](https://github.com/shadcn-ui/ui/blob/main/LICENSE.md), Copyright 2023 shadcn. Quelle der portierten Varianten ist [Chronicles Komponentenverzeichnis](https://github.com/shadcnstore/shadcn-dashboard-landing-template/tree/89c1565641cf0ee75d3ce57592dc863b7bfb541f/components/ui). In [controls.tsx](../../packages/design-system/controls.tsx) sind Button, Switch mit Thumb, Input und Separator angepasst. Die Komponenten nutzen die Base-UI-Primitives und das Slot-Muster. Varianten und Dimensionen sind über semantisches CSS definiert. shadcn/ui wird als Quellcode gepflegt.
- [Poppy One auf TweakCN](https://tweakcn.com/themes/cmlmbzwyz000004l72j9s6i76) dient als Farbreferenz. Verwendet werden sechs numerische Farbwerte aus dem Registry-Export. Typografie, weitere Tokens und Anpassungen beschreibt die [UX-Referenz](README.md). Es wurden keine fremden Schriften, Bilder oder Theme-Editor-Quellen eingebunden.

## Pakete

| Paket | Zweck | Lizenz |
| --- | --- | --- |
| React, React DOM, TanStack React Query | Rendering, Serverzustand, Mutationen | MIT |
| [Base UI](https://base-ui.com/) | Fokusführung, Tastatur, Form- und Overlay-Verhalten | MIT |
| [Tailwind CSS](https://tailwindcss.com/) und Vite-Plugin | lokale Utilities und Build | MIT |
| [Lucide React](https://lucide.dev/guide/react) | Icons | ISC, für abgeleitete Feather-Icons zusätzlich MIT |
| Vite und React-Plugin | Entwicklung und statischer Build | MIT |
| TypeScript und Typdefinitionen | Typprüfung | Apache-2.0 bzw. MIT für die Typdefinitionen |
| Biome | Lint, Formatierung | MIT oder Apache-2.0 |
| Playwright Test | Chromium-Tests und Screenshots | Apache-2.0 |
| @axe-core/playwright und axe-core | automatisierte Barrierefreiheitsprüfung | MPL-2.0 |

Es gibt keine Laufzeitabfrage der genannten Websites, keine externen Schriftdateien und keine kostenpflichtigen Komponenten. Bei Aktualisierungen die Lizenztexte der ausgelieferten Pakete und die Quellverweise gemeinsam prüfen.
