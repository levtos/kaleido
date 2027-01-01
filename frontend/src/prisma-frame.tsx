// The same-origin Prisma frame shares its route with Kaleido for Back and deep links.
import { Alert, Button, Loading, PageHeader } from "@kaleido/design-system";
import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { request } from "./api";

type PrismaUi = {
  state: "ok" | "update" | "unknown" | "unavailable" | "denied" | "installation";
  path?: string;
};
const INGRESS = /^\/api\/hassio_ingress\/[A-Za-z0-9_-]+\/$/;
const reasons = {
  update:
    "Diese Prisma-Version lässt sich noch nicht in Kaleido anzeigen. Aktualisiere Prisma auf 2.0.0b3 oder neuer. Bis dahin öffnest du Prisma direkt über das Menü von Home Assistant.",
  unknown:
    "Prisma nennt seine Adresse noch nicht. Versuche es gleich noch einmal oder öffne Prisma direkt über das Menü von Home Assistant.",
  unavailable: "Prisma ist nicht erreichbar. Prüfe, ob Prisma läuft. Deine Plugins bleiben bedienbar.",
  denied: "Prisma lehnt den Lese-Schlüssel ab. Prüfe ihn in den App-Einstellungen von Kaleido.",
  installation:
    "Unter der eingetragenen Adresse läuft ein anderes Prisma. Prüfe Adresse und Installations-ID in den App-Einstellungen von Kaleido.",
};
const PREFIX = "#prisma";
const RELEASE_FRAME_MS = 2000;
export const isPrismaHash = (hash: string) => hash === PREFIX || hash.startsWith(`${PREFIX}/`);
/** Prisma's page inside both addresses: `#prisma/x` here, `#/x` in the frame. */
const outer = () => window.location.hash.slice(PREFIX.length).replace(/^\//, "");
const inner = (view: Window) => view.location.hash.replace(/^#\/?/, "");

function mayRelease(view: Window) {
  try {
    // Prisma 2.0 already uses beforeunload for pending edits. Dispatching the
    // cancelable event asks those guards without navigating or showing a prompt.
    return view.document.readyState === "complete"
      && view.dispatchEvent(new Event("beforeunload", { cancelable: true }));
  } catch {
    return false;
  }
}

export default function PrismaArea({ hash, active }: { hash: string; active: boolean }) {
  const query = useQuery({
    queryKey: ["prisma-ui"],
    queryFn: () => request<PrismaUi>("prisma-ui"),
    enabled: active,
    refetchInterval: active ? 15000 : false,
  });
  const path =
    query.data?.state === "ok" && INGRESS.test(query.data.path ?? "") ? query.data.path : undefined;
  const [source, setSource] = useState<string | null>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const lastPage = useRef("");
  const shown = useRef(active);
  shown.current = active;

  useEffect(() => {
    if (path && active && !source) setSource(`${path}#/${outer() || lastPage.current}`);
  }, [path, active, source]);

  useEffect(() => {
    if (active || !source) return;
    const timer = window.setTimeout(() => {
      const view = frame.current?.contentWindow;
      if (!shown.current && view && mayRelease(view)) setSource(null);
    }, RELEASE_FRAME_MS);
    return () => window.clearTimeout(timer);
  }, [active, source]);

  /** Prisma moved: name its page here without adding a second step to the history. */
  const report = useCallback(() => {
    const view = frame.current?.contentWindow;
    if (!shown.current || !view || !isPrismaHash(window.location.hash)) return;
    const page = inner(view);
    lastPage.current = page;
    const next = page ? `${PREFIX}/${page}` : PREFIX;
    if (window.location.hash !== next) window.history.replaceState(window.history.state, "", next);
  }, []);

  // The address changed here (a link, a typed address, Back): take Prisma there.
  useEffect(() => {
    const view = frame.current?.contentWindow;
    if (!active || !view || view.location.href === "about:blank" || !isPrismaHash(hash)) return;
    const page = outer();
    if (!page) report();
    else if (inner(view) !== page) view.location.replace(`${view.location.pathname}#/${page}`);
  }, [hash, active, report]);

  const watch = () => {
    const view = frame.current?.contentWindow;
    if (!view) return;
    // Prisma's router changes its address without any event, so the calls are followed.
    for (const name of ["pushState", "replaceState"] as const) {
      const original = view.history[name].bind(view.history);
      view.history[name] = (...args: Parameters<History["pushState"]>) => {
        original(...args);
        report();
      };
    }
    view.addEventListener("popstate", report);
    view.addEventListener("hashchange", report);
    report();
  };

  const state = query.isError ? "unavailable" : query.data?.state;
  const reason = state && state !== "ok" ? reasons[state] : undefined;
  return (
    <>
      {active && !source && (
        <main>
          <PageHeader title="Prisma" />
          {reason ? (
            <Alert tone="warning">
              <p>{reason}</p>
              <Button variant="outline" onClick={() => query.refetch()} loading={query.isFetching}>
                Erneut versuchen
              </Button>
            </Alert>
          ) : (
            <Loading />
          )}
        </main>
      )}
      {source && (
        <div className="module-frame" data-active={active} inert={!active}>
          {active && reason && <Alert tone="warning">{reason}</Alert>}
          <iframe ref={frame} title="Prisma" src={source} onLoad={watch} />
        </div>
      )}
    </>
  );
}
