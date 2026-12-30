import {
  CircleCheck,
  CircleAlert,
  Info,
  TriangleAlert,
  LoaderCircle,
  Inbox,
  CircleMinus,
} from "lucide-react";
import type { ComponentProps, ReactNode } from "react";

const icons = {
  success: CircleCheck,
  warning: TriangleAlert,
  error: CircleAlert,
  info: Info,
  neutral: CircleMinus,
};
export type Tone = keyof typeof icons;
type Message = { tone?: Tone; children: ReactNode };
export function Badge({ tone = "neutral", children }: Message) {
  return (
    <span className="kd-badge" data-tone={tone}>
      {tone === "warning" && <TriangleAlert />}
      {children}
    </span>
  );
}
export function StatusBadge({ tone = "neutral", children }: Message) {
  const Icon = icons[tone];
  return (
    <Badge tone={tone}>
      {tone !== "warning" && <Icon />}
      {children}
    </Badge>
  );
}
export function Alert({ tone = "info", children }: Message) {
  const Icon = icons[tone];
  return (
    <div className="kd-alert" data-tone={tone} role={tone === "error" ? "alert" : "note"}>
      <Icon />
      <div>{tone === "warning" && <strong>Achtung! </strong>}{children}</div>
    </div>
  );
}
export function Loading({ children = "Daten werden geladen …" }: { children?: ReactNode }) {
  return (
    <div role="status" className="kd-loading">
      <LoaderCircle className="kd-spin" />
      {children}
    </div>
  );
}
export function EmptyState({
  title,
  children,
  icon = <Inbox />,
}: {
  title: string;
  children?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <div className="kd-empty">
      {icon}
      <strong>{title}</strong>
      <div className="kd-muted">{children}</div>
    </div>
  );
}
export function ErrorState({
  children = "Die Daten sind gerade nicht verfügbar.",
}: {
  children?: ReactNode;
}) {
  return <Alert tone="error">{children}</Alert>;
}
export function Progress({ label, ...props }: ComponentProps<"progress"> & { label: string }) {
  return <progress className="kd-progress" aria-label={label} {...props} />;
}
export function Table(props: ComponentProps<"table">) {
  return (
    <div className="kd-scroll">
      <table className="kd-table" {...props} />
    </div>
  );
}
type Heading = { title: string; description?: ReactNode; actions?: ReactNode };
export function PageHeader({ title, description, actions }: Heading) {
  return (
    <header className="kd-heading">
      <div>
        <h1>{title}</h1>
        {description && <p className="kd-muted">{description}</p>}
      </div>
      {actions}
    </header>
  );
}
export function SectionHeader({ title, description, actions }: Heading) {
  return (
    <div className="kd-heading">
      <div>
        <h2>{title}</h2>
        {description && <p className="kd-muted">{description}</p>}
      </div>
      {actions}
    </div>
  );
}
export function SettingsGroup({ children, ...heading }: Heading & { children: ReactNode }) {
  return (
    <section className="kd-group">
      <SectionHeader {...heading} />
      <div className="kd-surface">{children}</div>
    </section>
  );
}
export const Panel = SettingsGroup;
export function SettingsRow({
  icon,
  label,
  description,
  children,
}: {
  label: ReactNode;
  icon?: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="kd-row">
      {icon && <div className="kd-row-icon">{icon}</div>}
      <div className="kd-label">
        <div>{label}</div>
        {description && <div className="kd-muted">{description}</div>}
      </div>
      {children}
    </div>
  );
}
