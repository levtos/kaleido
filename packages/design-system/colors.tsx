import { Check, RotateCcw } from "lucide-react";
import { useId, useState } from "react";
import { IconButton, Input } from "./controls";

export const isHex = (value: unknown): value is string =>
  typeof value === "string" && /^#[a-f0-9]{6}$/i.test(value);

export function ColorPicker({
  label,
  value,
  onChange,
  onReset,
  disabled,
}: {
  label: string;
  value: string;
  onChange: (color: string) => void;
  onReset?: () => void;
  disabled?: boolean;
}) {
  const [draft, setDraft] = useState<string>();
  const id = useId();
  return (
    <div className="kd-colors">
      <input
        aria-label={`${label} auswählen`}
        disabled={disabled}
        type="color"
        value={value}
        onChange={(event) => {
          setDraft(undefined);
          onChange(event.target.value);
        }}
      />
      <Input
        aria-label={`${label} als Hexwert`}
        spellCheck={false}
        autoComplete="off"
        disabled={disabled}
        value={draft ?? value}
        onBlur={() => setDraft(undefined)}
        aria-invalid={draft !== undefined}
        aria-describedby={draft === undefined ? undefined : id}
        onChange={(event) => {
          const next = event.target.value;
          if (isHex(next)) {
            setDraft(undefined);
            onChange(next);
          } else setDraft(next);
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape") setDraft(undefined);
        }}
      />
      {onReset && (
        <IconButton
          label={`${label} zurücksetzen`}
          disabled={disabled}
          onClick={() => {
            setDraft(undefined);
            onReset();
          }}
        >
          <RotateCcw />
        </IconButton>
      )}
      {draft !== undefined && (
        <small id={id} role="alert">
          Nutze # und sechs Hex-Zeichen.
        </small>
      )}
    </div>
  );
}
export function ColorPalette({
  label,
  colors,
  value,
  onChange,
}: {
  label: string;
  colors: string[];
  value: string;
  onChange: (color: string) => void;
}) {
  return (
    <fieldset className="flex flex-wrap gap-1">
      <legend className="sr-only">{label}</legend>
      {colors.map((color) => (
        <button
          type="button"
          className="kd-swatch"
          key={color}
          aria-label={`${label} ${color}`}
          aria-pressed={value === color}
          onClick={() => onChange(color)}
        >
          <span style={{ backgroundColor: color }}>{value === color && <Check />}</span>
        </button>
      ))}
    </fieldset>
  );
}
