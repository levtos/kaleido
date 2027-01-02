import { Mantine } from "@kaleido/design-system";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { request, states, type Plugin } from "./api";

type Reading = {
  state: Plugin["state"];
  reading: {
    headline: string;
    detail?: string;
    progress?: number | null;
    events: { id: string; at: string; label: string }[];
  } | null;
};
const activityTime = new Intl.DateTimeFormat("de-DE", { dateStyle: "short", timeStyle: "short" });

export function ProviderContent({
  path,
  display,
}: {
  path: string;
  display: string;
}) {
  const node = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting));
    if (node.current) observer.observe(node.current);
    return () => observer.disconnect();
  }, []);
  const result = useQuery({
    queryKey: [path],
    queryFn: () => request<Reading>(path),
    enabled: visible,
    refetchInterval: visible ? 5000 : false,
    retry: false,
  });
  const reading = result.isError ? null : result.data?.reading;
  return (
    <div ref={node}>
      {reading ? (
        <Mantine.Stack gap="xs">
          <Mantine.Text fw={600}>{reading.headline}</Mantine.Text>
          {reading.detail && <Mantine.Text size="sm">{reading.detail}</Mantine.Text>}
          {display === "progress" && reading.progress != null && (
            <>
              <Mantine.Progress value={reading.progress} aria-label="Fortschritt" />
              <Mantine.Text size="sm">{Math.round(reading.progress)} %</Mantine.Text>
            </>
          )}
          {display === "timeline" &&
            (reading.events.length ? (
              <Mantine.Timeline bulletSize={12} lineWidth={2} active={0}>
                {reading.events.map(({ id, at, label }) => (
                  <Mantine.Timeline.Item key={id}>
                    <Mantine.Text size="xs" c="dimmed"><time dateTime={at}>{activityTime.format(new Date(at))}</time></Mantine.Text><Mantine.Text size="sm">{label}</Mantine.Text>
                  </Mantine.Timeline.Item>
                ))}
              </Mantine.Timeline>
            ) : (
              <Mantine.Text size="sm">Kein Verlauf verfügbar.</Mantine.Text>
            ))}
        </Mantine.Stack>
      ) : (
        <Mantine.Text size="sm">
          {result.data?.state && result.data.state !== "active"
            ? states[result.data.state]
            : "Noch kein Stand verfügbar."}
        </Mantine.Text>
      )}
    </div>
  );
}
