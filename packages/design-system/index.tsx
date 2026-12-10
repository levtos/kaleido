import { Switch } from "@base-ui/react/switch";
import type { ReactNode } from "react";

export function Toggle({
  label, checked, disabled, onChange,
}: {
  label: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className="kd-control">
      <span>{label}</span>
      <Switch.Root className="kd-switch" checked={checked} disabled={disabled}
        onCheckedChange={onChange}>
        <Switch.Thumb className="kd-thumb" />
      </Switch.Root>
    </label>
  );
}

export function Panel({ title, children }: { title: string; children: ReactNode }) {
  return <section className="kd-panel"><h2>{title}</h2>{children}</section>;
}
