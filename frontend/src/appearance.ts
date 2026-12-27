// The one stored look of Prisma and Kaleido (#38). Both are served from the same
// Home Assistant origin, so they share the browser's storage and these two keys.
import { useSyncExternalStore } from "react";
import { parseWorld, tokensOf, type ColourWorld } from "./colours";

export const APPEARANCE_KEY = "prisma.appearance.v1";
/** Prisma's copy of the chosen own colour world. Kaleido only reads it. */
export const WORLD_KEY = "prisma.colours.v1";
const PREVIOUS_KEY = "kaleido.appearance.v1";

export const modes = ["system", "light", "dark"] as const;
export type Mode = (typeof modes)[number];
export type Look = { palette: string; mode: Mode; calm?: boolean };
const DEFAULT: Look = { palette: "poppy", mode: "system" };
const known = (value: unknown): value is string =>
  typeof value === "string" && /^(poppy|graphit|own:[A-Za-z0-9][A-Za-z0-9_-]{0,63})$/.test(value);

export function parseLook(raw: string | null): Look {
  try {
    const value = JSON.parse(raw ?? "null") as Partial<Look> | null;
    return {
      palette: known(value?.palette) ? value.palette : DEFAULT.palette,
      mode: modes.includes(value?.mode as Mode) ? (value?.mode as Mode) : DEFAULT.mode,
      ...(value?.calm === true && { calm: true }),
    };
  } catch {
    return DEFAULT;
  }
}

type State = Look & { resolved: "light" | "dark"; world: ColourWorld | null; temporary: boolean };
const media = () => window.matchMedia("(prefers-color-scheme: dark)");
const listeners = new Set<() => void>();
let look: Look = DEFAULT;
let world: ColourWorld | null = null;
let temporary = false;
let state: State = { ...DEFAULT, resolved: "light", world: null, temporary: false };
const written: string[] = [];

function load() {
  try {
    look = parseLook(localStorage.getItem(APPEARANCE_KEY));
  } catch {
    temporary = true;
  }
  try {
    world = parseWorld(JSON.parse(localStorage.getItem(WORLD_KEY) ?? "null"));
  } catch {
    world = null;
  }
}

/** The former Kaleido choice is taken over once, unless Prisma already holds one. */
function adoptPrevious() {
  try {
    const previous = localStorage.getItem(PREVIOUS_KEY);
    if (previous === null) return;
    if (localStorage.getItem(APPEARANCE_KEY) === null) {
      let old: { mode?: unknown; template?: unknown } | null = null;
      try {
        old = JSON.parse(previous);
      } catch {
        /* An unreadable old choice leaves the default. */
      }
      const palette = old?.template === "graphite" ? "graphit" : "poppy";
      const adopted = parseLook(JSON.stringify({ mode: old?.mode, palette }));
      localStorage.setItem(APPEARANCE_KEY, JSON.stringify(adopted));
    }
    localStorage.removeItem(PREVIOUS_KEY);
  } catch {
    /* A blocked store keeps the default. */
  }
}

function apply() {
  const resolved = look.mode === "system" ? (media().matches ? "dark" : "light") : look.mode;
  const own = look.palette.startsWith("own:") ? look.palette.slice(4) : null;
  const chosen = own && world?.id === own ? world : null;
  const root = document.documentElement;
  for (const name of written.splice(0)) root.style.removeProperty(name);
  root.dataset.palette = own ? "poppy" : look.palette;
  root.dataset.mode = resolved;
  if (chosen)
    for (const [name, value] of Object.entries(tokensOf(chosen[resolved], resolved))) {
      root.style.setProperty(`--${name}`, value);
      written.push(`--${name}`);
    }
  if (look.calm) root.dataset.motion = "reduced";
  else delete root.dataset.motion;
  state = { ...look, resolved, world: chosen, temporary };
  for (const listener of listeners) listener();
}

export function setLook(next: Partial<Look>) {
  look = { ...look, ...next };
  try {
    localStorage.setItem(APPEARANCE_KEY, JSON.stringify(look));
    temporary = false;
  } catch {
    temporary = true;
  }
  apply();
}

function stored(event: StorageEvent) {
  if (event.key !== null && event.key !== APPEARANCE_KEY && event.key !== WORLD_KEY) return;
  load();
  apply();
}

/** Called once before the first render so the page never flashes the wrong mode. */
export function initAppearance() {
  adoptPrevious();
  load();
  apply();
  window.addEventListener("storage", stored);
  // The frame with Prisma writes in its own window, so the event reaches this one.
  media().addEventListener("change", apply);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export const useLook = () => useSyncExternalStore(subscribe, () => state);
