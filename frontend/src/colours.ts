// Reading Prisma's own colour worlds, taken from Prisma 2.0 (lib/colours.ts) so that both
// show the same colours. Kaleido never stores or changes a world.
const SHADES = ["background", "surface", "text", "accent", "good", "warn", "bad"] as const;
type Shade = (typeof SHADES)[number];
type Shades = Record<Shade, string>;
type Mode = "light" | "dark";
export interface ColourWorld {
  id: string;
  name: string;
  light: Shades;
  dark: Shades;
}

const isColour = (value: unknown): value is string =>
  typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value);
const parts = (hex: string) =>
  [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16)) as [number, number, number];
function mix(from: string, to: string, share: number): string {
  const [a, b] = [parts(from), parts(to)];
  return `#${a
    .map((value, index) =>
      Math.round(value + (b[index]! - value) * share)
        .toString(16)
        .padStart(2, "0"),
    )
    .join("")}`;
}
function luminance(hex: string): number {
  const [r, g, b] = parts(hex)
    .map((value) => value / 255)
    .map((value) => (value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)) as [
    number,
    number,
    number,
  ];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function contrast(a: string, b: string): number {
  const [low, high] = [luminance(a), luminance(b)].sort((p, q) => p - q) as [number, number];
  return (high + 0.05) / (low + 0.05);
}

/** Good to read from here on (WCAG AA). Below the second value text can hardly be made out at all. */
const READABLE = 4.5;
const LOST = 3;
const onBoth = (colour: string, shades: Shades) =>
  Math.min(contrast(colour, shades.background), contrast(colour, shades.surface));
const steps = Array.from({ length: 21 }, (_, index) => index / 20);

/** Every token of tokens.css that carries a colour. */
export function tokensOf(shades: Shades, mode: Mode): Record<string, string> {
  const { background, surface, text, accent, good, warn, bad } = shades;
  const quiet =
    [...steps]
      .reverse()
      .map((share) => mix(text, surface, share * 0.32))
      .find((colour) => onBoth(colour, shades) >= READABLE) ?? text;
  const strong =
    steps
      .map((share) => mix(surface, text, share))
      .find((colour) => contrast(colour, surface) >= LOST) ?? text;
  const onAccent = contrast("#ffffff", accent) >= contrast("#0b0d14", accent) ? "#ffffff" : "#0b0d14";
  return {
    background,
    sunken: background,
    side: mix(background, text, 0.035),
    foreground: text,
    surface,
    popover: surface,
    raised: mix(surface, text, 0.06),
    bar: mix(surface, text, 0.18),
    "muted-foreground": quiet,
    faint: quiet,
    border: mix(surface, text, 0.14),
    "border-strong": strong,
    primary: accent,
    button: accent,
    "primary-strong": mix(accent, text, 0.15),
    "primary-foreground": onAccent,
    "primary-soft": mix(surface, accent, 0.12),
    success: good,
    warning: warn,
    error: bad,
    info: accent,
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
    SHADES.every((shade) => isColour((shades as Partial<Shades> | undefined)?.[shade]));
  return world &&
    typeof world.id === "string" &&
    typeof world.name === "string" &&
    whole(world.light) &&
    whole(world.dark)
    ? (world as ColourWorld)
    : null;
}
