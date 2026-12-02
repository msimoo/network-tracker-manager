import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bell,
  Globe,
  Headphones,
  HeartPulse,
  LayoutDashboard,
  LogOut,
  Monitor,
  Moon,
  Network,
  ScrollText,
  Search,
  Server,
  ShieldCheck,
  Sparkles,
  Sun,
  Tv,
  UserCheck,
  Users,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ApiError, api, type AlertCounts, type CurrentUser } from "./api";
import { useUi } from "./i18n";
import { ActivityView } from "./views/ActivityView";
import { AdvancedOpsView } from "./views/AdvancedOpsView";
import { AlertsView } from "./views/AlertsView";
import { DirectoryView } from "./views/DirectoryView";
import { EndpointsView } from "./views/EndpointsView";
import { EnterpriseView } from "./views/EnterpriseView";
import { HospitalToolsView } from "./views/HospitalToolsView";
import { InfrastructureView } from "./views/InfrastructureView";
import { NetworkView } from "./views/NetworkView";
import { NocWallboardView } from "./views/NocWallboardView";
import { Overview } from "./views/Overview";
import { SecurityView } from "./views/SecurityView";
import { StaffPortalView } from "./views/StaffPortalView";
import { StatusView } from "./views/StatusView";
import { ReviewView } from "./views/ReviewView";

type View =
  | "overview"
  | "alerts"
  | "directory"
  | "review"
  | "telemetry"
  | "infrastructure"
  | "endpoints"
  | "security"
  | "ops"
  | "hospital"
  | "advanced"
  | "activity"
  | "status";

const NAV: { id: View; label: string; group: string; permission: string | null }[] = [
  { id: "overview", label: "Overview", group: "Operations", permission: null },
  { id: "alerts", label: "Alerts", group: "Operations", permission: "alert.read" },
  { id: "ops", label: "Helpdesk & Ops", group: "Operations", permission: null },
  { id: "hospital", label: "Switch Ports & QR", group: "Operations", permission: "network.read" },
  { id: "advanced", label: "Advanced Ops", group: "Operations", permission: "network.read" },
  { id: "directory", label: "Directory", group: "Identity & Policy", permission: "ad.read" },
  { id: "review", label: "Review", group: "Identity & Policy", permission: "ad.read" },
  { id: "security", label: "Security", group: "Identity & Policy", permission: "ad.read" },
  { id: "endpoints", label: "Endpoints", group: "Fleet & Network", permission: "endpoint.read" },
  { id: "infrastructure", label: "Infrastructure", group: "Fleet & Network", permission: "network.read" },
  { id: "telemetry", label: "Telemetry", group: "Fleet & Network", permission: "network.read" },
  { id: "activity", label: "Activity", group: "Governance", permission: "audit.read" },
  { id: "status", label: "Status", group: "Governance", permission: null },
];

function NavIcon({ view }: { view: View }) {
  const cls = "h-4 w-4 shrink-0";
  switch (view) {
    case "overview":
      return <LayoutDashboard className={cls} aria-hidden="true" />;
    case "alerts":
      return <Bell className={cls} aria-hidden="true" />;
    case "ops":
      return <Headphones className={cls} aria-hidden="true" />;
    case "hospital":
      return <Network className={cls} aria-hidden="true" />;
    case "advanced":
      return <Sparkles className={cls} aria-hidden="true" />;
    case "directory":
      return <Users className={cls} aria-hidden="true" />;
    case "review":
      return <UserCheck className={cls} aria-hidden="true" />;
    case "security":
      return <ShieldCheck className={cls} aria-hidden="true" />;
    case "endpoints":
      return <Monitor className={cls} aria-hidden="true" />;
    case "infrastructure":
      return <Server className={cls} aria-hidden="true" />;
    case "telemetry":
      return <Activity className={cls} aria-hidden="true" />;
    case "activity":
      return <ScrollText className={cls} aria-hidden="true" />;
    case "status":
      return <HeartPulse className={cls} aria-hidden="true" />;
  }
}

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed";
}

export function App() {
  const { theme, toggleTheme, toggleLang, t } = useUi();
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState("");
  const [adUser, setAdUser] = useState("");
  const [adPass, setAdPass] = useState("");
  const [adBusy, setAdBusy] = useState(false);
  const initialAssetTag = new URLSearchParams(window.location.search).get("asset") ?? undefined;
  const [portalMode, setPortalMode] = useState(
    () => window.location.pathname.startsWith("/portal"),
  );
  const [nocMode, setNocMode] = useState(
    () => window.location.pathname.startsWith("/noc"),
  );
  const [cmdQuery, setCmdQuery] = useState("");
  const [view, setView] = useState<View>(initialAssetTag ? "hospital" : "overview");

  const QUICK_TASKS: { label: string; hint: string; target: View; keywords: string }[] = [
    { label: "Unlock / Reset AD User", hint: "Directory", target: "directory", keywords: "unlock password reset user ad group ou laps" },
    { label: "Control PC / Open RDP / Restart", hint: "Endpoints", target: "endpoints", keywords: "pc rdp restart shutdown wol winrm user locator" },
    { label: "Locate Switch Port / Scan QR Asset", hint: "Switch Ports & QR", target: "hospital", keywords: "switch port mac vlan qr barcode nas backup digest" },
    { label: "Scan Local Network / Topology Map", hint: "Infrastructure", target: "infrastructure", keywords: "lan scan rogue topology map dns dhcp bounce" },
    { label: "IT Tickets / Asset Labels / Print Queue", hint: "Helpdesk & Ops", target: "ops", keywords: "ticket helpdesk asset warranty label pfsense block print ssl cert" },
    { label: "Wi-Fi Heatmap / NetFlow / Patches / SSH", hint: "Advanced Ops", target: "advanced", keywords: "wifi heatmap netflow cve patch ssh linux edr vlan onboarding entra" },
    { label: "GPO / DC Health / PowerShell Runbooks", hint: "Security", target: "security", keywords: "gpo dc health kerberos runbook jit usb blacklist threat" },
    { label: "Active Alerts & Telegram/Email", hint: "Alerts", target: "alerts", keywords: "alert telegram teams email report" },
  ];
  const cmdMatches = cmdQuery.trim()
    ? QUICK_TASKS.filter(
        (item) =>
          item.label.toLowerCase().includes(cmdQuery.trim().toLowerCase()) ||
          item.keywords.includes(cmdQuery.trim().toLowerCase()),
      ).slice(0, 6)
    : [];
  const [alertCounts, setAlertCounts] = useState<AlertCounts | null>(null);

  const loadSession = useCallback(async () => {
    try {
      setUser(await api.me());
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) {
        setMessage("API unavailable");
      }
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSession().catch(() => {
      setMessage("API unavailable");
      setLoading(false);
    });
  }, [loadSession]);

  useEffect(() => {
    if (!user?.permissions?.includes("alert.read")) {
      setAlertCounts(null);
      return;
    }
    let cancelled = false;
    const refresh = () => {
      api
        .alertSummary()
        .then((body) => {
          if (!cancelled) {
            setAlertCounts(body.counts);
          }
        })
        .catch(() => undefined);
    };
    refresh();
    const timer = window.setInterval(refresh, 60000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [user]);

  async function signIn(
    role: "helpdesk" | "platform_admin" | "endpoint_operator" | "dc_admin",
    identity?: { subject: string; display_name: string },
  ) {
    setMessage("");
    try {
      await api.signInLocally(role, identity);
      await loadSession();
    } catch (error) {
      setMessage(describe(error));
    }
  }

  async function signOut() {
    try {
      await api.signOut();
      setUser(null);
      setView("overview");
      setMessage("Signed out");
    } catch (error) {
      setMessage(describe(error));
    }
  }

  async function signInWithAd(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAdBusy(true);
    setMessage("");
    try {
      await api.adLogin(adUser.trim(), adPass);
      setAdPass("");
      await loadSession();
    } catch (error) {
      setMessage(describe(error));
    } finally {
      setAdBusy(false);
    }
  }

  const can = (permission: string | null) =>
    permission === null || Boolean(user?.permissions?.includes(permission));

  if (portalMode) {
    return <StaffPortalView onBackToAdmin={() => setPortalMode(false)} />;
  }

  if (user && nocMode) {
    const primarySite = user.scopes
      .filter((scope) => scope.startsWith("site:"))
      .map((scope) => scope.slice(5))[0];
    return <NocWallboardView site={primarySite} onExit={() => setNocMode(false)} />;
  }

  if (!user) {
    return (
      <div className="app is-guest">
        <header className="topbar">
          <div className="brand">
            <span className="brand-mark" aria-hidden="true">
              <i />
              <i />
              <i />
              <i />
            </span>
            <span className="brand-name">AD-NMS</span>
          </div>
          <span className="brand-sub">{t("brand.sub")}</span>
          <div className="topbar-right">
            <button type="button" className="btn ghost tiny" onClick={() => setPortalMode(true)}>
              {t("topbar.portal")}
            </button>
            <button type="button" className="btn ghost tiny" onClick={toggleLang}>
              {t("topbar.lang_toggle")}
            </button>
            <button type="button" className="btn ghost tiny" onClick={toggleTheme}>
              {theme === "dark" ? t("topbar.light") : t("topbar.dark")}
            </button>
          </div>
        </header>
        <main className="guest">
          <div className="guest-card">
            <p className="eyebrow">{t("guest.eyebrow")}</p>
            <h1>AD-NMS</h1>
            <p>{loading ? t("guest.checking") : t("guest.prompt")}</p>
            {!loading && (
              <>
                <form
                  aria-label="Active Directory sign-in"
                  onSubmit={(event) => void signInWithAd(event)}
                  style={{ display: "grid", gap: 10, marginBottom: 16 }}
                >
                  <label className="field" style={{ margin: 0 }}>
                    {t("guest.username")}
                    <input
                      required
                      autoComplete="username"
                      placeholder="administrator@example.test or EXAMPLE\admin"
                      value={adUser}
                      onChange={(event) => setAdUser(event.target.value)}
                    />
                  </label>
                  <label className="field" style={{ margin: 0 }}>
                    {t("guest.password")}
                    <input
                      type="password"
                      required
                      autoComplete="current-password"
                      value={adPass}
                      onChange={(event) => setAdPass(event.target.value)}
                    />
                  </label>
                  <button type="submit" className="btn" disabled={adBusy}>
                    {adBusy ? t("guest.signing_in") : t("guest.ad_signin")}
                  </button>
                </form>
                <div className="guest-actions">
                  {import.meta.env.DEV && (
                    <>
                      <button
                        type="button"
                        className="btn ghost"
                        onClick={() =>
                          void signIn("dc_admin", {
                            subject: "fixture-dc-admin",
                            display_name: "DC Admin",
                          })
                        }
                      >
                        DC Admin sign-in
                      </button>
                      <button type="button" className="btn ghost" onClick={() => void signIn("helpdesk")}>
                        Local fixture sign-in
                      </button>
                      <button
                        type="button"
                        className="btn ghost"
                        onClick={() => void signIn("platform_admin")}
                      >
                        Platform admin sign-in
                      </button>
                      <button
                        type="button"
                        className="btn ghost"
                        onClick={() =>
                          void signIn("platform_admin", {
                            subject: "fixture-approver",
                            display_name: "A. Approver",
                          })
                        }
                      >
                        Approver sign-in
                      </button>
                      <button
                        type="button"
                        className="btn ghost"
                        onClick={() =>
                          void signIn("endpoint_operator", {
                            subject: "fixture-endpoint",
                            display_name: "E. Operator",
                          })
                        }
                      >
                        Endpoint operator sign-in
                      </button>
                    </>
                  )}
                  <a className="btn ghost" href="/api/v1/auth/login">
                    Organization sign-in
                  </a>
                </div>
              </>
            )}
            {message && (
              <p role="status" className="status">
                {message}
              </p>
            )}
          </div>
        </main>
      </div>
    );
  }

  const activeAlertCount = (alertCounts?.open ?? 0) + (alertCounts?.acknowledged ?? 0);
  const available = NAV.filter((item) => can(item.permission));
  const active = available.some((item) => item.id === view) ? view : available[0]?.id ?? "overview";

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <i />
            <i />
            <i />
            <i />
          </span>
          <span className="brand-name">AD-NMS</span>
        </div>
        <span className="brand-sub">{t("brand.sub")}</span>
        <div className="cmd-wrap">
          <Search className="cmd-icon h-3.5 w-3.5" aria-hidden="true" />
          <input
            type="search"
            className="cmd-input"
            value={cmdQuery}
            onChange={(e) => setCmdQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && cmdMatches.length > 0) {
                setView(cmdMatches[0].target);
                setCmdQuery("");
              }
            }}
            placeholder={t("topbar.quick_find")}
            aria-label="Quick task jump"
          />
          {cmdMatches.length > 0 && (
            <div className="cmd-menu" role="listbox">
              {cmdMatches.map((m) => (
                <button
                  key={m.label}
                  type="button"
                  className="cmd-option"
                  onClick={() => {
                    setView(m.target);
                    setCmdQuery("");
                  }}
                >
                  <span>{m.label}</span>
                  <small>{m.hint}</small>
                </button>
              ))}
            </div>
          )}
        </div>
        <div className="topbar-right">
          <Button type="button" variant="ghost" size="xs" onClick={() => setNocMode(true)}>
            <Tv className="h-3.5 w-3.5" aria-hidden="true" />
            NOC TV
          </Button>
          <Button type="button" variant="ghost" size="xs" onClick={() => setPortalMode(true)}>
            {t("topbar.portal")}
          </Button>
          <Button type="button" variant="ghost" size="xs" onClick={toggleLang}>
            <Globe className="h-3.5 w-3.5" aria-hidden="true" />
            {t("topbar.lang_toggle")}
          </Button>
          <Button type="button" variant="ghost" size="xs" onClick={toggleTheme}>
            {theme === "dark" ? (
              <Sun className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <Moon className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            {theme === "dark" ? t("topbar.light") : t("topbar.dark")}
          </Button>
          <Badge variant="default">{user.role.replaceAll("_", " ")}</Badge>
          <div className="who">
            <strong>{user.display_name}</strong>
            <span>
              {user.scopes.find((scope) => scope.startsWith("site:")) ??
                user.scopes[0] ??
                "no scope"}
            </span>
          </div>
          <Button type="button" variant="outline" size="xs" onClick={() => void signOut()}>
            <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
            {t("topbar.signout")}
          </Button>
        </div>
      </header>

      <nav className="rail" aria-label="Sections">
        {Array.from(new Set(available.map((item) => item.group))).map((group) => (
          <div key={group}>
            <span className="rail-group-label">{t(`group.${group}`, group)}</span>
            {available
              .filter((item) => item.group === group)
              .map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="nav-item"
                  aria-current={active === item.id ? "page" : undefined}
                  onClick={() => setView(item.id)}
                >
                  <NavIcon view={item.id} />
                  {t(`nav.${item.id}`, item.label)}
                  {item.id === "alerts" && activeAlertCount > 0 && (
                    <span className="nav-badge" aria-label={`${activeAlertCount} active alerts`}>
                      {activeAlertCount}
                    </span>
                  )}
                </button>
              ))}
          </div>
        ))}
        <dl className="rail-foot">
          <dt>{t("rail.scope")}</dt>
          <dd>{user.scopes.length > 0 ? user.scopes.join(", ") : t("rail.none")}</dd>
        </dl>
      </nav>

      <main className="content">
        {active === "overview" && <Overview onNavigate={setView} />}
        {active === "alerts" && (
          <AlertsView canManage={can("alert.manage")} canConfigure={can("alert.configure")} />
        )}
        {active === "directory" && <DirectoryView permissions={user.permissions} />}
        {active === "review" && (
          <ReviewView canApprove={can("ad.user.disable.approve")} subject={user.subject} />
        )}
        {active === "telemetry" && (
          <NetworkView
            canPoll={can("network.poll")}
            canConfigure={can("network.configure")}
          />
        )}
        {active === "infrastructure" && (
          <InfrastructureView
            sites={user.scopes
              .filter((scope) => scope.startsWith("site:"))
              .map((scope) => scope.slice(5))}
            subject={user.subject}
            canPoll={can("network.poll")}
            canRequestBounce={can("network.change.request")}
            canApproveBounce={can("network.change.approve")}
            canManageInfra={can("network.infra.manage")}
          />
        )}
        {active === "endpoints" && (
          <EndpointsView
            canCollect={can("endpoint.change")}
            canManage={can("endpoint.change")}
            canControl={can("endpoint.control")}
            canPower={can("endpoint.power")}
            canBulk={can("endpoint.bulk")}
            canSyncAd={can("endpoint.change") && can("ad.read")}
            sites={user.scopes
              .filter((scope) => scope.startsWith("site:"))
              .map((scope) => scope.slice(5))}
          />
        )}
        {active === "security" && (
          <SecurityView
            canManageGpo={can("ad.computer.manage")}
            canConfigure={can("platform.configure")}
            canPower={can("endpoint.power")}
            canControl={can("endpoint.control")}
          />
        )}
        {active === "ops" && (
          <EnterpriseView
            sites={user.scopes
              .filter((scope) => scope.startsWith("site:"))
              .map((scope) => scope.slice(5))}
            canConfigure={can("platform.configure")}
            canManageInfra={can("network.infra.manage")}
            canChangeEndpoints={can("endpoint.change")}
          />
        )}
        {active === "hospital" && (
          <HospitalToolsView
            sites={user.scopes
              .filter((scope) => scope.startsWith("site:"))
              .map((scope) => scope.slice(5))}
            canPoll={can("network.poll")}
            canConfigure={can("platform.configure")}
            initialAssetTag={initialAssetTag}
          />
        )}
        {active === "advanced" && (
          <AdvancedOpsView
            sites={user.scopes
              .filter((scope) => scope.startsWith("site:"))
              .map((scope) => scope.slice(5))}
            onOpenNoc={() => setNocMode(true)}
          />
        )}
        {active === "activity" && <ActivityView />}
        {active === "status" && <StatusView permissions={user.permissions} />}
        {message && (
          <p role="status" className="status">
            {message}
          </p>
        )}
      </main>
    </div>
  );
}
