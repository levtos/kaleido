// Chronicle Vite BaseLayout and AppSidebar adapted to Ingress hash links.
import { Dialog } from "@base-ui/react/dialog";
import { Badge, DropdownMenu, IconButton, Separator, Tooltip } from "@kaleido/design-system";
import {
  Activity,
  Triangle,
  Files,
  BookOpen,
  Box,
  Boxes,
  FlaskConical,
  Layers,
  Menu,
  Palette,
  PanelLeftClose,
  PanelLeftOpen,
  Puzzle,
  ShieldCheck,
  Settings2,
  X,
  type LucideIcon,
} from "lucide-react";
import {
  lazy,
  Suspense,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { useData, type Status, type Plugin } from "./api";
import { AuthorityPage, JournalPage, PluginsPage, StatusPage } from "./pages";
import { PluginPanel } from "./plugin-panel";
import { Appearance, modes, useTheme, type Theme } from "./theme";

const PrismaPage = lazy(() => import("./prisma"));
const prismaPages = [
  { href: "#prisma", label: "Verträge", icon: Files },
  { href: "#prisma/drafts", label: "Entwürfe", icon: BookOpen },
  { href: "#prisma/diagnosis", label: "Diagnose", icon: Activity },
];
const Reference = import.meta.env.DEV ? lazy(() => import("./reference")) : null;
type Link = { href: string; label: string; icon: LucideIcon };
const systemPages: Link[] = [
  { href: "#status", label: "Status", icon: Activity },
  { href: "#plugins", label: "Plugins", icon: Puzzle },
  { href: "#authority", label: "Hoheitsliste", icon: ShieldCheck },
  { href: "#journal", label: "Journal", icon: BookOpen },
  { href: "#appearance", label: "Erscheinungsbild", icon: Palette },
];
const system = { href: "#status", label: "Kaleido", icon: Layers };
const pluginPath = (id: string) => `#module/${encodeURIComponent(id)}`;
const locationHash = () => window.location.hash;
function subscribe(callback: () => void) {
  window.addEventListener("hashchange", callback);
  return () => window.removeEventListener("hashchange", callback);
}
function Brand() {
  return (
    <div className="brand">
      <svg viewBox="-16 -16 32 32" aria-hidden="true">
        {Array.from({ length: 6 }, (_, i) => i * 60).map((angle) => (
          <path
            key={angle}
            transform={`rotate(${angle})`}
            d="M0 -15 7 -8 2 -2 -1 -6Z"
            fill="currentColor"
          />
        ))}
      </svg>
      <span>Kaleido</span>
    </div>
  );
}
function ModuleLinks({
  modules,
  active,
  compact,
  onSelect,
  failed,
}: {
  modules: Link[];
  active: string;
  compact?: boolean;
  onSelect?: () => void;
  failed: boolean;
}) {
  function link({ href, label, icon: Icon }: Link) {
    const anchor = (
      <a
        key={href}
        className="module-link"
        href={href}
        aria-label={label}
        onClick={onSelect}
        aria-current={active === href ? "location" : undefined}
      >
        <Icon />
        <span>{label}</span>
      </a>
    );
    return compact ? (
      <Tooltip key={href} label={label} side="right">
        {anchor}
      </Tooltip>
    ) : (
      anchor
    );
  }
  return (
    <nav className="module-list" aria-label="Module">
      <div className="module-scroll">
        <div className="nav-caption">Module</div>
        {modules.map(link)}
        {!modules.length && (
          <p className="nav-empty">{failed ? "Module nicht verfügbar" : "Keine Module eingerichtet"}</p>
        )}
      </div>
      <Separator />
      <div className="nav-caption">System</div>
      {link(system)}
    </nav>
  );
}
function readCompact() {
  try {
    return localStorage.getItem("kaleido.compact") === "true";
  } catch {
    return false;
  }
}
function Sidebar({ modules, active, failed }: { modules: Link[]; active: string; failed: boolean }) {
  const [compact, setCompact] = useState(readCompact);
  const title = compact ? "Seitenleiste ausklappen" : "Seitenleiste einklappen";
  return (
    <aside className="sidebar" data-compact={compact}>
      <Brand />
      <ModuleLinks modules={modules} active={active} compact={compact} failed={failed} />
      <div className="rail-footer">
        <button
          type="button"
          className="module-link"
          aria-label={title}
          aria-expanded={!compact}
          title={title}
          onClick={() => {
            setCompact(!compact);
            try {
              localStorage.setItem("kaleido.compact", String(!compact));
            } catch {
              /* Session only. */
            }
          }}
        >
          {compact ? <PanelLeftOpen /> : <PanelLeftClose />}
          <span>Einklappen</span>
        </button>
      </div>
    </aside>
  );
}
function MobileMenu(props: Parameters<typeof Sidebar>[0]) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger render={<IconButton className="mobile-toggle" label="Module öffnen" />}>
        <Menu />
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Backdrop className="kd-backdrop" />
        <Dialog.Popup className="sidebar mobile-drawer">
          <Dialog.Title className="sr-only">Modulnavigation</Dialog.Title>
          <div className="flex items-center justify-between">
            <Brand />
            <Dialog.Close render={<IconButton label="Schließen" />}>
              <X />
            </Dialog.Close>
          </div>
          <ModuleLinks {...props} onSelect={() => setOpen(false)} />
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
function ModeMenu({ theme }: { theme: Theme }) {
  const Current = modes[theme.prefs.mode].icon;
  return (
    <DropdownMenu
      trigger={
        <IconButton label="Farbmodus wählen">
          <Current />
        </IconButton>
      }
      items={Object.entries(modes).map(([key, { icon: Icon, label }]) => ({
        label,
        icon: <Icon />,
        onClick: () => theme.setMode(key as keyof typeof modes),
      }))}
    />
  );
}

type ShellProps = {
  modules: Link[];
  failed: boolean;
  active: string;
  pages: Link[];
  page: string;
  theme: Theme;
  children: ReactNode;
};
function AppShell({ modules, active, failed, pages, page, theme, children }: ShellProps) {
  const selected = useRef<HTMLAnchorElement>(null);
  const title = pages.find((item) => item.href === page)?.label ?? "Kaleido";
  const name = modules.find((item) => item.href === active)?.label ?? "Kaleido";
  useEffect(() => {
    window.scrollTo(0, 0);
    document.title = `${title} · ${name}`;
    selected.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [title, name]);
  return (
    <div className="shell">
      <Sidebar modules={modules} active={active} failed={failed} />
      <div className="workspace">
        <header className="topbar">
          <MobileMenu modules={modules} active={active} failed={failed} />
          <span className="mobile-name">{name}</span>
          <nav className="kd-tabs" aria-label={`Seiten von ${name}`}>
            {pages.map(({ href, label, icon: Icon }) => (
              <a
                key={href}
                href={href}
                ref={page === href ? selected : null}
                className="kd-tab"
                aria-current={page === href ? "page" : undefined}
              >
                <Icon />
                {label}
              </a>
            ))}
          </nav>
          <div className="tools">
            <Badge tone="warning">
              <FlaskConical />
              Testbetrieb
            </Badge>
            <ModeMenu theme={theme} />
          </div>
        </header>
        <main key={page}>{children}</main>
      </div>
    </div>
  );
}
export function App() {
  const theme = useTheme();
  const hash = useSyncExternalStore(subscribe, locationHash);
  const query = useData<Plugin[]>("plugins");
  const configured = useData<Status>("status").data?.prisma_configured;
  const modules: Link[] = (query.data ?? []).map(({ id }) => ({
    href: pluginPath(id),
    label: id,
    icon: Box,
  }));
  if (configured) modules.push({ href: "#prisma", label: "Prisma", icon: Triangle });
  const prisma = configured && (hash === "#prisma" || hash.startsWith("#prisma/"));
  const selected = modules.find((item) =>
    prisma
      ? item.href === "#prisma"
      : item.href === hash || hash === `${item.href}/settings` || hash === `${item.href}/manage`,
  );
  let page = systemPages.find((item) => item.href === hash)?.href ?? "#status";
  let pages = systemPages;
  let content: ReactNode;
  if (prisma) {
    pages = prismaPages;
    page = pages.find((item) => item.href === hash)?.href ?? "#prisma";
    content = (
      <Suspense fallback="Prisma wird geladen …">
        <PrismaPage hash={hash} />
      </Suspense>
    );
  } else if (selected) {
    const plugin = query.data?.find((item) => item.id === selected.label);
    const manage = plugin?.view ? `${selected.href}/manage` : selected.href;
    const settings = `${selected.href}/settings`;
    pages = [];
    if (plugin?.view) pages.push({ href: selected.href, label: plugin.view.title, icon: Box });
    pages.push({ href: manage, label: "Verwaltung", icon: Boxes });
    if (plugin?.settings) pages.push({ href: settings, label: "Einstellungen", icon: Settings2 });
    page = pages.find((item) => item.href === hash)?.href ?? manage;
    content =
      plugin && page !== manage ? (
        <PluginPanel
          plugin={plugin}
          settings={page === settings}
          stale={query.isError || query.isPaused}
        />
      ) : (
        <PluginsPage query={query} id={selected.label} />
      );
  } else if (Reference && hash === "#ui-kit") {
    page = hash;
    content = (
      <Suspense fallback="Lädt …">
        <Reference />
      </Suspense>
    );
  } else {
    switch (page) {
      case "#plugins":
        content = <PluginsPage query={query} />;
        break;
      case "#authority":
        content = <AuthorityPage />;
        break;
      case "#journal":
        content = <JournalPage />;
        break;
      case "#appearance":
        content = <Appearance theme={theme} />;
        break;
      default:
        content = <StatusPage />;
    }
  }
  return (
    <AppShell
      active={selected?.href ?? system.href}
      modules={modules}
      pages={pages}
      page={page}
      theme={theme}
      failed={query.isError || query.isPaused}
    >
      {content}
    </AppShell>
  );
}
