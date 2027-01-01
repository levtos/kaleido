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
    events: { at: string; label: string }[];
  } | null;
};
const activityTime = new Intl.DateTimeFormat("de-DE", { dateStyle: "short", timeStyle: "short" });

export function ProviderContent({
  plugin,
  element,
  display,
}: {
  plugin: string;
  element: string;
  display: string;
}) {
  const node = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting));
    if (node.current) observer.observe(node.current);
    return () => observer.disconnect();
  }, []);
  const path = `plugins/${plugin}/dashboard/${element}`;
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
              <Mantine.Text size="sm">{reading.progress} %</Mantine.Text>
            </>
          )}
          {display === "timeline" &&
            (reading.events.length ? (
              <ul>
                {reading.events.map(({ at, label }, index) => (
                  <li key={`${at}:${index}`}>
                    <time dateTime={at}>{activityTime.format(new Date(at))}</time> {label}
                  </li>
                ))}
              </ul>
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
