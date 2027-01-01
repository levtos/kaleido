// Chronicle Vite BaseLayout and AppSidebar adapted to Ingress hash links.
import { Dialog } from "@base-ui/react/dialog";
import { Button, IconButton, Separator, Tooltip } from "@kaleido/design-system";
import {
  Activity,
  Triangle,
  BookOpen,
  Box,
  Boxes,
  Layers,
  LayoutDashboard,
  Link2,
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
import { pluginName, useData, type Status, type Plugin } from "./api";
import { AuthorityPage, JournalPage, PluginsPage, StatusPage } from "./pages";
import { Links } from "./links";
import { PluginPanel } from "./plugin-panel";
import PrismaArea, { isPrismaHash } from "./prisma-frame";
import { Appearance, ModeMenu } from "./theme";
import { AssistantAccess } from "./assistant-access";
import { SettingsHistory } from "./settings-history";
import logo from "../../kaleido/icon.png";

const Reference = import.meta.env.DEV ? lazy(() => import("./reference")) : null;
const Dashboard = lazy(() => import("./dashboard"));
type Link = { href: string; label: string; icon: LucideIcon; image?: string };
const systemPages: Link[] = [
  { href: "#dashboard", label: "Übersicht", icon: LayoutDashboard },
  { href: "#status", label: "Status", icon: Activity },
  { href: "#plugins", label: "Plugins", icon: Puzzle },
  { href: "#authority", label: "Hoheitsliste", icon: ShieldCheck },
  { href: "#journal", label: "Journal", icon: BookOpen },
  { href: "#appearance", label: "Erscheinungsbild", icon: Palette },
  { href: "#assistenz", label: "KI-Zugang", icon: Settings2 },
];
const system = { href: "#dashboard", label: "Kaleido", icon: Layers };
const pluginPath = (id: string) => `#module/${encodeURIComponent(id)}`;
const locationHash = () => window.location.hash;
function subscribe(callback: () => void) {
  window.addEventListener("hashchange", callback);
  return () => window.removeEventListener("hashchange", callback);
}
function Brand() {
  return (
    <div className="brand">
      <img src={logo} alt="" />
      <span>Kaleido</span>
    </div>
  );
}
/** A plugin's own symbol, with the neutral one when it cannot be shown. */
function ModuleIcon({ link: { icon: Icon, image } }: { link: Link }) {
  const [broken, setBroken] = useState<string>();
  return image && broken !== image ? (
    <img src={image} alt="" onError={() => setBroken(image)} />
  ) : (
    <Icon />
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
  function link(item: Link) {
    const { href, label } = item;
    const anchor = (
      <a
        key={href}
        className="module-link"
        href={href}
        aria-label={label}
        onClick={onSelect}
        aria-current={active === href ? "location" : undefined}
      >
        <ModuleIcon link={item} />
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
function SendingNotice() {
  const status = useData<Status>("status").data;
  return status?.sending === false ? (
    <Button variant="ghost" render={<a href="#status/schalten" />}>Schalten ist aus</Button>
  ) : null;
}
type MenuProps = { modules: Link[]; active: string; failed: boolean; framed?: boolean };
function Sidebar({ modules, active, failed, framed }: MenuProps) {
  const [compact, setCompact] = useState(readCompact);
  const title = compact ? "Seitenleiste ausklappen" : "Seitenleiste einklappen";
  return (
    <aside className="sidebar" data-compact={compact}>
      <Brand />
      <ModuleLinks modules={modules} active={active} compact={compact} failed={failed} />
      <div className="rail-footer">
        {framed && !compact && <SendingNotice />}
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
function MobileMenu(props: MenuProps) {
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
type ShellProps = {
  modules: Link[];
  failed: boolean;
  active: string;
  pages: Link[];
  page: string;
  /** The open module fills the area with its own header and tabs. */
  framed: boolean;
  embedded?: boolean;
  area: ReactNode;
  children: ReactNode;
};
function AppShell({
  modules,
  active,
  failed,
  pages,
  page,
  framed,
  embedded,
  area,
  children,
}: ShellProps) {
  const selected = useRef<HTMLAnchorElement>(null);
  const title = pages.find((item) => item.href === page)?.label ?? "Kaleido";
  const name = modules.find((item) => item.href === active)?.label ?? "Kaleido";
  useEffect(() => {
    window.scrollTo(0, 0);
    document.title = `${title} · ${name}`;
    selected.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [title, name]);
  return (
    <div className="shell" data-framed={framed}>
      <Sidebar modules={modules} active={active} failed={failed} framed={framed} />
      <div className="workspace" data-embedded={embedded}>
        {framed ? (
          <header className="topbar topbar-module">
            <MobileMenu modules={modules} active={active} failed={failed} />
            <span className="mobile-name">Kaleido</span>
            <div className="tools">
              <SendingNotice />
            </div>
          </header>
        ) : (
          <header className="topbar">
            <MobileMenu modules={modules} active={active} failed={failed} />
            <span className={embedded ? "module-name" : "mobile-name"}>{name}</span>
            {embedded ? (
              <div id="module-navigation" />
            ) : (
              <>
                <nav className="kd-tabs" aria-label={`Seiten von ${name}`}>
                  {pages.map(({ href, label }) => (
                    <a
                      key={href}
                      href={href}
                      ref={page === href ? selected : null}
                      className="kd-tab"
                      aria-current={page === href ? "page" : undefined}
                    >
                      {label}
                    </a>
                  ))}
                </nav>
              </>
            )}
            <div className="tools">
              <SendingNotice />
              {embedded && (
                <IconButton label="Mein Dashboard" render={<a href={`${active}/dashboard`} />}>
                  <LayoutDashboard />
                </IconButton>
              )}
              <ModeMenu />
            </div>
          </header>
        )}
        {!framed && <main key={page}>{children}</main>}
        {area}
      </div>
    </div>
  );
}
export function App() {
  const hash = useSyncExternalStore(subscribe, locationHash);
  const query = useData<Plugin[]>("plugins");
  const configured = useData<Status>("status").data?.prisma_configured;
  const modules: Link[] = (query.data ?? []).map(({ id, version, icon }) => ({
    href: pluginPath(id),
    label: pluginName(id),
    icon: Box,
    image: icon
      ? `api/v1/plugins/${encodeURIComponent(id)}/icon.png?version=${encodeURIComponent(version)}`
      : undefined,
  }));
  if (configured) modules.unshift({ href: "#prisma", label: "Prisma", icon: Triangle });
  // A direct link must not show another page first, while the status is still loading.
  const prisma = configured !== false && isPrismaHash(hash);
  const selected = modules.find((item) =>
    prisma
      ? item.href === "#prisma"
      : item.href === hash ||
        hash === `${item.href}/links` ||
        hash === `${item.href}/dashboard` ||
        hash === `${item.href}/settings-history` ||
        hash === `${item.href}/settings` ||
        hash === `${item.href}/manage`,
  );
  let page = systemPages.find((item) => item.href === hash)?.href
    ?? (hash ? "#status" : "#dashboard");
  let pages = systemPages;
  let content: ReactNode;
  let embedded = false;
  if (prisma) {
    pages = [{ href: "#prisma", label: "Prisma", icon: Triangle }];
    page = "#prisma";
  } else if (selected) {
    const plugin = query.data?.find((item) => pluginPath(item.id) === selected.href);
    const manage = plugin?.view ? `${selected.href}/manage` : selected.href;
    const links = `${selected.href}/links`;
    const settings = `${selected.href}/settings`;
    const dashboard = `${selected.href}/dashboard`;
    const history = `${selected.href}/settings-history`;
    pages = [];
    if (plugin?.view) pages.push({ href: selected.href, label: plugin.view.title, icon: Box });
    if (plugin) pages.push({ href: dashboard, label: "Mein Dashboard", icon: LayoutDashboard });
    pages.push({ href: manage, label: "Verwaltung", icon: Boxes });
    if (plugin?.settings && !plugin.view?.standalone)
      pages.push({ href: settings, label: "Einstellungen", icon: Settings2 });
    if (plugin?.settings) pages.push({ href: history, label: "Einstellungsverlauf", icon: BookOpen });
    if (plugin) pages.push({ href: links, label: "Verknüpfungen", icon: Link2 });
    page = pages.find((item) => item.href === hash)?.href ?? manage;
    embedded = Boolean(plugin?.view?.standalone && page === selected.href);
    content =
      plugin && page === history ? (
        <SettingsHistory plugin={plugin.id} />
      ) : plugin && page === dashboard ? (
        <Suspense fallback="Lädt …"><Dashboard plugin={plugin.id} /></Suspense>
      ) : plugin && page === links ? (
        <Links key={plugin.id} plugin={plugin} stale={query.isError || query.isPaused} />
      ) : plugin && page !== manage ? (
        <PluginPanel
          plugin={plugin}
          settings={page === settings}
          stale={query.isError || query.isPaused}
        />
      ) : (
        <PluginsPage query={query} id={decodeURIComponent(selected.href.slice("#module/".length))} />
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
      case "#dashboard":
        content = <Suspense fallback="Lädt …"><Dashboard /></Suspense>;
        break;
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
        content = <Appearance />;
        break;
      case "#assistenz":
        content = <AssistantAccess />;
        break;
      default:
        content = <StatusPage focusSending={hash === "#status/schalten"} />;
    }
  }
  return (
    <AppShell
      active={prisma ? "#prisma" : (selected?.href ?? system.href)}
      modules={modules}
      pages={pages}
      page={page}
      embedded={embedded}
      framed={prisma}
      area={configured ? <PrismaArea hash={hash} active={prisma} /> : null}
      failed={query.isError || query.isPaused}
    >
      {content}
    </AppShell>
  );
}
