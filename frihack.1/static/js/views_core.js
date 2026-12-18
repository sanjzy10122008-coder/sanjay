import { api, setToken } from "./api.js";
import { renderAreaLineChart, renderDonutChart, renderGroupedBarChart, renderHorizontalBars } from "./charts.js";
import { esc, fmtMoney, fmtTs, openModal, priorityBadge, showToast, statusBadge } from "./components.js";

export function renderLanding(root, onAuthenticated) {
  let mode = "login";
  const render = () => {
    root.innerHTML = `
      <div class="landing-shell">
        <header class="landing-nav">
          <div class="brand-lockup">
            <svg width="34" height="34" viewBox="0 0 40 40" fill="none">
              <rect width="40" height="40" rx="10" fill="#14B8A6"/>
              <path d="M11 28V12L20 8L29 12V28L20 32L11 28Z" stroke="#071426" stroke-width="2.6"/>
              <path d="M20 8V32M11 16L29 24M29 16L11 24" stroke="#071426" stroke-width="2"/>
            </svg>
            <span>INDUSTRYX</span>
            <span class="brand-badge">Enterprise Ops OS</span>
          </div>
          <div style="font-size:13px;color:#CBD5E1;">Centralized Inventory • Biometric Attendance • Supply Chain • BI</div>
        </header>

        <main class="landing-grid">
          <div>
            <span class="brand-badge">REAL-TIME DIGITAL OPERATIONS MANAGER</span>
            <h1 class="hero-title">Run your entire industrial operation from <span>one live system.</span></h1>
            <p class="hero-sub">
              INDUSTRYX connects purchasing, inventory synchronization, sales billing, biometric workforce attendance,
              CRM follow-ups, and 2-day advance delivery guardrails on a single real-time database.
            </p>
            <div class="feature-pills">
              <div class="feature-pill">
                <strong>Atomic Inventory & Billing</strong>
                <span>Every confirmed purchase adds stock; every POS invoice deducts stock and alerts at reorder thresholds.</span>
              </div>
              <div class="feature-pill">
                <strong>Dual-Biometric Attendance</strong>
                <span>Fingerprint + face verification gate check-ins, with controlled Manager emergency-exit approvals.</span>
              </div>
              <div class="feature-pill">
                <strong>2-Day Delivery Guardrails</strong>
                <span>Automated T-2 and T-1 reminders, approaching deadline warnings, and delay escalation trails.</span>
              </div>
              <div class="feature-pill">
                <strong>6-Role Security & Live SSE</strong>
                <span>Instant dashboard synchronization across Administrator, Manager, Staff, Inventory, Billing & Delivery roles.</span>
              </div>
            </div>
          </div>

          <div class="auth-card">
            <div class="auth-tabs">
              <button class="auth-tab ${mode === "login" ? "active" : ""}" id="tab-login">Sign In</button>
              <button class="auth-tab ${mode === "register" ? "active" : ""}" id="tab-register">Register Business</button>
            </div>

            ${mode === "login" ? `
              <form id="login-form">
                <div class="mb-16">
                  <label>Username or Email</label>
                  <input id="login-user" required placeholder="e.g. admin" value="admin" />
                </div>
                <div class="mb-16">
                  <label>Password</label>
                  <input id="login-pass" type="password" required value="Admin@123" />
                </div>
                <button type="submit" class="btn btn-primary" style="width:100%;padding:10px;">Sign In to Operations Hub</button>
              </form>

              <div style="margin-top:18px;border-top:1px solid #E2E8F0;padding-top:14px;">
                <div style="font-size:12px;font-weight:700;color:#475569;margin-bottom:4px;">Instant Role Demo Access (Apex Precision Industries):</div>
                <div class="demo-roles-grid">
                  <button type="button" class="demo-role-btn" data-u="admin" data-p="Admin@123"><strong>Administrator</strong><span>Full system & setup</span></button>
                  <button type="button" class="demo-role-btn" data-u="manager" data-p="Manager@123"><strong>Manager</strong><span>Ops & exit approvals</span></button>
                  <button type="button" class="demo-role-btn" data-u="inventory" data-p="Inventory@123"><strong>Inventory Mgr</strong><span>Stock & purchases</span></button>
                  <button type="button" class="demo-role-btn" data-u="billing" data-p="Billing@123"><strong>Billing Operator</strong><span>POS & invoices</span></button>
                  <button type="button" class="demo-role-btn" data-u="delivery" data-p="Delivery@123"><strong>Delivery Mgr</strong><span>Tracking & delays</span></button>
                  <button type="button" class="demo-role-btn" data-u="staff" data-p="Staff@123"><strong>Staff</strong><span>Attendance & alerts</span></button>
                </div>
              </div>
            ` : `
              <form id="register-biz-form">
                <div class="form-grid">
                  <div><label>Business Name</label><input name="business_name" required placeholder="Acme Manufacturing Co." /></div>
                  <div><label>Industry Type</label><input name="industry_type" required placeholder="Manufacturing / Retail" /></div>
                  <div><label>Location</label><input name="location" required placeholder="City, State" /></div>
                  <div><label>Registration No.</label><input name="registration_number" required placeholder="REG-2026-001" /></div>
                  <div><label>Business Email</label><input name="contact_email" type="email" required placeholder="ops@company.com" /></div>
                  <div><label>Business Phone</label><input name="contact_phone" required placeholder="+1-555-0100" /></div>
                  <div><label>Admin Full Name</label><input name="admin_full_name" required placeholder="Jane Doe" /></div>
                  <div><label>Admin Username</label><input name="admin_username" required placeholder="jdoe" /></div>
                  <div><label>Admin Email</label><input name="admin_email" type="email" required placeholder="jane@company.com" /></div>
                  <div><label>Admin Password</label><input name="admin_password" type="password" required minlength="6" /></div>
                </div>
                <button type="submit" class="btn btn-primary" style="width:100%;margin-top:14px;padding:10px;">Register Business & Launch</button>
              </form>
            `}
          </div>
        </main>
      </div>
    `;

    document.getElementById("tab-login").onclick = () => { mode = "login"; render(); };
    document.getElementById("tab-register").onclick = () => { mode = "register"; render(); };

    if (mode === "login") {
      document.getElementById("login-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
          const username = document.getElementById("login-user").value;
          const password = document.getElementById("login-pass").value;
          const res = await api.post("/api/auth/login", { username, password });
          setToken(res.token);
          onAuthenticated(res.user);
        } catch (err) {
          showToast(err.message, true);
        }
      };
      document.querySelectorAll(".demo-role-btn").forEach((btn) => {
        btn.onclick = async () => {
          try {
            const res = await api.post("/api/auth/login", { username: btn.dataset.u, password: btn.dataset.p });
            setToken(res.token);
            onAuthenticated(res.user);
          } catch (err) {
            showToast(err.message, true);
          }
        };
      });
    } else {
      document.getElementById("register-biz-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const body = Object.fromEntries(fd.entries());
        try {
          const res = await api.post("/api/auth/register-business", body);
          setToken(res.token);
          showToast("Business registered and administrator signed in.");
          onAuthenticated(res.user);
        } catch (err) {
          showToast(err.message, true);
        }
      };
    }
  };
  render();
}

export async function renderOverview(container, state) {
  const data = await api.get("/api/dashboard/overview");
  const k = data.kpis;
  const cur = (data.business && data.business.currency) || "USD";

  const deliveryBars = (data.charts.delivery_status || []).map((d) => ({
    label: d.status,
    value: d.count,
    color: d.status === "Delayed" ? "#EF4444" : d.status === "Delivered" ? "#10B981" : "#0EA5E9",
  }));

  container.innerHTML = `
    <div class="flex-between mb-16">
      <div>
        <h2 style="margin:0;color:#0B1F3A;">Real-Time Operations Overview</h2>
        <div style="font-size:12.5px;color:#64748B;">
          ${esc((data.business && data.business.name) || "INDUSTRYX")} • Last synchronized: <strong class="tabular">${esc(fmtTs(data.last_updated))}</strong>
        </div>
      </div>
      <div class="flex-row">
        <button class="btn btn-outline btn-sm" id="ov-refresh-btn">↻ Refresh Live Data</button>
      </div>
    </div>

    <div class="kpi-grid-6">
      <div class="kpi-card"><span class="kpi-label">Total Products</span><span class="kpi-value">${k.total_products}</span><span class="kpi-meta">Active catalog SKUs</span></div>
      <div class="kpi-card"><span class="kpi-label">Available Stock</span><span class="kpi-value">${k.total_available_stock.toLocaleString()}</span><span class="kpi-meta">Central warehouse units</span></div>
      <div class="kpi-card" style="border-left:4px solid ${k.low_stock_products > 0 ? "#F59E0B" : "#10B981"};"><span class="kpi-label">Low-Stock SKUs</span><span class="kpi-value">${k.low_stock_products}</span><span class="kpi-meta">At or below threshold</span></div>
      <div class="kpi-card"><span class="kpi-label">Today's Sales</span><span class="kpi-value">${fmtMoney(k.today_sales, cur)}</span><span class="kpi-meta">${k.today_sales_count} invoice(s) today</span></div>
      <div class="kpi-card"><span class="kpi-label">Total Customers</span><span class="kpi-value">${k.total_customers}</span><span class="kpi-meta">CRM accounts & leads</span></div>
      <div class="kpi-card"><span class="kpi-label">Pending Follow-Ups</span><span class="kpi-value">${k.pending_followups}</span><span class="kpi-meta">Due today or overdue</span></div>
      <div class="kpi-card"><span class="kpi-label">Total Employees</span><span class="kpi-value">${k.total_employees}</span><span class="kpi-meta">Active workforce</span></div>
      <div class="kpi-card"><span class="kpi-label">Present Today</span><span class="kpi-value" style="color:#0D9488;">${k.employees_present}</span><span class="kpi-meta">Biometric verified</span></div>
      <div class="kpi-card"><span class="kpi-label">Absent Today</span><span class="kpi-value" style="color:#EF4444;">${k.employees_absent}</span><span class="kpi-meta">No check-in logged</span></div>
      <div class="kpi-card"><span class="kpi-label">Upcoming Deliveries</span><span class="kpi-value">${k.upcoming_deliveries}</span><span class="kpi-meta">Due within 48 hours</span></div>
      <div class="kpi-card"><span class="kpi-label">Pending Orders</span><span class="kpi-value">${k.pending_orders}</span><span class="kpi-meta">Active shipments</span></div>
      <div class="kpi-card" style="border-left:4px solid ${k.delayed_shipments > 0 ? "#EF4444" : "#10B981"};"><span class="kpi-label">Delayed Shipments</span><span class="kpi-value" style="color:${k.delayed_shipments > 0 ? "#EF4444" : "#0F172A"};">${k.delayed_shipments}</span><span class="kpi-meta">Escalated overdue</span></div>
    </div>

    <div class="grid-2 mb-16">
      <div class="card">
        <div class="card-header"><div><h3 class="card-title">Sales Revenue (Last 7 Days)</h3><div class="card-subtitle">Automated invoice totals</div></div></div>
        ${renderAreaLineChart(data.charts.sales, { valueKey: "revenue", labelKey: "label", color: "#0D9488" })}
      </div>
      <div class="card">
        <div class="card-header"><div><h3 class="card-title">Inventory Movement (Last 7 Days)</h3><div class="card-subtitle">Inbound stock vs outbound deductions</div></div></div>
        ${renderGroupedBarChart(data.charts.inventory_movement)}
      </div>
    </div>

    <div class="grid-2 mb-16">
      <div class="card">
        <div class="card-header"><div><h3 class="card-title">Workforce Attendance Today</h3><div class="card-subtitle">Biometric check-in & exception status</div></div></div>
        ${renderDonutChart(data.charts.attendance)}
      </div>
      <div class="card">
        <div class="card-header"><div><h3 class="card-title">Delivery Pipeline Status</h3><div class="card-subtitle">Active and completed shipments</div></div></div>
        ${renderHorizontalBars(deliveryBars)}
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <div><h3 class="card-title">Priority Notifications</h3><div class="card-subtitle">Unresolved operational alerts</div></div>
          <button class="btn btn-outline btn-sm" id="ov-all-notifs">View All</button>
        </div>
        ${data.notifications.length ? `
          <div style="display:flex;flex-direction:column;gap:8px;">
            ${data.notifications.slice(0, 6).map((n) => `
              <div style="padding:10px 12px;border:1px solid #E2E8F0;border-radius:8px;background:#F8FAFC;">
                <div class="flex-between">
                  <strong style="font-size:13px;color:#0F172A;">${esc(n.title)}</strong>
                  ${priorityBadge(n.priority)}
                </div>
                <div style="font-size:12px;color:#475569;margin-top:3px;">${esc(n.description)}</div>
                <div style="font-size:11px;color:#0D9488;margin-top:4px;font-weight:600;">Action: ${esc(n.action_required)}</div>
              </div>
            `).join("")}
          </div>
        ` : `<div style="color:#64748B;">No active alerts.</div>`}
      </div>

      <div class="card">
        <div class="card-header"><div><h3 class="card-title">Recent Business Activities</h3><div class="card-subtitle">Live cross-module audit trail</div></div></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>User</th><th>Action</th><th>Details</th><th>Time</th></tr></thead>
            <tbody>
              ${data.recent_activities.map((a) => `
                <tr>
                  <td><strong>${esc(a.user_name)}</strong><br><span style="font-size:11px;color:#64748B;">${esc(a.role_name)}</span></td>
                  <td>${esc(a.action)}</td>
                  <td style="font-size:12px;color:#475569;">${esc(a.details)}</td>
                  <td class="tabular" style="font-size:11.5px;color:#64748B;">${esc(fmtTs(a.created_at))}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  document.getElementById("ov-refresh-btn").onclick = () => state.refresh();
  const notifBtn = document.getElementById("ov-all-notifs");
  if (notifBtn) notifBtn.onclick = () => state.navigate("notifications");
}

export async function renderBusinessProfile(container, state) {
  const { business, branches } = await api.get("/api/business");
  const canWrite = state.hasPerm("business:write");
  const b = business || {};

  container.innerHTML = `
    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <div style="display:flex;align-items:center;gap:12px;">
            <div style="width:42px;height:42px;">${b.logo_svg || ""}</div>
            <div><h3 class="card-title">Business Registration & Operational Profile</h3><div class="card-subtitle">Core legal, tax, and operating details</div></div>
          </div>
        </div>
        <form id="biz-form">
          <div class="form-grid">
            <div><label>Business Name</label><input name="name" value="${esc(b.name || "")}" ${canWrite ? "" : "disabled"} required /></div>
            <div><label>Industry Type</label><input name="industry_type" value="${esc(b.industry_type || "")}" ${canWrite ? "" : "disabled"} required /></div>
            <div><label>Location / HQ Address</label><input name="location" value="${esc(b.location || "")}" ${canWrite ? "" : "disabled"} required /></div>
            <div><label>Registration Number</label><input name="registration_number" value="${esc(b.registration_number || "")}" ${canWrite ? "" : "disabled"} required /></div>
            <div><label>Contact Email</label><input name="contact_email" value="${esc(b.contact_email || "")}" ${canWrite ? "" : "disabled"} required /></div>
            <div><label>Contact Phone</label><input name="contact_phone" value="${esc(b.contact_phone || "")}" ${canWrite ? "" : "disabled"} required /></div>
            <div><label>Website</label><input name="website" value="${esc(b.website || "")}" ${canWrite ? "" : "disabled"} /></div>
            <div><label>Tax ID / EIN</label><input name="tax_id" value="${esc(b.tax_id || "")}" ${canWrite ? "" : "disabled"} /></div>
            <div><label>Operating Hours</label><input name="operating_hours" value="${esc(b.operating_hours || "")}" ${canWrite ? "" : "disabled"} /></div>
            <div><label>Currency & Tax Rate (%)</label>
              <div style="display:flex;gap:8px;">
                <select name="currency" ${canWrite ? "" : "disabled"}>
                  ${["USD", "EUR", "GBP", "INR"].map((c) => `<option value="${c}" ${b.currency === c ? "selected" : ""}>${c}</option>`).join("")}
                </select>
                <input name="tax_rate" type="number" step="0.01" value="${b.tax_rate ?? 8.5}" ${canWrite ? "" : "disabled"} />
              </div>
            </div>
          </div>
          <div class="mt-16">
            <label>Operating Details</label>
            <textarea name="operating_details" rows="2" ${canWrite ? "" : "disabled"}>${esc(b.operating_details || "")}</textarea>
          </div>
          <div class="mt-16">
            <label>Logo SVG Markup</label>
            <textarea name="logo_svg" rows="2" ${canWrite ? "" : "disabled"}>${esc(b.logo_svg || "")}</textarea>
          </div>
          ${canWrite ? `<button type="submit" class="btn btn-primary mt-16">Save Business Profile</button>` : ""}
        </form>
      </div>

      <div class="card">
        <div class="card-header">
          <div><h3 class="card-title">Business Branches (${branches.length})</h3><div class="card-subtitle">Multi-site operational locations</div></div>
          ${canWrite ? `<button class="btn btn-navy btn-sm" id="add-branch-btn">+ Add Branch</button>` : ""}
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Code</th><th>Branch Name</th><th>Location</th><th>Manager</th><th>Status</th></tr></thead>
            <tbody>
              ${branches.map((br) => `
                <tr>
                  <td><strong>${esc(br.code)}</strong> ${br.is_headquarters ? '<span class="badge badge-teal">HQ</span>' : ""}</td>
                  <td>${esc(br.name)}<br><span style="font-size:11.5px;color:#64748B;">${esc(br.phone)}</span></td>
                  <td style="font-size:12px;">${esc(br.location)}</td>
                  <td>${esc(br.manager_name)}</td>
                  <td>${statusBadge(br.status)}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  if (canWrite) {
    document.getElementById("biz-form").onsubmit = async (e) => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(e.target).entries());
      body.tax_rate = Number(body.tax_rate || 0);
      try {
        await api.put("/api/business", body);
        showToast("Business profile updated.");
        state.refresh();
      } catch (err) {
        showToast(err.message, true);
      }
    };
    document.getElementById("add-branch-btn").onclick = () => {
      openModal("Register New Branch", `
        <form id="branch-form">
          <div class="form-grid">
            <div><label>Branch Name</label><input name="name" required placeholder="West Distribution Center" /></div>
            <div><label>Branch Code</label><input name="code" required placeholder="BR-003" /></div>
            <div><label>Location</label><input name="location" required placeholder="Phoenix, AZ" /></div>
            <div><label>Phone</label><input name="phone" placeholder="+1-480-555-0190" /></div>
            <div><label>Branch Manager</label><input name="manager_name" placeholder="Manager Name" /></div>
          </div>
          <button type="submit" class="btn btn-primary mt-16">Create Branch</button>
        </form>
      `, (close) => {
        document.getElementById("branch-form").onsubmit = async (e) => {
          e.preventDefault();
          const body = Object.fromEntries(new FormData(e.target).entries());
          try {
            await api.post("/api/branches", body);
            showToast("Branch added.");
            close();
            state.refresh();
          } catch (err) {
            showToast(err.message, true);
          }
        };
      });
    };
  }
}

export async function renderUserManagement(container, state) {
  const [{ users }, { roles }, { branches }] = await Promise.all([
    api.get("/api/users"),
    api.get("/api/roles"),
    api.get("/api/business"),
  ]);

  container.innerHTML = `
    <div class="card mb-16">
      <div class="card-header">
        <div><h3 class="card-title">User Accounts & Role-Based Access Control</h3><div class="card-subtitle">Manage system users across all 6 enterprise roles</div></div>
        <button class="btn btn-primary btn-sm" id="add-user-btn">+ Register User</button>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Name</th><th>Username</th><th>Email</th><th>Role</th><th>Branch</th><th>Status</th><th>Last Login</th><th>Actions</th></tr></thead>
          <tbody>
            ${users.map((u) => `
              <tr>
                <td><strong>${esc(u.full_name)}</strong></td>
                <td><code>${esc(u.username)}</code></td>
                <td>${esc(u.email)}</td>
                <td><span class="badge badge-teal">${esc(u.role_name)}</span></td>
                <td>${esc(u.branch_name || "HQ")}</td>
                <td>${statusBadge(u.status)}</td>
                <td class="tabular" style="font-size:12px;">${esc(fmtTs(u.last_login_at))}</td>
                <td>
                  <button class="btn btn-outline btn-sm toggle-user-btn" data-id="${u.id}" data-status="${u.status}">
                    ${u.status === "active" ? "Disable" : "Enable"}
                  </button>
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="card-header"><div><h3 class="card-title">Role Permissions Matrix (6 Enterprise Roles)</h3><div class="card-subtitle">Enforced on both UI navigation and FastAPI endpoints</div></div></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Role</th><th>Description</th><th>Accessible Modules</th></tr></thead>
          <tbody>
            ${roles.map((r) => `
              <tr>
                <td><strong>${esc(r.name)}</strong></td>
                <td style="font-size:12.5px;color:#475569;">${esc(r.description)}</td>
                <td>${r.modules.map((m) => `<span class="badge badge-neutral" style="margin:2px;">${esc(m)}</span>`).join("")}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  document.getElementById("add-user-btn").onclick = () => {
    openModal("Register System User", `
      <form id="create-user-form">
        <div class="form-grid">
          <div><label>Full Name</label><input name="full_name" required /></div>
          <div><label>Username</label><input name="username" required minlength="3" /></div>
          <div><label>Email</label><input name="email" type="email" required /></div>
          <div><label>Password</label><input name="password" type="password" required minlength="6" /></div>
          <div><label>Role</label>
            <select name="role_slug">
              ${roles.map((r) => `<option value="${esc(r.slug)}">${esc(r.name)}</option>`).join("")}
            </select>
          </div>
          <div><label>Branch</label>
            <select name="branch_id">
              ${branches.map((b) => `<option value="${b.id}">${esc(b.name)}</option>`).join("")}
            </select>
          </div>
        </div>
        <button type="submit" class="btn btn-primary mt-16">Create User Account</button>
      </form>
    `, (close) => {
      document.getElementById("create-user-form").onsubmit = async (e) => {
        e.preventDefault();
        const body = Object.fromEntries(new FormData(e.target).entries());
        body.branch_id = Number(body.branch_id);
        try {
          await api.post("/api/users", body);
          showToast("User account created.");
          close();
          state.refresh();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    });
  };

  document.querySelectorAll(".toggle-user-btn").forEach((btn) => {
    btn.onclick = async () => {
      const next = btn.dataset.status === "active" ? "disabled" : "active";
      try {
        await api.put(`/api/users/${btn.dataset.id}`, { status: next });
        showToast(`User status changed to ${next}.`);
        state.refresh();
      } catch (err) {
        showToast(err.message, true);
      }
    };
  });
}

export async function renderSettings(container, state) {
  const { settings } = await api.get("/api/settings");
  container.innerHTML = `
    <div class="grid-2">
      <div class="card">
        <div class="card-header"><div><h3 class="card-title">Operational Thresholds & Automation Settings</h3><div class="card-subtitle">Controls attendance cutoffs, reminders, and sync cadence</div></div></div>
        <form id="settings-form">
          <div class="form-grid">
            <div><label>Work Shift Start Cutoff (Late after)</label><input name="work_start_time" type="time" value="${esc(settings.work_start_time || "09:15")}" /></div>
            <div><label>Work Shift End Time (Early departure before)</label><input name="work_end_time" type="time" value="${esc(settings.work_end_time || "17:30")}" /></div>
            <div><label>Delivery Advance Reminder (Days)</label><input name="delivery_reminder_days" type="number" min="1" max="7" value="${esc(settings.delivery_reminder_days || "2")}" /></div>
            <div><label>Biometric Verification Mode</label>
              <select name="biometric_mode">
                <option value="simulated" ${settings.biometric_mode === "simulated" ? "selected" : ""}>Simulated Biometric Hardware (Demo)</option>
                <option value="hardware_api" ${settings.biometric_mode === "hardware_api" ? "selected" : ""}>Live Hardware Webhook Integration</option>
              </select>
            </div>
          </div>
          <button type="submit" class="btn btn-primary mt-16">Save Settings</button>
        </form>
      </div>

      <div class="card">
        <div class="card-header"><div><h3 class="card-title">Hardware & Real-Time Architecture</h3><div class="card-subtitle">Live vs Simulated Integration Boundaries</div></div></div>
        <div class="banner banner-sim">
          <div>
            <strong>Biometric Hardware Integration Endpoint</strong>
            <div style="font-size:12.5px;margin-top:4px;">
              Physical fingerprint & face terminals authenticate against <code>POST /api/biometric/device-event</code> with device code, employee code, and match scores (&ge; 0.85). Without physical USB/IP scanners attached, the UI runs a clearly labeled <strong>Simulated Hardware Mode</strong> while still enforcing dual-step cryptographic verification tokens on the server.
            </div>
          </div>
        </div>
        <div style="font-size:12.5px;color:#475569;">
          <div><strong>Real-Time Transport:</strong> Server-Sent Events (<code>GET /api/events/stream</code>)</div>
          <div><strong>Database:</strong> Relational SQLite WAL with full PostgreSQL schema compatibility (<code>db/postgres_schema.sql</code>)</div>
        </div>
      </div>
    </div>
  `;

  document.getElementById("settings-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target).entries());
    try {
      await api.put("/api/settings", { settings: body });
      showToast("System settings saved.");
      state.refresh();
    } catch (err) {
      showToast(err.message, true);
    }
  };
}
