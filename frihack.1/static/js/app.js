import { api, getToken, setToken } from "./api.js";
import { esc, iconSvg, showToast } from "./components.js";
import { renderBusinessProfile, renderLanding, renderOverview, renderSettings, renderUserManagement } from "./views_core.js";
import { renderInventory, renderPurchases, renderSalesBilling } from "./views_inventory.js";
import { renderAttendance, renderCustomers, renderEmployees } from "./views_people.js";
import { renderAnalytics, renderDeliveries, renderInsights, renderNotifications, renderReports, renderSupplyChain } from "./views_supply.js";

const NAV_GROUPS = [
  {
    group: "Core Operations",
    items: [
      { id: "overview", label: "Overview" },
      { id: "business", label: "Business Profile" },
    ],
  },
  {
    group: "Stock & Commercial",
    items: [
      { id: "inventory", label: "Inventory Management" },
      { id: "purchases", label: "Purchase Management" },
      { id: "sales", label: "Sales and Billing" },
      { id: "customers", label: "Customer Management" },
    ],
  },
  {
    group: "Workforce & Security",
    items: [
      { id: "employees", label: "Employee Management" },
      { id: "attendance", label: "Biometric Attendance" },
    ],
  },
  {
    group: "Logistics & Alerts",
    items: [
      { id: "supply_chain", label: "Supply Chain" },
      { id: "deliveries", label: "Delivery Tracking" },
      { id: "notifications", label: "Notifications" },
    ],
  },
  {
    group: "Intelligence & Admin",
    items: [
      { id: "analytics", label: "Business Analytics" },
      { id: "insights", label: "Operational Insights" },
      { id: "reports", label: "Reports" },
      { id: "users", label: "User Management" },
      { id: "settings", label: "Settings" },
    ],
  },
];

const RENDERERS = {
  overview: renderOverview,
  business: renderBusinessProfile,
  inventory: renderInventory,
  purchases: renderPurchases,
  sales: renderSalesBilling,
  customers: renderCustomers,
  employees: renderEmployees,
  attendance: renderAttendance,
  supply_chain: renderSupplyChain,
  deliveries: renderDeliveries,
  notifications: renderNotifications,
  analytics: renderAnalytics,
  insights: renderInsights,
  reports: renderReports,
  users: renderUserManagement,
  settings: renderSettings,
};

const state = {
  user: null,
  currentRoute: "overview",
  unreadAlerts: 0,
  sse: null,
  mobileOpen: false,

  hasPerm(perm) {
    return (this.user?.permissions || []).includes(perm);
  },
  hasModule(mod) {
    return (this.user?.modules || []).includes(mod);
  },
  navigate(mod) {
    if (!this.hasModule(mod)) {
      showToast(`Your role (${this.user?.role_name}) does not have access to ${mod}.`, true);
      return;
    }
    this.currentRoute = mod;
    this.mobileOpen = false;
    renderShell();
  },
  async refresh() {
    await renderCurrentView();
    await this.refreshTopBadge();
  },
  async refreshTopBadge() {
    if (!this.user || !this.hasPerm("notifications:read")) return;
    try {
      const data = await api.get("/api/notifications");
      this.unreadAlerts = data.unresolved_count || 0;
      const badge = document.getElementById("notif-nav-badge");
      if (badge) {
        badge.textContent = this.unreadAlerts;
        badge.classList.toggle("hidden", this.unreadAlerts === 0);
      }
      const topBtn = document.getElementById("top-bell-count");
      if (topBtn) topBtn.textContent = String(this.unreadAlerts);
    } catch {
      // ignore transient errors
    }
  },
};

function connectSSE() {
  if (state.sse) {
    state.sse.close();
    state.sse = null;
  }
  const token = getToken();
  if (!token) return;
  const es = new EventSource(`/api/events/stream?token=${encodeURIComponent(token)}`);
  es.addEventListener("update", () => {
    state.refreshTopBadge();
    if (["overview", "notifications", "insights", "deliveries"].includes(state.currentRoute)) {
      renderCurrentView();
    }
  });
  es.onerror = () => {
    const pill = document.getElementById("sse-status-text");
    if (pill) pill.textContent = "Reconnecting...";
  };
  es.addEventListener("connected", () => {
    const pill = document.getElementById("sse-status-text");
    if (pill) pill.textContent = "Live Sync";
  });
  state.sse = es;
}

async function renderCurrentView() {
  const outlet = document.getElementById("page-outlet");
  if (!outlet) return;
  const fn = RENDERERS[state.currentRoute] || renderOverview;
  try {
    await fn(outlet, state);
  } catch (err) {
    outlet.innerHTML = `<div class="card"><h3 style="color:#B91C1C;margin-top:0;">Unable to load module</h3><p>${esc(err.message)}</p></div>`;
  }
}

function renderShell() {
  const root = document.getElementById("app");
  if (!state.user) {
    renderLanding(root, (user) => {
      state.user = user;
      state.currentRoute = user.modules.includes("overview") ? "overview" : user.modules[0];
      connectSSE();
      renderShell();
    });
    return;
  }

  const allItems = NAV_GROUPS.flatMap((g) => g.items);
  const currentMeta = allItems.find((i) => i.id === state.currentRoute) || { label: "Overview" };

  root.innerHTML = `
    <div class="app-shell">
      <aside class="sidebar ${state.mobileOpen ? "open" : ""}" id="app-sidebar">
        <div class="sidebar-header">
          <div class="brand-lockup" style="font-size:16px;">
            <svg width="28" height="28" viewBox="0 0 40 40" fill="none">
              <rect width="40" height="40" rx="10" fill="#14B8A6"/>
              <path d="M11 28V12L20 8L29 12V28L20 32L11 28Z" stroke="#071426" stroke-width="2.6"/>
            </svg>
            <span>INDUSTRYX</span>
          </div>
          <button class="btn btn-ghost btn-sm mobile-menu-btn" id="close-drawer-btn" style="color:#fff;">✕</button>
        </div>

        <nav class="sidebar-nav">
          ${NAV_GROUPS.map((grp) => {
            const allowed = grp.items.filter((it) => state.hasModule(it.id));
            if (!allowed.length) return "";
            return `
              <div class="nav-group-label">${esc(grp.group)}</div>
              ${allowed.map((it) => `
                <button class="nav-item ${state.currentRoute === it.id ? "active" : ""}" data-route="${it.id}">
                  <span class="nav-item-left">${iconSvg(it.id)}<span>${esc(it.label)}</span></span>
                  ${it.id === "notifications" ? `<span class="nav-badge ${state.unreadAlerts === 0 ? "hidden" : ""}" id="notif-nav-badge">${state.unreadAlerts}</span>` : ""}
                </button>
              `).join("")}
            `;
          }).join("")}
        </nav>

        <div class="sidebar-footer">
          <div style="font-weight:700;color:#fff;">${esc(state.user.full_name)}</div>
          <div style="color:#14B8A6;font-size:11.5px;margin-bottom:8px;">${esc(state.user.role_name)} • ${esc(state.user.branch_name || "HQ")}</div>
          <button class="btn btn-outline btn-sm" id="logout-btn" style="width:100%;background:rgba(255,255,255,0.08);color:#fff;border-color:rgba(255,255,255,0.18);">Sign Out</button>
        </div>
      </aside>

      <div class="main-area">
        <header class="topbar">
          <div class="topbar-left">
            <button class="btn btn-outline btn-sm mobile-menu-btn" id="open-drawer-btn">☰</button>
            <h1 class="topbar-title">${esc(currentMeta.label)}</h1>
          </div>
          <div class="topbar-right">
            <span class="live-pill"><span class="live-dot"></span><span id="sse-status-text">Live Sync</span></span>
            ${state.hasModule("notifications") ? `
              <button class="btn btn-outline btn-sm" id="top-bell-btn">
                Alerts <span class="badge badge-danger" id="top-bell-count">${state.unreadAlerts}</span>
              </button>
            ` : ""}
            <span class="badge badge-teal">${esc(state.user.role_name)}</span>
          </div>
        </header>
        <main class="page-content" id="page-outlet">
          <div style="padding:36px;text-align:center;color:#64748B;">Loading ${esc(currentMeta.label)}...</div>
        </main>
      </div>
    </div>
  `;

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.onclick = () => state.navigate(btn.dataset.route);
  });

  const openBtn = document.getElementById("open-drawer-btn");
  if (openBtn) openBtn.onclick = () => { state.mobileOpen = true; document.getElementById("app-sidebar").classList.add("open"); };
  const closeBtn = document.getElementById("close-drawer-btn");
  if (closeBtn) closeBtn.onclick = () => { state.mobileOpen = false; document.getElementById("app-sidebar").classList.remove("open"); };

  const bellBtn = document.getElementById("top-bell-btn");
  if (bellBtn) bellBtn.onclick = () => state.navigate("notifications");

  document.getElementById("logout-btn").onclick = async () => {
    try { await api.post("/api/auth/logout", {}); } catch { /* ignore */ }
    if (state.sse) state.sse.close();
    setToken("");
    state.user = null;
    renderShell();
  };

  renderCurrentView();
  state.refreshTopBadge();
}

async function bootstrap() {
  if (getToken()) {
    try {
      const res = await api.get("/api/auth/me");
      state.user = res.user;
      connectSSE();
    } catch {
      setToken("");
    }
  }
  renderShell();
}

bootstrap();
