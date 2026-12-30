// Read-only copy of Prisma’s colour definitions and token generation.
/**
 * Own colour worlds (#346). A person picks eight colours for light and for dark;
 * every other token follows from them, so that borders, quiet text and buttons
 * stay readable whatever was picked.
 */
export const SHADES = [
  "background",
  "surface",
  "text",
  "accent",
  "good",
  "warn",
  "bad",
  "primary",
] as const;
export type Shade = (typeof SHADES)[number];
export type Shades = Record<Shade, string>;
export type Mode = "light" | "dark";
export interface ColourWorld {
  id: string;
  name: string;
  light: Shades;
  dark: Shades;
}

/** The eight colours of the shipped worlds, as a start for an own one. The same values stand in tokens.css. */
const shadesOf = (...colours: string[]) =>
  Object.fromEntries(SHADES.map((shade, index) => [shade, colours[index]!])) as Shades;
const LIGHT = shadesOf(
  "#f7f9f3",
  "#ffffff",
  "#191a22",
  "#f59e0b",
  "#14b8a6",
  "#925000",
  "#ef4444",
  "#4f46e5",
);
const DARK = shadesOf(
  "#000000",
  "#1a212b",
  "#f2f3f7",
  "#fcd34d",
  "#2dd4bf",
  "#ffcc77",
  "#f87171",
  "#818cf8",
);
export const SHIPPED: Record<"poppy" | "graphit", { light: Shades; dark: Shades }> = {
  poppy: { light: LIGHT, dark: DARK },
  graphit: {
    light: shadesOf(
      "#fcfcfd",
      "#ffffff",
      "#191a22",
      "#465369",
      "#13704f",
      "#925000",
      "#b52c38",
      "#465369",
    ),
    dark: shadesOf(
      "#111419",
      "#1a212b",
      "#f2f3f7",
      "#ced8e7",
      "#5ee1ba",
      "#ffcc77",
      "#ff9eab",
      "#ced8e7",
    ),
  },
};

export const isColour = (value: unknown): value is string =>
  typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value);
const parts = (hex: string) =>
  [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16)) as [number, number, number];
export function mix(from: string, to: string, share: number): string {
  const [a, b] = [parts(from), parts(to)];
  return `#${a
    .map((value, index) =>
      Math.round(value + (b[index]! - value) * share)
        .toString(16)
        .padStart(2, "0"),
    )
    .join("")}`;
}
export function luminance(hex: string): number {
  const [r, g, b] = parts(hex)
    .map((value) => value / 255)
    .map((value) => (value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)) as [
    number,
    number,
    number,
  ];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
export function contrast(a: string, b: string): number {
  const [low, high] = [luminance(a), luminance(b)].sort((p, q) => p - q) as [number, number];
  return (high + 0.05) / (low + 0.05);
}

/** Good to read from here on (WCAG AA). Below the second value text can hardly be made out at all. */
export const READABLE = 4.5;
export const LOST = 3;
const onBoth = (colour: string, shades: Shades) =>
  Math.min(contrast(colour, shades.background), contrast(colour, shades.surface));
const steps = Array.from({ length: 21 }, (_, index) => index / 20);

/** Every token of tokens.css that carries a colour. */
export function tokensOf(shades: Shades, mode: Mode): Record<string, string> {
  const { background, surface, text, accent, good, warn, bad } = shades;
  const primary = shades.primary ?? accent;
  const surfaces = [background, surface, mix(surface, text, 0.06)];
  const ink = (colour: string) =>
    steps
      .map((share) => mix(colour, text, share))
      .find((candidate) =>
        surfaces.every(
          (base) =>
            contrast(candidate, base) >= READABLE &&
            contrast(candidate, mix(base, colour, 0.12)) >= READABLE,
        ),
      ) ?? text;
  const quiet =
    [...steps]
      .reverse()
      .map((share) => mix(text, surface, share * 0.32))
      .find((colour) => onBoth(colour, shades) >= READABLE) ?? text;
  const strong =
    steps
      .map((share) => mix(surface, text, share))
      .find((colour) => contrast(colour, surface) >= LOST) ?? text;
  const onAccent = contrast("#ffffff", accent) >= contrast("#000000", accent) ? "#ffffff" : "#000000";
  const hover = mix(accent, text, 0.15);
  return {
    background,
    sunken: background,
    side: shades === LIGHT || shades === DARK ? background : mix(background, text, 0.035),
    foreground: text,
    surface,
    popover: surface,
    raised: mix(surface, text, 0.06),
    bar: mix(surface, text, 0.18),
    "muted-foreground": quiet,
    faint: quiet,
    border: mix(surface, text, 0.14),
    "border-strong": strong,
    primary,
    accent,
    button: accent,
    "accent-text": ink(accent),
    "primary-text": ink(primary),
    "success-text": ink(good),
    "error-text": ink(bad),
    "warning-text": ink(warn),
    "primary-strong": contrast(onAccent, hover) >= READABLE ? hover : accent,
    "primary-foreground": onAccent,
    "primary-soft": mix(surface, accent, 0.12),
    success: good,
    warning: warn,
    error: bad,
    info: primary,
    ring: accent,
    "shadow-popover": [
      `0 12px 40px -8px rgb(0 0 0 / ${mode === "dark" ? 0.65 : 0.25}),`,
      "0 0 0 1px",
      mix(surface, text, 0.14),
    ].join(" "),
  };
}
export function parseWorld(value: unknown): ColourWorld | null {
  const world = value as Partial<ColourWorld> | null;
  const whole = (shades: unknown) =>
    SHADES.every(
      (shade) =>
        (shade === "primary" && (shades as Partial<Shades>)?.primary === undefined) ||
        isColour((shades as Partial<Shades> | undefined)?.[shade]),
    );
  return world &&
    typeof world.id === "string" &&
    typeof world.name === "string" &&
    whole(world.light) &&
    whole(world.dark)
    ? (world as ColourWorld)
    : null;
}
