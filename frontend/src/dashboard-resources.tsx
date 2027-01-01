import { Mantine } from "@kaleido/design-system";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { request } from "./api";

type Reading = { cpu: number | null; memory: number | null; free: number | null; total: number | null };
const gib = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 1 });
const gibibytes = (bytes: number) => gib.format(bytes / 2 ** 30);

export function SystemResources() {
  const panel = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting));
    if (panel.current) observer.observe(panel.current);
    return () => observer.disconnect();
  }, []);
  const result = useQuery({
    queryKey: ["system-resources"],
    queryFn: () => request<Reading>("system-resources"),
    enabled: visible,
    refetchInterval: visible ? 10000 : false,
    staleTime: 10000,
    retry: false,
  });
  const reading = result.isError ? undefined : result.data;
  const free = reading?.free;
  const total = reading?.total;

  return (
    <Mantine.Stack ref={panel} gap={4}>
      {([["Prozessor", reading?.cpu], ["Arbeitsspeicher", reading?.memory]] as const).map(([label, percent]) => (
        <div key={label}>
          <Mantine.Group justify="space-between">
            <Mantine.Text size="sm">{label}</Mantine.Text>
            <Mantine.Text size="sm">{percent == null ? "Kein Messwert" : `${percent} %`}</Mantine.Text>
          </Mantine.Group>
          {percent != null && <Mantine.Progress size="xs" value={percent} aria-label={label} />}
        </div>
      ))}
      <Mantine.Text size="sm">
        {free == null || !total
          ? "Speicherplatz · Kein Messwert"
          : `Speicherplatz · ${gibibytes(free)} von ${gibibytes(total)} GiB frei`}
      </Mantine.Text>
    </Mantine.Stack>
  );
}
