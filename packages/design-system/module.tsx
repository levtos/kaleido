import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./controls";

type Card = { icon: ReactNode; title: string; description?: ReactNode };
export function ModuleTile({ icon, title, description, onClick }: { onClick: () => void } & Card) {
  return (
    <Button className="kd-tile" variant="outline" onClick={onClick}>
      <span className="kd-glyph">{icon}</span>
      <span>
        <b>{title}</b>
        <small>{description}</small>
      </span>
      <ChevronRight aria-hidden="true" />
    </Button>
  );
}
export function Metric({ icon, title, description, value }: Card & { value: ReactNode }) {
  return (
    <div className="kd-metric">
      <span className="kd-glyph">{icon}</span>
      <div>
        <small>{title}</small>
        <b>{value}</b>
        <small>{description}</small>
      </div>
    </div>
  );
}
export function ChangeList({
  changes,
}: {
  changes: { label: string; before: string; after: string }[];
}) {
  return (
    <dl className="kd-changes">
      {changes.map(({ label, before, after }) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>Vorher · {before}</dd>
          <dd>Danach · {after}</dd>
        </div>
      ))}
    </dl>
  );
}
