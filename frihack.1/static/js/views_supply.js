import { api, downloadCsv } from "./api.js";
import { renderAreaLineChart, renderHorizontalBars } from "./charts.js";
import { esc, fmtMoney, fmtTs, openModal, priorityBadge, showToast, statusBadge } from "./components.js";

export async function renderSupplyChain(container, state) {
  const canWrite = state.hasPerm("supply_chain:write");
  const { suppliers } = await api.get("/api/suppliers");

  container.innerHTML = `
    <div class="card mb-16">
      <div class="card-header">
        <div><h3 class="card-title">Smart Supply Chain & Supplier Directory (${suppliers.length})</h3><div class="card-subtitle">Monitor supplier performance, on-time delivery rates, and purchase history</div></div>
        ${canWrite ? `<button class="btn btn-primary btn-sm" id="add-sup-btn">+ Register Supplier</button>` : ""}
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Supplier ID</th><th>Supplier & Contact</th><th>Products Supplied</th><th>Orders / Delays</th><th>On-Time Rate</th><th>Rating</th><th>Recent Purchases</th></tr></thead>
          <tbody>
            ${suppliers.map((s) => `
              <tr>
                <td><strong>${esc(s.supplier_code)}</strong></td>
                <td><strong>${esc(s.name)}</strong><br><span style="font-size:11.5px;color:#64748B;">${esc(s.contact_person)} • ${esc(s.phone)}</span></td>
                <td style="font-size:12px;">${esc(s.products_supplied)}</td>
                <td class="tabular">${s.total_orders} total / <span style="color:${s.delayed_orders > 0 ? "#EF4444" : "#0D9488"};font-weight:700;">${s.delayed_orders} delayed</span></td>
                <td><span class="badge ${s.on_time_rate >= 90 ? "badge-success" : s.on_time_rate >= 80 ? "badge-warning" : "badge-danger"}">${Number(s.on_time_rate).toFixed(1)}%</span></td>
                <td class="tabular">★ ${Number(s.rating).toFixed(1)}</td>
                <td style="font-size:11.5px;color:#475569;">${(s.recent_purchases || []).map((p) => `${esc(p.purchase_code)} (${p.quantity_ordered}x)`).join(", ") || "—"}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="card-header"><div><h3 class="card-title">Supplier On-Time Performance</h3></div></div>
      ${renderHorizontalBars(suppliers.map((s) => ({
        label: `${s.supplier_code} — ${s.name}`,
        value: Number(s.on_time_rate).toFixed(1),
        color: s.on_time_rate >= 90 ? "#0D9488" : s.on_time_rate >= 80 ? "#F59E0B" : "#EF4444",
      })), { maxOverride: 100, unit: "%" })}
    </div>
  `;

  if (canWrite) {
    document.getElementById("add-sup-btn").onclick = () => {
      openModal("Register Supplier", `
        <form id="sup-form">
          <div class="form-grid">
            <div><label>Supplier Name</label><input name="name" required /></div>
            <div><label>Contact Person</label><input name="contact_person" required /></div>
            <div><label>Email</label><input name="email" type="email" required /></div>
            <div><label>Phone</label><input name="phone" required /></div>
            <div><label>Address</label><input name="address" /></div>
            <div><label>Products Supplied</label><input name="products_supplied" placeholder="Motors, Sensors..." /></div>
          </div>
          <button type="submit" class="btn btn-primary mt-16">Save Supplier</button>
        </form>
      `, (close) => {
        document.getElementById("sup-form").onsubmit = async (e) => {
          e.preventDefault();
          try {
            await api.post("/api/suppliers", Object.fromEntries(new FormData(e.target).entries()));
            showToast("Supplier registered.");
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

export async function renderDeliveries(container, state) {
  let bucket = "all";
  const canWrite = state.hasPerm("deliveries:write");
  const canConfirm = state.hasPerm("deliveries:confirm");

  const load = async () => {
    const [data, supRes, custRes] = await Promise.all([
      api.get("/api/deliveries"),
      state.hasPerm("supply_chain:read") ? api.get("/api/suppliers") : Promise.resolve({ suppliers: [] }),
      state.hasPerm("customers:read") ? api.get("/api/customers") : Promise.resolve({ customers: [] }),
    ]);
    const s = data.summary;
    const list = bucket === "all" ? data.orders : (data.buckets[bucket] || []);

    container.innerHTML = `
      <div class="kpi-grid-6 mb-16">
        <div class="kpi-card"><span class="kpi-label">Today's Deliveries</span><span class="kpi-value">${s.today_count}</span><span class="kpi-meta">${esc(data.today)}</span></div>
        <div class="kpi-card"><span class="kpi-label">Tomorrow</span><span class="kpi-value">${s.tomorrow_count}</span><span class="kpi-meta">${esc(data.tomorrow)}</span></div>
        <div class="kpi-card" style="border-left:4px solid #0EA5E9;"><span class="kpi-label">Due Within 2 Days</span><span class="kpi-value">${s.within_two_days_count}</span><span class="kpi-meta">2-day reminder window</span></div>
        <div class="kpi-card"><span class="kpi-label">Pending Active</span><span class="kpi-value">${s.pending_count}</span><span class="kpi-meta">In pipeline</span></div>
        <div class="kpi-card"><span class="kpi-label">Completed</span><span class="kpi-value" style="color:#0D9488;">${s.completed_count}</span><span class="kpi-meta">Authorized delivery</span></div>
        <div class="kpi-card" style="border-left:4px solid ${s.delayed_count ? "#EF4444" : "#10B981"};"><span class="kpi-label">Delayed</span><span class="kpi-value" style="color:${s.delayed_count ? "#EF4444" : "#0F172A"};">${s.delayed_count}</span><span class="kpi-meta">Escalated overdue</span></div>
      </div>

      ${data.buckets.within_two_days.length ? `
        <div class="banner banner-warn">
          <div>
            <strong>Two-Day Advance & Preparation Reminders (${data.buckets.within_two_days.length} Shipment(s))</strong>
            <div style="font-size:12.5px;margin-top:4px;">
              ${data.buckets.within_two_days.map((o) => `<strong>${esc(o.order_code)}</strong> (${esc(o.counterparty_name)} — due ${esc(o.expected_delivery_date)}, ${o.days_remaining}d left, status: ${esc(o.status)}, owner: ${esc(o.assigned_manager_name)})`).join("<br>")}
            </div>
          </div>
          <button class="btn btn-outline btn-sm" id="scan-del-btn">Run Delay & Reminder Scan</button>
        </div>
      ` : ""}

      <div class="card">
        <div class="card-header">
          <div><h3 class="card-title">Order & Delivery Tracking</h3><div class="card-subtitle">7-stage tracking • Delivery confirmation strictly required before marking Delivered</div></div>
          <div class="flex-row">
            ${canWrite ? `<button class="btn btn-primary btn-sm" id="add-order-btn">+ Create Order</button>` : ""}
          </div>
        </div>

        <div class="flex-row mb-16">
          ${[
            ["all", `All (${data.orders.length})`],
            ["today", `Today (${s.today_count})`],
            ["tomorrow", `Tomorrow (${s.tomorrow_count})`],
            ["within_two_days", `Due ≤ 2 Days (${s.within_two_days_count})`],
            ["pending", `Pending (${s.pending_count})`],
            ["delayed", `Delayed (${s.delayed_count})`],
            ["completed", `Delivered (${s.completed_count})`],
          ].map(([k, lbl]) => `<button class="btn btn-sm ${bucket === k ? "btn-navy" : "btn-outline"} del-tab-btn" data-b="${k}">${lbl}</button>`).join("")}
        </div>

        <div class="table-wrap">
          <table>
            <thead><tr><th>Order ID</th><th>Counterparty & Items</th><th>Expected Date</th><th>Remaining</th><th>Status</th><th>Owner</th><th>Actions</th></tr></thead>
            <tbody>
              ${list.map((o) => `
                <tr style="${o.status === "Delayed" ? "background:#FEF2F2;" : ""}">
                  <td><strong>${esc(o.order_code)}</strong><br><span style="font-size:11px;color:#64748B;">${o.order_type === "supplier_inbound" ? "Inbound" : "Outbound"}</span></td>
                  <td><strong>${esc(o.counterparty_name)}</strong><br><span style="font-size:12px;color:#475569;">${esc(o.product_summary)} (${o.total_quantity} qty)</span></td>
                  <td class="tabular">${esc(o.expected_delivery_date)}</td>
                  <td class="tabular">${o.status === "Delivered" ? "Done" : o.days_remaining < 0 ? `<span style="color:#B91C1C;font-weight:700;">${Math.abs(o.days_remaining)}d overdue</span>` : `${o.days_remaining}d left`}</td>
                  <td>${statusBadge(o.status)}</td>
                  <td>${esc(o.assigned_manager_name)}</td>
                  <td class="flex-row">
                    <button class="btn btn-outline btn-sm del-hist-btn" data-id="${o.id}">History</button>
                    ${canWrite && o.status !== "Delivered" ? `<button class="btn btn-outline btn-sm del-status-btn" data-id="${o.id}">Update Status</button>` : ""}
                    ${canConfirm && o.status !== "Delivered" ? `<button class="btn btn-primary btn-sm del-confirm-btn" data-id="${o.id}" data-code="${esc(o.order_code)}">Confirm Delivery</button>` : ""}
                  </td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    `;

    document.querySelectorAll(".del-tab-btn").forEach((btn) => {
      btn.onclick = () => { bucket = btn.dataset.b; load(); };
    });

    const scanBtn = document.getElementById("scan-del-btn");
    if (scanBtn) {
      scanBtn.onclick = async () => {
        const res = await api.post("/api/deliveries/scan", {});
        showToast(`Reminder & delay scan finished (${res.scan_stats.alerts_active} active alerts).`);
        load();
      };
    }

    if (canWrite) {
      document.getElementById("add-order-btn").onclick = () => {
        const defDate = new Date(Date.now() + 2 * 86400000).toISOString().slice(0, 10);
        openModal("Create Tracked Order / Shipment", `
          <form id="order-form">
            <div class="form-grid">
              <div><label>Order Type</label>
                <select name="order_type" id="ord-type">
                  <option value="supplier_inbound">Supplier Inbound</option>
                  <option value="customer_outbound">Customer Outbound</option>
                </select>
              </div>
              <div><label>Supplier / Counterparty Name</label>
                <input name="counterparty_name" list="sup-dl" required placeholder="Titan Robotics & Drives" />
                <datalist id="sup-dl">
                  ${(supRes.suppliers || []).map((s) => `<option value="${esc(s.name)}">`).join("")}
                  ${(custRes.customers || []).map((c) => `<option value="${esc(c.name)}">`).join("")}
                </datalist>
              </div>
              <div><label>Ordered Products Summary</label><input name="product_summary" required placeholder="15x AC Servo Motor 1.5kW" /></div>
              <div><label>Total Quantity</label><input name="total_quantity" type="number" min="1" value="15" required /></div>
              <div><label>Expected Delivery Date</label><input name="expected_delivery_date" type="date" value="${defDate}" required /></div>
              <div><label>Assigned Delivery Manager</label><input name="assigned_manager_name" value="Devon Brooks" required /></div>
            </div>
            <div class="mt-16"><label>Notes</label><input name="notes" /></div>
            <button type="submit" class="btn btn-primary mt-16">Create Order</button>
          </form>
        `, (close) => {
          document.getElementById("order-form").onsubmit = async (e) => {
            e.preventDefault();
            const f = e.target;
            try {
              await api.post("/api/orders", {
                order_type: f.order_type.value,
                counterparty_name: f.counterparty_name.value,
                product_summary: f.product_summary.value,
                total_quantity: Number(f.total_quantity.value),
                expected_delivery_date: f.expected_delivery_date.value,
                assigned_manager_name: f.assigned_manager_name.value,
                notes: f.notes.value,
              });
              showToast("Order created and reminder schedule activated.");
              close();
              load();
            } catch (err) {
              showToast(err.message, true);
            }
          };
        });
      };

      document.querySelectorAll(".del-status-btn").forEach((btn) => {
        btn.onclick = () => {
          const ord = data.orders.find((o) => o.id === Number(btn.dataset.id));
          openModal(`Update Status — ${ord.order_code}`, `
            <form id="st-form">
              <div class="mb-16">
                <label>Delivery Status (Use Confirm Delivery for final Delivered state)</label>
                <select name="status">
                  ${["Order Placed", "Processing", "Dispatched", "In Transit", "Out for Delivery", "Delayed"].map((st) => `<option value="${st}" ${ord.status === st ? "selected" : ""}>${st}</option>`).join("")}
                </select>
              </div>
              <div class="mb-16"><label>Progress Notes</label><input name="notes" placeholder="Carrier departed regional hub" /></div>
              <div class="mb-16"><label>Delay Reason (if Delayed)</label><input name="delay_reason" placeholder="Weather / customs / carrier backlog" /></div>
              <button type="submit" class="btn btn-primary">Save Status Update</button>
            </form>
          `, (close) => {
            document.getElementById("st-form").onsubmit = async (e) => {
              e.preventDefault();
              try {
                await api.put(`/api/orders/${ord.id}/status`, Object.fromEntries(new FormData(e.target).entries()));
                showToast("Delivery status updated.");
                close();
                load();
              } catch (err) {
                showToast(err.message, true);
              }
            };
          });
        };
      });
    }

    if (canConfirm) {
      document.querySelectorAll(".del-confirm-btn").forEach((btn) => {
        btn.onclick = () => {
          openModal(`Authorized Delivery Confirmation — ${btn.dataset.code}`, `
            <form id="conf-del-form">
              <div class="mb-16"><label>Receiving Authority / Confirmer Name</label><input name="confirmed_by_name" value="${esc(state.user.full_name)}" required /></div>
              <div class="mb-16"><label>Inspection & Confirmation Notes</label><textarea name="confirmation_notes" rows="2" required placeholder="Packages inspected, quantity verified, POD signed"></textarea></div>
              <button type="submit" class="btn btn-primary">Authorize & Mark Delivered</button>
            </form>
          `, (close) => {
            document.getElementById("conf-del-form").onsubmit = async (e) => {
              e.preventDefault();
              try {
                await api.post(`/api/orders/${btn.dataset.id}/confirm-delivery`, Object.fromEntries(new FormData(e.target).entries()));
                showToast("Delivery confirmed and alerts resolved.");
                close();
                load();
              } catch (err) {
                showToast(err.message, true);
              }
            };
          });
        };
      });
    }

    document.querySelectorAll(".del-hist-btn").forEach((btn) => {
      btn.onclick = () => {
        const ord = data.orders.find((o) => o.id === Number(btn.dataset.id));
        openModal(`Tracking Timeline — ${ord.order_code}`, `
          <div style="margin-bottom:12px;font-size:13px;">
            <strong>${esc(ord.counterparty_name)}</strong> • ${esc(ord.product_summary)} • Expected: <strong>${esc(ord.expected_delivery_date)}</strong>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Event</th><th>Status</th><th>Message / Delay Reason</th><th>By</th><th>Time</th></tr></thead>
              <tbody>
                ${(ord.history || []).map((h) => `
                  <tr>
                    <td><code>${esc(h.event_type)}</code></td>
                    <td>${statusBadge(h.status)}</td>
                    <td style="font-size:12px;">${esc(h.message)}${h.delay_reason ? `<div style="color:#B91C1C;">Reason: ${esc(h.delay_reason)}</div>` : ""}</td>
                    <td>${esc(h.recorded_by)}</td>
                    <td class="tabular" style="font-size:11.5px;">${esc(fmtTs(h.created_at))}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        `);
      };
    });
  };
  await load();
}

export async function renderNotifications(container, state) {
  let category = "";
  let priority = "";
  let showResolved = false;
  const canWrite = state.hasPerm("notifications:write");

  const load = async () => {
    const qs = new URLSearchParams({ category, priority, include_resolved: String(showResolved) });
    const data = await api.get(`/api/notifications?${qs}`);

    container.innerHTML = `
      <div class="card">
        <div class="card-header">
          <div><h3 class="card-title">Live Notification & Alert Engine (${data.unresolved_count} Active)</h3><div class="card-subtitle">Deduplicated real-time alerts across Inventory, Workforce, CRM, and Deliveries</div></div>
          <div class="flex-row">
            <select id="n-cat" style="width:150px;">
              <option value="">All Categories</option>
              ${["inventory", "employees", "customers", "deliveries"].map((c) => `<option value="${c}" ${category === c ? "selected" : ""}>${c}</option>`).join("")}
            </select>
            <select id="n-pri" style="width:140px;">
              <option value="">All Priorities</option>
              ${["critical", "high", "medium", "low"].map((p) => `<option value="${p}" ${priority === p ? "selected" : ""}>${p}</option>`).join("")}
            </select>
            <label style="display:flex;align-items:center;gap:6px;margin:0;"><input type="checkbox" id="n-res-cb" ${showResolved ? "checked" : ""} style="width:auto;" /> Show Resolved</label>
          </div>
        </div>

        <div class="table-wrap">
          <table>
            <thead><tr><th>Priority</th><th>Category</th><th>Alert & Description</th><th>Related Record</th><th>Owner</th><th>Required Action</th><th>Time</th><th>Actions</th></tr></thead>
            <tbody>
              ${data.notifications.length ? data.notifications.map((n) => `
                <tr style="${n.is_resolved ? "opacity:0.6;" : ""}">
                  <td>${priorityBadge(n.priority)}</td>
                  <td><span class="badge badge-neutral">${esc(n.category)}</span></td>
                  <td><strong>${esc(n.title)}</strong><div style="font-size:12px;color:#475569;">${esc(n.description)}</div></td>
                  <td style="font-size:12px;">${esc(n.related_label)}</td>
                  <td>${esc(n.responsible_person)}</td>
                  <td style="font-size:12px;color:#0D9488;font-weight:600;">${esc(n.action_required)}</td>
                  <td class="tabular" style="font-size:11.5px;">${esc(fmtTs(n.created_at))}</td>
                  <td class="flex-row">
                    ${!n.is_read ? `<button class="btn btn-outline btn-sm n-read-btn" data-id="${n.id}">Read</button>` : ""}
                    ${!n.is_resolved && canWrite ? `<button class="btn btn-primary btn-sm n-resolve-btn" data-id="${n.id}">Resolve</button>` : ""}
                  </td>
                </tr>
              `).join("") : `<tr><td colspan="8" style="text-align:center;color:#64748B;padding:24px;">No notifications match filters.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    `;

    document.getElementById("n-cat").onchange = (e) => { category = e.target.value; load(); };
    document.getElementById("n-pri").onchange = (e) => { priority = e.target.value; load(); };
    document.getElementById("n-res-cb").onchange = (e) => { showResolved = e.target.checked; load(); };

    document.querySelectorAll(".n-read-btn").forEach((btn) => {
      btn.onclick = async () => { await api.post(`/api/notifications/${btn.dataset.id}/read`, {}); state.refreshTopBadge(); load(); };
    });
    document.querySelectorAll(".n-resolve-btn").forEach((btn) => {
      btn.onclick = async () => { await api.post(`/api/notifications/${btn.dataset.id}/resolve`, {}); showToast("Alert resolved."); state.refreshTopBadge(); load(); };
    });
  };
  await load();
}

export async function renderAnalytics(container) {
  let filters = { period: "weekly", category: "", department: "", status_filter: "" };

  const load = async () => {
    const qs = new URLSearchParams(filters);
    const data = await api.get(`/api/analytics?${qs}`);
    const salesChart = data.sales_series.map((r) => ({ label: r.day.slice(5), revenue: r.revenue }));

    container.innerHTML = `
      <div class="card mb-16">
        <div class="card-header">
          <div><h3 class="card-title">Business Intelligence & Analytics</h3><div class="card-subtitle">Range: ${esc(data.filters.start_date)} to ${esc(data.filters.end_date)}</div></div>
          <div class="flex-row no-print">
            <button class="btn btn-outline btn-sm" id="an-csv-btn">Export Sales CSV</button>
            <button class="btn btn-navy btn-sm" id="an-pdf-btn">Print / Export PDF</button>
          </div>
        </div>
        <div class="flex-row no-print">
          <select id="an-period" style="max-width:140px;">
            <option value="daily" ${filters.period === "daily" ? "selected" : ""}>Daily</option>
            <option value="weekly" ${filters.period === "weekly" ? "selected" : ""}>Weekly (7d)</option>
            <option value="monthly" ${filters.period === "monthly" ? "selected" : ""}>Monthly (30d)</option>
          </select>
          <select id="an-cat" style="max-width:170px;">
            <option value="">All Categories</option>
            ${data.options.categories.map((c) => `<option value="${esc(c)}" ${filters.category === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
          </select>
          <select id="an-dept" style="max-width:170px;">
            <option value="">All Departments</option>
            ${data.options.departments.map((d) => `<option value="${esc(d)}" ${filters.department === d ? "selected" : ""}>${esc(d)}</option>`).join("")}
          </select>
          <select id="an-status" style="max-width:170px;">
            <option value="">All Delivery Statuses</option>
            ${["Order Placed", "Processing", "Dispatched", "In Transit", "Out for Delivery", "Delivered", "Delayed"].map((s) => `<option value="${esc(s)}" ${filters.status_filter === s ? "selected" : ""}>${esc(s)}</option>`).join("")}
          </select>
          <button class="btn btn-primary btn-sm" id="an-apply-btn">Apply Filters</button>
        </div>
      </div>

      <div class="grid-2 mb-16">
        <div class="card">
          <div class="card-header"><h3 class="card-title">Sales Revenue Trend</h3></div>
          ${renderAreaLineChart(salesChart, { valueKey: "revenue", labelKey: "label" })}
        </div>
        <div class="card">
          <div class="card-header"><h3 class="card-title">Purchases vs Sales Comparison</h3></div>
          ${renderHorizontalBars([
            { label: "Total Sales Revenue", value: data.purchase_vs_sales.sales, color: "#0D9488" },
            { label: "Stock Purchases Spend", value: data.purchase_vs_sales.purchases, color: "#0F2942" },
          ], { unit: " USD" })}
          <div class="mt-16"><h4 style="margin:0 0 8px;">Delivery Status Distribution</h4>
          ${renderHorizontalBars(data.delivery_performance.map((d) => ({
            label: d.status,
            value: d.count,
            color: d.status === "Delayed" ? "#EF4444" : d.status === "Delivered" ? "#10B981" : "#0EA5E9",
          })))}</div>
        </div>
      </div>

      <div class="grid-2 mb-16">
        <div class="card">
          <div class="card-header"><h3 class="card-title">Product Movement Analysis</h3></div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>SKU</th><th>Product</th><th>In</th><th>Out</th><th>Avail</th></tr></thead>
              <tbody>
                ${data.product_movement.map((p) => `
                  <tr><td><strong>${esc(p.sku)}</strong></td><td>${esc(p.name)}</td><td class="tabular">+${p.units_in}</td><td class="tabular">-${p.units_out}</td><td class="tabular"><strong>${p.available_quantity}</strong></td></tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>

        <div class="card">
          <div class="card-header"><h3 class="card-title">Department Attendance Summary</h3></div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Department</th><th>Records</th><th>On Time</th><th>Late</th><th>Avg Hrs</th></tr></thead>
              <tbody>
                ${data.attendance_summary.map((a) => `
                  <tr><td><strong>${esc(a.department)}</strong></td><td class="tabular">${a.total_records}</td><td class="tabular">${a.on_time || 0}</td><td class="tabular">${a.late || 0}</td><td class="tabular">${a.avg_hours}h</td></tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    document.getElementById("an-apply-btn").onclick = () => {
      filters = {
        period: document.getElementById("an-period").value,
        category: document.getElementById("an-cat").value,
        department: document.getElementById("an-dept").value,
        status_filter: document.getElementById("an-status").value,
      };
      load();
    };
    document.getElementById("an-csv-btn").onclick = () => downloadCsv("sales");
    document.getElementById("an-pdf-btn").onclick = () => window.print();
  };
  await load();
}

export async function renderInsights(container, state) {
  const data = await api.get("/api/insights");
  const insights = data.insights || [];

  container.innerHTML = `
    <div class="card mb-16">
      <div class="card-header">
        <div>
          <h3 class="card-title">Adaptive Operational Insights (${insights.length} Detected)</h3>
          <div class="card-subtitle">Automated real-time analysis strictly grounded in recorded business transactions • Generated ${esc(fmtTs(data.generated_at))}</div>
        </div>
        <button class="btn btn-outline btn-sm" id="ins-refresh-btn">↻ Re-Analyze Records</button>
      </div>

      ${insights.length ? `
        <div style="display:flex;flex-direction:column;gap:12px;">
          ${insights.map((ins) => `
            <div style="border:1px solid #E2E8F0;border-left:4px solid ${ins.priority === "critical" ? "#EF4444" : ins.priority === "high" ? "#F59E0B" : "#0D9488"};border-radius:10px;padding:14px 16px;background:#F8FAFC;">
              <div class="flex-between">
                <div class="flex-row">
                  ${priorityBadge(ins.priority)}
                  <span class="badge badge-neutral">${esc(ins.category)}</span>
                  <strong style="font-size:14.5px;color:#0B1F3A;">${esc(ins.detected_issue)}</strong>
                </div>
                <span class="tabular" style="font-size:11.5px;color:#64748B;">Detected: ${esc(fmtTs(ins.detected_at))}</span>
              </div>
              <div style="margin-top:8px;font-size:13px;"><strong>Affected Record:</strong> ${esc(ins.affected_record)}</div>
              <div style="margin-top:4px;font-size:12.5px;color:#475569;"><strong>Supporting Data:</strong> ${esc(ins.supporting_data)}</div>
              <div class="flex-between" style="margin-top:8px;">
                <span style="font-size:12.5px;color:#0D9488;font-weight:700;">Suggested Action: ${esc(ins.suggested_action)}</span>
                <button class="btn btn-outline btn-sm ins-nav-btn" data-mod="${esc(ins.record_module)}">Open Module →</button>
              </div>
            </div>
          `).join("")}
        </div>
      ` : `<div style="padding:24px;text-align:center;color:#64748B;">All operational metrics are healthy with no anomalies detected.</div>`}
    </div>
  `;

  document.getElementById("ins-refresh-btn").onclick = () => state.refresh();
  document.querySelectorAll(".ins-nav-btn").forEach((btn) => {
    btn.onclick = () => state.navigate(btn.dataset.mod);
  });
}

export async function renderReports(container) {
  const { logs } = await api.get("/api/audit-logs");
  const reportCards = [
    { type: "inventory", title: "Inventory Valuation & Stock Levels", desc: "Complete SKU list, available & damaged stock, thresholds, and cost valuation." },
    { type: "sales", title: "Sales & Invoice Register", desc: "All issued invoices, customer totals, tax, discounts, and cashier records." },
    { type: "attendance", title: "Biometric Attendance & Hours Report", desc: "Daily/weekly/monthly check-ins, check-outs, working hours, and verification modes." },
    { type: "deliveries", title: "Supply Chain & Delivery Performance", desc: "Order statuses, expected vs actual delivery dates, and responsible managers." },
    { type: "audit", title: "Enterprise Security & Activity Audit Log", desc: "Immutable trail of user logins, stock updates, approvals, and confirmations." },
  ];

  container.innerHTML = `
    <div class="card mb-16">
      <div class="card-header">
        <div><h3 class="card-title">Enterprise Reports & Exports</h3><div class="card-subtitle">Download real database snapshots as CSV or print formatted PDF reports</div></div>
        <button class="btn btn-navy btn-sm no-print" id="rep-print-btn">Print / Export PDF View</button>
      </div>
      <div class="grid-3">
        ${reportCards.map((r) => `
          <div style="border:1px solid #E2E8F0;border-radius:10px;padding:14px;background:#F8FAFC;display:flex;flex-direction:column;justify-content:space-between;gap:12px;">
            <div>
              <strong style="color:#0B1F3A;">${esc(r.title)}</strong>
              <p style="font-size:12px;color:#64748B;margin:6px 0 0;">${esc(r.desc)}</p>
            </div>
            <button class="btn btn-primary btn-sm csv-exp-btn" data-type="${r.type}">↓ Download CSV</button>
          </div>
        `).join("")}
      </div>
    </div>

    <div class="card">
      <div class="card-header"><div><h3 class="card-title">System Audit Log (Latest 100 Events)</h3></div></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Time</th><th>User & Role</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead>
          <tbody>
            ${logs.map((l) => `
              <tr>
                <td class="tabular" style="font-size:12px;">${esc(fmtTs(l.created_at))}</td>
                <td><strong>${esc(l.user_name)}</strong><br><span style="font-size:11px;color:#64748B;">${esc(l.role_name)}</span></td>
                <td>${esc(l.action)}</td>
                <td><code>${esc(l.entity_type)}${l.entity_id ? ` #${esc(l.entity_id)}` : ""}</code></td>
                <td style="font-size:12px;color:#475569;">${esc(l.details)}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  document.querySelectorAll(".csv-exp-btn").forEach((btn) => {
    btn.onclick = () => downloadCsv(btn.dataset.type);
  });
  document.getElementById("rep-print-btn").onclick = () => window.print();
}
