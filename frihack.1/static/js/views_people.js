import { api } from "./api.js";
import { esc, fmtMoney, fmtTs, openModal, showToast, statusBadge } from "./components.js";

export async function renderCustomers(container, state) {
  const canWrite = state.hasPerm("customers:write");
  let search = "";
  let statusFilter = "";

  const load = async () => {
    const qs = new URLSearchParams({ search, status_filter: statusFilter });
    const { customers, interactions } = await api.get(`/api/customers?${qs}`);
    const overdue = customers.filter((c) => c.is_followup_overdue);
    const dueSoon = customers.filter((c) => c.is_followup_due_soon);

    container.innerHTML = `
      <div class="kpi-grid mb-16">
        <div class="kpi-card"><span class="kpi-label">Total Customers</span><span class="kpi-value">${customers.length}</span><span class="kpi-meta">Active accounts & leads</span></div>
        <div class="kpi-card"><span class="kpi-label">Active Leads / Prospects</span><span class="kpi-value">${customers.filter((c) => ["lead", "prospect"].includes(c.status)).length}</span><span class="kpi-meta">Pipeline opportunities</span></div>
        <div class="kpi-card" style="border-left:4px solid ${overdue.length ? "#EF4444" : "#10B981"};"><span class="kpi-label">Overdue Follow-Ups</span><span class="kpi-value">${overdue.length}</span><span class="kpi-meta">${dueSoon.length} due today</span></div>
        <div class="kpi-card"><span class="kpi-label">Cumulative Customer Spend</span><span class="kpi-value">${fmtMoney(customers.reduce((s, c) => s + Number(c.total_spent || 0), 0))}</span><span class="kpi-meta">Recorded sales volume</span></div>
      </div>

      ${overdue.length || dueSoon.length ? `
        <div class="banner banner-warn">
          <div>
            <strong>Pending & Overdue Follow-Up Reminders (${overdue.length + dueSoon.length})</strong>
            <div style="font-size:12.5px;margin-top:4px;">
              ${[...overdue, ...dueSoon].map((c) => `${esc(c.customer_code)} ${esc(c.name)} (Scheduled: ${esc(c.next_follow_up_at)} — ${esc(c.follow_up_notes)})`).join(" • ")}
            </div>
          </div>
        </div>
      ` : ""}

      <div class="card mb-16">
        <div class="card-header">
          <div><h3 class="card-title">Customer Relationship Management (CRM)</h3><div class="card-subtitle">Track customers, leads, enquiries, purchases, and follow-up schedules</div></div>
          ${canWrite ? `<button class="btn btn-primary btn-sm" id="add-cust-btn">+ Register Customer</button>` : ""}
        </div>

        <div class="flex-row mb-16">
          <input id="crm-search" value="${esc(search)}" placeholder="Search customer, code, company..." style="max-width:260px;" />
          <select id="crm-status" style="max-width:170px;">
            <option value="">All Statuses</option>
            ${["active", "lead", "prospect", "inactive"].map((s) => `<option value="${s}" ${statusFilter === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
          <button class="btn btn-outline btn-sm" id="crm-filter-btn">Filter</button>
        </div>

        <div class="table-wrap">
          <table>
            <thead><tr><th>ID</th><th>Customer & Company</th><th>Contact</th><th>Status / Stage</th><th>Total Spent</th><th>Next Follow-Up</th><th>Actions</th></tr></thead>
            <tbody>
              ${customers.map((c) => `
                <tr>
                  <td><strong>${esc(c.customer_code)}</strong></td>
                  <td><strong>${esc(c.name)}</strong><br><span style="font-size:11.5px;color:#64748B;">${esc(c.company || "Individual")}</span></td>
                  <td style="font-size:12px;">${esc(c.email)}<br>${esc(c.phone)}</td>
                  <td>${statusBadge(c.status)} ${statusBadge(c.lead_stage)}</td>
                  <td class="tabular"><strong>${fmtMoney(c.total_spent)}</strong><br><span style="font-size:11px;color:#64748B;">${c.orders_count} order(s)</span></td>
                  <td>
                    ${c.next_follow_up_at ? `<span class="badge ${c.is_followup_overdue ? "badge-danger" : c.is_followup_due_soon ? "badge-warning" : "badge-info"}">${esc(c.next_follow_up_at)}</span><div style="font-size:11px;color:#64748B;margin-top:2px;">${esc(c.follow_up_notes)}</div>` : `<span style="color:#94A3B8;">None scheduled</span>`}
                  </td>
                  <td class="flex-row">
                    <button class="btn btn-outline btn-sm cust-view-btn" data-id="${c.id}">Activity</button>
                    ${canWrite ? `<button class="btn btn-primary btn-sm cust-log-btn" data-id="${c.id}" data-name="${esc(c.name)}">+ Log / Follow-Up</button>` : ""}
                  </td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><div><h3 class="card-title">Recent Customer Enquiries & Interactions</h3></div></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Customer</th><th>Type</th><th>Summary</th><th>Follow-Up</th><th>Owner</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>
              ${interactions.map((i) => `
                <tr>
                  <td><strong>${esc(i.customer_code)}</strong> — ${esc(i.customer_name)}</td>
                  <td>${statusBadge(i.interaction_type)}</td>
                  <td>${esc(i.summary)}</td>
                  <td class="tabular">${esc(i.follow_up_date || "—")}</td>
                  <td>${esc(i.user_name)}</td>
                  <td>${i.completed ? '<span class="badge badge-success">Completed</span>' : '<span class="badge badge-warning">Open</span>'}</td>
                  <td>${!i.completed && canWrite ? `<button class="btn btn-outline btn-sm complete-int-btn" data-id="${i.id}">Mark Done</button>` : "—"}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    `;

    document.getElementById("crm-filter-btn").onclick = () => {
      search = document.getElementById("crm-search").value;
      statusFilter = document.getElementById("crm-status").value;
      load();
    };

    if (canWrite) {
      document.getElementById("add-cust-btn").onclick = () => {
        openModal("Register Customer / Lead", `
          <form id="cust-form">
            <div class="form-grid">
              <div><label>Customer Name</label><input name="name" required /></div>
              <div><label>Company</label><input name="company" /></div>
              <div><label>Email</label><input name="email" type="email" /></div>
              <div><label>Phone</label><input name="phone" required /></div>
              <div><label>Status</label>
                <select name="status"><option value="active">Active</option><option value="lead">Lead</option><option value="prospect">Prospect</option></select>
              </div>
              <div><label>Lead Stage</label>
                <select name="lead_stage"><option value="new">New</option><option value="contacted">Contacted</option><option value="qualified">Qualified</option><option value="proposal">Proposal</option><option value="won">Won</option></select>
              </div>
              <div><label>Next Follow-Up Date</label><input name="next_follow_up_at" type="date" /></div>
              <div><label>Address</label><input name="address" /></div>
            </div>
            <div class="mt-16"><label>Follow-Up Notes</label><input name="follow_up_notes" placeholder="Initial outreach / quote follow-up" /></div>
            <button type="submit" class="btn btn-primary mt-16">Save Customer</button>
          </form>
        `, (close) => {
          document.getElementById("cust-form").onsubmit = async (e) => {
            e.preventDefault();
            try {
              await api.post("/api/customers", Object.fromEntries(new FormData(e.target).entries()));
              showToast("Customer registered.");
              close();
              load();
            } catch (err) {
              showToast(err.message, true);
            }
          };
        });
      };

      document.querySelectorAll(".cust-log-btn").forEach((btn) => {
        btn.onclick = () => {
          openModal(`Log Interaction — ${btn.dataset.name}`, `
            <form id="int-form">
              <div class="form-grid">
                <div><label>Interaction Type</label>
                  <select name="interaction_type">
                    <option value="enquiry">Customer Enquiry</option>
                    <option value="follow_up">Follow-Up Call</option>
                    <option value="email">Email</option>
                    <option value="meeting">Meeting</option>
                  </select>
                </div>
                <div><label>Next Follow-Up Date (optional)</label><input name="follow_up_date" type="date" /></div>
              </div>
              <div class="mt-16"><label>Summary</label><textarea name="summary" rows="2" required placeholder="Discussed quote or logged enquiry..."></textarea></div>
              <div class="mt-16"><label>Outcome</label><input name="outcome" placeholder="e.g. Quote sent" /></div>
              <div class="mt-16" style="display:flex;gap:16px;">
                <label style="display:flex;align-items:center;gap:6px;margin:0;"><input type="checkbox" name="completed" checked style="width:auto;" /> Mark interaction completed</label>
                <label style="display:flex;align-items:center;gap:6px;margin:0;"><input type="checkbox" name="clear_customer_followup" style="width:auto;" /> Clear overdue reminder</label>
              </div>
              <button type="submit" class="btn btn-primary mt-16">Save Interaction</button>
            </form>
          `, (close) => {
            document.getElementById("int-form").onsubmit = async (e) => {
              e.preventDefault();
              const f = e.target;
              try {
                await api.post(`/api/customers/${btn.dataset.id}/interactions`, {
                  interaction_type: f.interaction_type.value,
                  summary: f.summary.value,
                  outcome: f.outcome.value,
                  follow_up_date: f.follow_up_date.value,
                  completed: f.completed.checked,
                  clear_customer_followup: f.clear_customer_followup.checked,
                });
                showToast("Interaction logged.");
                close();
                load();
              } catch (err) {
                showToast(err.message, true);
              }
            };
          });
        };
      });

      document.querySelectorAll(".complete-int-btn").forEach((btn) => {
        btn.onclick = async () => {
          try {
            await api.post(`/api/interactions/${btn.dataset.id}/complete`, {});
            showToast("Enquiry marked completed.");
            load();
          } catch (err) {
            showToast(err.message, true);
          }
        };
      });
    }

    document.querySelectorAll(".cust-view-btn").forEach((btn) => {
      btn.onclick = async () => {
        const detail = await api.get(`/api/customers/${btn.dataset.id}`);
        const c = detail.customer;
        openModal(`${c.customer_code} — ${c.name}`, `
          <div style="margin-bottom:14px;font-size:13px;">
            <strong>Company:</strong> ${esc(c.company || "N/A")} • <strong>Phone:</strong> ${esc(c.phone)} • <strong>Email:</strong> ${esc(c.email)}
          </div>
          <h4 style="margin:10px 0 6px;">Purchase History (${detail.purchases.length})</h4>
          <div class="table-wrap mb-16">
            <table>
              <thead><tr><th>Invoice</th><th>Total</th><th>Method</th><th>Date</th></tr></thead>
              <tbody>
                ${detail.purchases.length ? detail.purchases.map((p) => `<tr><td>${esc(p.invoice_number)}</td><td class="tabular">${fmtMoney(p.total_amount)}</td><td>${esc(p.payment_method)}</td><td>${esc(fmtTs(p.created_at))}</td></tr>`).join("") : `<tr><td colspan="4" style="color:#64748B;">No purchases yet</td></tr>`}
              </tbody>
            </table>
          </div>
          <h4 style="margin:10px 0 6px;">Interaction Log (${detail.interactions.length})</h4>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Type</th><th>Summary</th><th>By</th><th>Date</th></tr></thead>
              <tbody>
                ${detail.interactions.length ? detail.interactions.map((i) => `<tr><td>${statusBadge(i.interaction_type)}</td><td>${esc(i.summary)}</td><td>${esc(i.user_name)}</td><td>${esc(fmtTs(i.created_at))}</td></tr>`).join("") : `<tr><td colspan="4" style="color:#64748B;">No interactions yet</td></tr>`}
              </tbody>
            </table>
          </div>
        `);
      };
    });
  };
  await load();
}

export async function renderEmployees(container, state) {
  const canWrite = state.hasPerm("employees:write");
  const { employees, devices } = await api.get("/api/employees");

  container.innerHTML = `
    <div class="banner banner-sim">
      <div>
        <strong>Biometric Privacy & Security Compliance Active</strong>
        <div style="font-size:12.5px;">Raw fingerprint and facial templates are never exposed to the dashboard. Only enrollment status and authorized terminal bindings are displayed.</div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div><h3 class="card-title">Employee Registry (${employees.length})</h3><div class="card-subtitle">Authorized roles, departments, and biometric device assignments</div></div>
        ${canWrite ? `<button class="btn btn-primary btn-sm" id="add-emp-btn">+ Register Employee</button>` : ""}
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Employee ID</th><th>Name</th><th>Department & Role</th><th>Contact</th><th>Authorized Device</th><th>Biometrics</th><th>Status</th></tr></thead>
          <tbody>
            ${employees.map((e) => `
              <tr>
                <td><strong>${esc(e.employee_code)}</strong></td>
                <td><strong>${esc(e.full_name)}</strong><br><span style="font-size:11.5px;color:#64748B;">${esc(e.designation)}</span></td>
                <td>${esc(e.department)}<br><span class="badge badge-teal">${esc(e.assigned_role)}</span></td>
                <td style="font-size:12px;">${esc(e.email)}<br>${esc(e.phone)}</td>
                <td><strong>${esc(e.device_code || "Unassigned")}</strong><br><span style="font-size:11px;color:#64748B;">${esc(e.device_name || "")}</span></td>
                <td>
                  <span class="badge ${e.fingerprint_enrolled ? "badge-success" : "badge-danger"}">FP ${e.fingerprint_enrolled ? "Enrolled" : "Missing"}</span>
                  <span class="badge ${e.face_enrolled ? "badge-success" : "badge-danger"}">Face ${e.face_enrolled ? "Enrolled" : "Missing"}</span>
                </td>
                <td>${statusBadge(e.employment_status)}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  if (canWrite) {
    document.getElementById("add-emp-btn").onclick = () => {
      openModal("Register Employee & Biometric Authorization", `
        <form id="emp-form">
          <div class="form-grid">
            <div><label>Full Name</label><input name="full_name" required /></div>
            <div><label>Department</label><input name="department" required placeholder="Assembly / Logistics" /></div>
            <div><label>Designation</label><input name="designation" required placeholder="Systems Technician" /></div>
            <div><label>Assigned Role</label>
              <select name="assigned_role">
                <option>Staff</option><option>Manager</option><option>Inventory Manager</option><option>Billing Operator</option><option>Delivery Manager</option><option>Administrator</option>
              </select>
            </div>
            <div><label>Email</label><input name="email" type="email" required /></div>
            <div><label>Phone</label><input name="phone" required /></div>
            <div><label>Authorized Attendance Device</label>
              <select name="authorized_device_id">
                ${devices.map((d) => `<option value="${d.id}">${esc(d.device_code)} — ${esc(d.name)}</option>`).join("")}
              </select>
            </div>
          </div>
          <div class="mt-16" style="display:flex;gap:16px;">
            <label style="display:flex;align-items:center;gap:6px;margin:0;"><input type="checkbox" name="fingerprint_enrolled" checked style="width:auto;" /> Fingerprint Enrolled on Device</label>
            <label style="display:flex;align-items:center;gap:6px;margin:0;"><input type="checkbox" name="face_enrolled" checked style="width:auto;" /> Face Template Enrolled on Device</label>
          </div>
          <button type="submit" class="btn btn-primary mt-16">Register Employee</button>
        </form>
      `, (close) => {
        document.getElementById("emp-form").onsubmit = async (e) => {
          e.preventDefault();
          const f = e.target;
          try {
            await api.post("/api/employees", {
              full_name: f.full_name.value,
              department: f.department.value,
              designation: f.designation.value,
              assigned_role: f.assigned_role.value,
              email: f.email.value,
              phone: f.phone.value,
              authorized_device_id: Number(f.authorized_device_id.value),
              fingerprint_enrolled: f.fingerprint_enrolled.checked,
              face_enrolled: f.face_enrolled.checked,
            });
            showToast("Employee registered with authorized biometric device.");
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

export async function renderAttendance(container, state) {
  let period = "daily";
  let selectedEmpId = null;
  let bioState = { fp: false, face: false, token: "", action: "check_in", lastResult: null };
  const canApprove = state.hasPerm("attendance:approve");

  const load = async () => {
    const data = await api.get(`/api/attendance?period=${period}`);
    const s = data.summary;
    const emps = data.employees;
    if (!selectedEmpId && emps.length) {
      const empNotIn = emps.find((e) => data.absent_employees.some((a) => a.id === e.id));
      selectedEmpId = (empNotIn || emps[0]).id;
    }
    const selEmp = emps.find((e) => e.id === Number(selectedEmpId)) || emps[0];
    const devices = data.devices;

    container.innerHTML = `
      <div class="banner banner-sim">
        <div>
          <strong>SIMULATED BIOMETRIC HARDWARE MODE (Demo) — Dual Verification Enforced</strong>
          <div style="font-size:12.5px;margin-top:2px;">
            Physical scanners are simulated for demonstration; server-side cryptographic verification strictly blocks check-in or check-out unless <strong>both Fingerprint and Face verification</strong> succeed on the employee's authorized device.
          </div>
        </div>
        <span class="badge badge-info">Hardware API: /api/biometric/device-event</span>
      </div>

      <div class="kpi-grid-6 mb-16">
        <div class="kpi-card"><span class="kpi-label">Active Staff</span><span class="kpi-value">${s.total_active}</span></div>
        <div class="kpi-card"><span class="kpi-label">Present Today</span><span class="kpi-value" style="color:#0D9488;">${s.present}</span></div>
        <div class="kpi-card"><span class="kpi-label">Absent Today</span><span class="kpi-value" style="color:#EF4444;">${s.absent}</span></div>
        <div class="kpi-card"><span class="kpi-label">Late Arrivals</span><span class="kpi-value" style="color:#F59E0B;">${s.late}</span></div>
        <div class="kpi-card"><span class="kpi-label">Missing Check-Outs</span><span class="kpi-value" style="color:#EF4444;">${s.missing_checkouts}</span></div>
        <div class="kpi-card"><span class="kpi-label">Pending Emergencies</span><span class="kpi-value" style="color:#6366F1;">${s.pending_emergencies}</span></div>
      </div>

      <div class="grid-2 mb-16">
        <div class="card">
          <div class="card-header">
            <div><h3 class="card-title">Biometric Verification Terminal (Simulated)</h3><div class="card-subtitle">Complete Step 1 (Fingerprint) & Step 2 (Face) to unlock Check-In / Check-Out</div></div>
            <button class="btn btn-warning btn-sm" id="emerg-req-btn">Emergency Exit Request</button>
          </div>

          <div class="form-grid mb-16">
            <div>
              <label>Employee</label>
              <select id="bio-emp-sel">
                ${emps.map((e) => `<option value="${e.id}" ${e.id === Number(selectedEmpId) ? "selected" : ""}>${esc(e.employee_code)} — ${esc(e.full_name)}</option>`).join("")}
              </select>
            </div>
            <div>
              <label>Authorized Attendance Device</label>
              <select id="bio-dev-sel">
                ${devices.map((d) => `<option value="${d.id}" ${selEmp && selEmp.authorized_device_id === d.id ? "selected" : ""}>${esc(d.device_code)} — ${esc(d.name)}</option>`).join("")}
              </select>
            </div>
          </div>

          <div class="flex-row mb-16">
            <label style="margin:0;">Action:</label>
            <button type="button" class="btn btn-sm ${bioState.action === "check_in" ? "btn-navy" : "btn-outline"}" id="act-ci-btn">Check-In Workflow</button>
            <button type="button" class="btn btn-sm ${bioState.action === "check_out" ? "btn-navy" : "btn-outline"}" id="act-co-btn">Check-Out Workflow</button>
          </div>

          <div class="bio-steps">
            <div class="bio-pad ${bioState.fp ? "verified" : ""}">
              <div class="bio-icon-circle">FP</div>
              <strong>1. Fingerprint Verification</strong>
              <div style="font-size:12px;color:#64748B;margin:4px 0 10px;">${bioState.fp ? "Simulated Fingerprint Matched" : "Awaiting scanner touch"}</div>
              <button type="button" class="btn btn-sm ${bioState.fp ? "btn-outline" : "btn-primary"}" id="verify-fp-btn">
                ${bioState.fp ? "✓ Verified" : "Scan Fingerprint (Sim)"}
              </button>
            </div>

            <div class="bio-pad ${bioState.face ? "verified" : ""}">
              <div class="bio-icon-circle">ID</div>
              <strong>2. Face Verification</strong>
              <div style="font-size:12px;color:#64748B;margin:4px 0 10px;">${bioState.face ? "Simulated Face Liveness Matched" : "Requires fingerprint first"}</div>
              <button type="button" class="btn btn-sm ${bioState.face ? "btn-outline" : "btn-primary"}" id="verify-face-btn" ${!bioState.fp ? "disabled" : ""}>
                ${bioState.face ? "✓ Verified" : "Verify Face (Sim)"}
              </button>
            </div>
          </div>

          <div class="flex-between" style="margin-top:12px;">
            <span style="font-size:12px;color:${bioState.token ? "#047857" : "#B91C1C"};font-weight:600;">
              ${bioState.token ? "✓ Dual biometric identity confirmed — ready to record." : "Blocked until both fingerprint & face verification complete."}
            </span>
            <button class="btn btn-primary" id="submit-bio-att-btn" ${!bioState.token ? "disabled" : ""}>
              ${bioState.action === "check_in" ? "Confirm Verified Check-In" : "Confirm Verified Check-Out"}
            </button>
          </div>

          ${bioState.lastResult ? `
            <div class="banner" style="background:#ECFDF5;border-color:#A7F3D0;color:#065F46;margin-top:14px;margin-bottom:0;">
              <div><strong>${esc(bioState.lastResult.title)}</strong><div style="font-size:12.5px;">${esc(bioState.lastResult.detail)}</div></div>
            </div>
          ` : ""}
        </div>

        <div class="card">
          <div class="card-header">
            <div><h3 class="card-title">Emergency Exit & Exception Approvals</h3><div class="card-subtitle">Controlled audit trail — never silently bypasses biometric rules</div></div>
          </div>
          <div class="table-wrap" style="max-height:360px;overflow-y:auto;">
            <table>
              <thead><tr><th>Employee</th><th>Reason</th><th>Status</th><th>Audit / Action</th></tr></thead>
              <tbody>
                ${data.exceptions.length ? data.exceptions.map((ex) => `
                  <tr>
                    <td><strong>${esc(ex.employee_code)}</strong><br>${esc(ex.full_name)}</td>
                    <td style="font-size:12px;">${esc(ex.reason)}<br><span style="color:#64748B;">Req: ${esc(fmtTs(ex.requested_at))}</span></td>
                    <td>${statusBadge(ex.status)}</td>
                    <td>
                      ${ex.status === "pending" && canApprove ? `
                        <div class="flex-row">
                          <button class="btn btn-primary btn-sm rev-exc-btn" data-id="${ex.id}" data-dec="approved">Approve</button>
                          <button class="btn btn-danger btn-sm rev-exc-btn" data-id="${ex.id}" data-dec="rejected">Reject</button>
                        </div>
                      ` : `<div style="font-size:11.5px;color:#475569;">${ex.reviewed_by_name ? `By ${esc(ex.reviewed_by_name)}<br>${esc(fmtTs(ex.reviewed_at))}` : "Awaiting manager"}</div>`}
                    </td>
                  </tr>
                `).join("") : `<tr><td colspan="4" style="color:#64748B;">No emergency exit requests recorded.</td></tr>`}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div><h3 class="card-title">Attendance Dashboard & Reports</h3><div class="card-subtitle">Present, absent, late arrivals, early departures & missing check-outs</div></div>
          <div class="flex-row">
            ${["daily", "weekly", "monthly"].map((p) => `<button class="btn btn-sm ${period === p ? "btn-navy" : "btn-outline"} att-period-btn" data-p="${p}">${p[0].toUpperCase() + p.slice(1)}</button>`).join("")}
          </div>
        </div>

        ${data.missing_checkouts.length ? `
          <div class="banner banner-danger">
            <div><strong>Missing Check-Outs Detected (${data.missing_checkouts.length}):</strong> ${data.missing_checkouts.map((m) => `${esc(m.full_name)} (${esc(m.attendance_date)} in at ${esc(m.check_in_time)})`).join(", ")}</div>
          </div>
        ` : ""}

        <div class="table-wrap">
          <table>
            <thead><tr><th>Employee</th><th>Department</th><th>Date</th><th>Check-In</th><th>Check-Out</th><th>Hours</th><th>Status</th><th>Verification</th></tr></thead>
            <tbody>
              ${data.history.map((r) => `
                <tr>
                  <td><strong>${esc(r.employee_code)}</strong> — ${esc(r.full_name)}</td>
                  <td>${esc(r.department)}</td>
                  <td class="tabular">${esc(r.attendance_date)}</td>
                  <td class="tabular">${esc(r.check_in_time || "—")}</td>
                  <td class="tabular">${esc(r.check_out_time || "Missing")}</td>
                  <td class="tabular"><strong>${Number(r.working_hours || 0).toFixed(2)}h</strong></td>
                  <td>${statusBadge(r.status)}</td>
                  <td><span class="badge badge-neutral">${esc(r.verification_mode)}</span></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    `;

    document.getElementById("bio-emp-sel").onchange = (e) => {
      selectedEmpId = Number(e.target.value);
      bioState = { ...bioState, fp: false, face: false, token: "" };
      load();
    };
    document.getElementById("act-ci-btn").onclick = () => {
      bioState = { ...bioState, action: "check_in", fp: false, face: false, token: "" };
      load();
    };
    document.getElementById("act-co-btn").onclick = () => {
      bioState = { ...bioState, action: "check_out", fp: false, face: false, token: "" };
      load();
    };
    document.getElementById("verify-fp-btn").onclick = () => {
      bioState.fp = true;
      load();
    };
    document.getElementById("verify-face-btn").onclick = async () => {
      const empId = Number(document.getElementById("bio-emp-sel").value);
      const devId = Number(document.getElementById("bio-dev-sel").value);
      try {
        const res = await api.post("/api/attendance/biometric-verify", {
          employee_id: empId,
          device_id: devId,
          action: bioState.action,
          fingerprint_verified: true,
          face_verified: true,
          simulation_mode: true,
        });
        bioState.face = true;
        bioState.token = res.biometric_token;
        showToast("Simulated fingerprint & face verified.");
        load();
      } catch (err) {
        bioState.fp = false;
        bioState.face = false;
        bioState.token = "";
        showToast(err.message, true);
        load();
      }
    };

    document.getElementById("submit-bio-att-btn").onclick = async () => {
      const empId = Number(document.getElementById("bio-emp-sel").value);
      try {
        if (bioState.action === "check_in") {
          const res = await api.post("/api/attendance/check-in", { employee_id: empId, biometric_token: bioState.token });
          bioState.lastResult = { title: `Check-In Recorded: ${res.employee_name}`, detail: `Verified check-in at ${res.check_in_time}` };
          showToast(`${res.employee_name} checked in at ${res.check_in_time}`);
        } else {
          const res = await api.post("/api/attendance/check-out", { employee_id: empId, biometric_token: bioState.token });
          bioState.lastResult = { title: `Check-Out Recorded: ${res.employee_name}`, detail: `Verified check-out at ${res.check_out_time} (${res.working_hours} hrs)` };
          showToast(`${res.employee_name} checked out (${res.working_hours} hrs)`);
        }
        bioState.fp = false;
        bioState.face = false;
        bioState.token = "";
        load();
      } catch (err) {
        showToast(err.message, true);
      }
    };

    document.getElementById("emerg-req-btn").onclick = () => {
      openModal("Submit Controlled Emergency Exit Request", `
        <form id="emerg-form">
          <div class="mb-16">
            <label>Employee</label>
            <select name="employee_id" required>
              ${emps.map((e) => `<option value="${e.id}" ${e.id === Number(selectedEmpId) ? "selected" : ""}>${esc(e.employee_code)} — ${esc(e.full_name)}</option>`).join("")}
            </select>
          </div>
          <div class="mb-16">
            <label>Emergency Reason (Required for Audit Trail)</label>
            <textarea name="reason" rows="3" required minlength="5" placeholder="Describe medical or family emergency..."></textarea>
          </div>
          <button type="submit" class="btn btn-warning">Submit to Manager for Approval</button>
        </form>
      `, (close) => {
        document.getElementById("emerg-form").onsubmit = async (e) => {
          e.preventDefault();
          const f = e.target;
          try {
            await api.post("/api/attendance/emergency-exit", {
              employee_id: Number(f.employee_id.value),
              reason: f.reason.value,
            });
            showToast("Emergency exit request sent to Manager.");
            close();
            load();
          } catch (err) {
            showToast(err.message, true);
          }
        };
      });
    };

    document.querySelectorAll(".rev-exc-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api.post(`/api/attendance/exceptions/${btn.dataset.id}/review`, {
            decision: btn.dataset.dec,
            manager_notes: `Reviewed via Attendance Console (${btn.dataset.dec})`,
          });
          showToast(`Emergency exit ${btn.dataset.dec}.`);
          load();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    });

    document.querySelectorAll(".att-period-btn").forEach((btn) => {
      btn.onclick = () => {
        period = btn.dataset.p;
        load();
      };
    });
  };
  await load();
}
