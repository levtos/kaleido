// Adapted from Chronicle's shadcn/ui Base components. See docs/ux/licenses.md.
import { Button as ButtonPrimitive } from "@base-ui/react/button";
import { Input as InputPrimitive } from "@base-ui/react/input";
import { Switch as SwitchPrimitive } from "@base-ui/react/switch";
import { Checkbox as CheckPrimitive } from "@base-ui/react/checkbox";
import { Radio } from "@base-ui/react/radio";
import { Slider as Range } from "@base-ui/react/slider";
import { Separator as SeparatorPrimitive } from "@base-ui/react/separator";
import { Combobox as Combo } from "@base-ui/react/combobox";
import { Tabs as Tab } from "@base-ui/react/tabs";
import { Check, ChevronDown, LoaderCircle } from "lucide-react";
import { useId } from "react";
import type { ComponentProps, ReactNode } from "react";
export { RadioGroup } from "@base-ui/react/radio-group";

type ButtonProps = Omit<ButtonPrimitive.Props, "className"> & {
  variant?: "default" | "outline" | "ghost" | "destructive";
  size?: "default" | "icon";
  loading?: boolean;
  className?: string;
};
export function Button({
  variant = "default",
  size = "default",
  loading,
  disabled,
  children,
  className = "",
  ...props
}: ButtonProps) {
  return (
    <ButtonPrimitive
      data-slot="button"
      data-variant={variant}
      data-size={size}
      className={`inline-flex shrink-0 items-center justify-center gap-2 font-medium ${className}`}
      disabled={disabled || loading}
      aria-busy={loading}
      {...props}
    >
      {loading && <LoaderCircle className="kd-spin" aria-hidden />}
      {children}
    </ButtonPrimitive>
  );
}

export function IconButton({ label, ...props }: ButtonProps & { label: string }) {
  return <Button variant="ghost" size="icon" aria-label={label} title={label} {...props} />;
}

export function Switch(props: SwitchPrimitive.Root.Props) {
  return (
    <SwitchPrimitive.Root data-slot="switch" {...props}>
      <SwitchPrimitive.Thumb data-slot="switch-thumb" />
    </SwitchPrimitive.Root>
  );
}
export function Toggle({
  label,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (value: boolean) => void;
}) {
  const id = useId();
  return (
    <label htmlFor={id} className="flex items-center justify-between gap-4">
      {label}
      <Switch id={id} checked={checked} disabled={disabled} onCheckedChange={onChange} />
    </label>
  );
}
export function Input({ type, ...props }: ComponentProps<"input">) {
  return <InputPrimitive type={type} data-slot="input" {...props} />;
}
export function Textarea(props: ComponentProps<"textarea">) {
  return <textarea data-slot="input" {...props} />;
}
export function Select(props: ComponentProps<"select">) {
  return <select data-slot="input" {...props} />;
}
export function Separator({ orientation = "horizontal", ...props }: SeparatorPrimitive.Props) {
  return <SeparatorPrimitive orientation={orientation} data-slot="separator" {...props} />;
}
export function Checkbox(props: CheckPrimitive.Root.Props) {
  return (
    <CheckPrimitive.Root data-slot="checkbox" {...props}>
      <CheckPrimitive.Indicator>
        <Check />
      </CheckPrimitive.Indicator>
    </CheckPrimitive.Root>
  );
}
export function RadioButton(props: Radio.Root.Props) {
  return (
    <Radio.Root data-slot="radio" {...props}>
      <Radio.Indicator className="kd-radio-dot" />
    </Radio.Root>
  );
}
export function Slider({ label, ...props }: Range.Root.Props & { label: string }) {
  return (
    <Range.Root className="kd-slider" {...props}>
      <Range.Control className="kd-track-area">
        <Range.Track className="kd-track">
          <Range.Indicator className="kd-fill" />
          <Range.Thumb aria-label={label} className="kd-thumb" />
        </Range.Track>
      </Range.Control>
    </Range.Root>
  );
}

export function Combobox({
  label,
  items,
  value,
  onChange,
  disabled,
  required,
  placeholder = label,
  itemLabel = String,
  itemDescription,
}: {
  label: string;
  items: string[];
  value?: string | null;
  onChange?: (value: string | null) => void;
  disabled?: boolean;
  required?: boolean;
  placeholder?: string;
  itemLabel?: (item: string) => string;
  /** A second, smaller line. It is searched as well. */
  itemDescription?: (item: string) => string | undefined;
}) {
  const matches = (item: string, query: string) =>
    `${itemLabel(item)} ${item}`.toLocaleLowerCase("de").includes(query.toLocaleLowerCase("de"));
  return (
    <Combo.Root
      items={items}
      value={value}
      onValueChange={onChange}
      disabled={disabled}
      required={required}
      itemToStringLabel={itemLabel}
      filter={itemDescription ? matches : undefined}
    >
      <Combo.InputGroup className="relative">
        <Combo.Input data-slot="input" aria-label={label} placeholder={placeholder} className="pr-10" />
        <Combo.Trigger aria-label="Auswahl öffnen" className="kd-combo-trigger">
          <ChevronDown />
        </Combo.Trigger>
      </Combo.InputGroup>
      <Combo.Portal>
        <Combo.Positioner sideOffset={4} className="kd-positioner">
          <Combo.Popup className="kd-popup kd-options">
            <Combo.Empty>Keine Treffer</Combo.Empty>
            <Combo.List>
              {(item: string) => (
                <Combo.Item className="kd-option" key={item} value={item}>
                  <span className="kd-option-text">
                    {itemLabel(item)}
                    {itemDescription?.(item) && (
                      <small className="kd-muted">{itemDescription(item)}</small>
                    )}
                  </span>
                  <Combo.ItemIndicator>
                    <Check />
                  </Combo.ItemIndicator>
                </Combo.Item>
              )}
            </Combo.List>
          </Combo.Popup>
        </Combo.Positioner>
      </Combo.Portal>
    </Combo.Root>
  );
}

export function Tabs({
  label,
  items,
  ...props
}: Tab.Root.Props & {
  label: string;
  items: { value: string; label: string; content: ReactNode; disabled?: boolean }[];
}) {
  return (
    <Tab.Root {...props}>
      <Tab.List className="kd-tabs" aria-label={label}>
        {items.map(({ value, label, disabled }) => (
          <Tab.Tab key={value} className="kd-tab" value={value} disabled={disabled}>
            {label}
          </Tab.Tab>
        ))}
      </Tab.List>
      {items.map(({ value, content }) => (
        <Tab.Panel key={value} value={value} className="py-3">
          {content}
        </Tab.Panel>
      ))}
    </Tab.Root>
  );
}
