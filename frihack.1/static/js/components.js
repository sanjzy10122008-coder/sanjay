export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export function fmtMoney(val, currency = "USD") {
  const n = Number(val || 0);
  const sym = currency === "EUR" ? "€" : currency === "GBP" ? "£" : currency === "INR" ? "₹" : "$";
  return `${sym}${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function fmtTs(iso) {
  if (!iso) return "—";
  return String(iso).replace("T", " ").slice(0, 19);
}

export function priorityBadge(p) {
  const map = {
    critical: "badge-danger",
    high: "badge-warning",
    medium: "badge-info",
    low: "badge-neutral",
  };
  return `<span class="badge ${map[p] || "badge-neutral"}">${esc((p || "medium").toUpperCase())}</span>`;
}

export function statusBadge(st) {
  const s = String(st || "").toLowerCase();
  if (["active", "paid", "received", "delivered", "approved", "present", "online", "won"].includes(s)) {
    return `<span class="badge badge-success">${esc(st)}</span>`;
  }
  if (["delayed", "critical", "absent", "rejected", "disabled", "offline", "lost"].includes(s)) {
    return `<span class="badge badge-danger">${esc(st)}</span>`;
  }
  if (["late", "pending", "early_departure", "partially_received", "order placed", "processing", "lead"].includes(s)) {
    return `<span class="badge badge-warning">${esc(st)}</span>`;
  }
  if (["dispatched", "in transit", "out for delivery", "ordered", "prospect", "qualified", "proposal"].includes(s)) {
    return `<span class="badge badge-info">${esc(st)}</span>`;
  }
  if (s === "emergency_exit") {
    return `<span class="badge badge-teal">Emergency Exit</span>`;
  }
  return `<span class="badge badge-neutral">${esc(st)}</span>`;
}

export function showToast(msg, isError = false) {
  const root = document.getElementById("toast-root");
  if (!root) return;
  const el = document.createElement("div");
  el.className = `toast${isError ? " error" : ""}`;
  el.textContent = msg;
  root.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 4200);
}

export function openModal(title, bodyHtml, onMount) {
  const root = document.getElementById("modal-root");
  root.innerHTML = `
    <div class="modal-backdrop" id="modal-backdrop">
      <div class="modal-box" role="dialog" aria-modal="true">
        <div class="card-header" style="margin-bottom:14px;border-bottom:1px solid #E2E8F0;padding-bottom:10px;">
          <h3 class="card-title">${esc(title)}</h3>
          <button type="button" class="btn btn-ghost btn-sm" id="modal-close-btn">✕</button>
        </div>
        <div id="modal-body">${bodyHtml}</div>
      </div>
    </div>
  `;
  const close = () => { root.innerHTML = ""; };
  document.getElementById("modal-close-btn").onclick = close;
  document.getElementById("modal-backdrop").onclick = (e) => {
    if (e.target.id === "modal-backdrop") close();
  };
  if (onMount) onMount(close);
  return close;
}

export function openInvoiceModal(invoice, items, business) {
  const bizName = (business && business.name) || "INDUSTRYX Enterprise";
  const html = `
    <div id="printable-invoice" style="padding:8px;">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;border-bottom:2px solid #0B1F3A;padding-bottom:14px;margin-bottom:14px;">
        <div>
          <h2 style="margin:0;color:#0B1F3A;">${esc(bizName)}</h2>
          <div style="font-size:12px;color:#64748B;">${esc((business && business.location) || "")}</div>
          <div style="font-size:12px;color:#64748B;">Reg: ${esc((business && business.registration_number) || "N/A")} | Tax ID: ${esc((business && business.tax_id) || "N/A")}</div>
        </div>
        <div style="text-align:right;">
          <div style="font-size:18px;font-weight:800;color:#0D9488;">INVOICE</div>
          <div class="tabular" style="font-weight:700;">${esc(invoice.invoice_number)}</div>
          <div style="font-size:12px;color:#64748B;">Issued: ${esc(fmtTs(invoice.issued_at))}</div>
        </div>
      </div>
      <div style="display:flex;justify-content:space-between;margin-bottom:14px;font-size:13px;">
        <div><strong>Bill To:</strong> ${esc(invoice.customer_name)}</div>
        <div><strong>Payment:</strong> ${esc(invoice.payment_method)} (${esc(invoice.payment_status)})</div>
      </div>
      <div class="table-wrap" style="margin-bottom:14px;">
        <table>
          <thead><tr><th>SKU</th><th>Product</th><th>Qty</th><th>Unit Price</th><th>Line Total</th></tr></thead>
          <tbody>
            ${items.map((it) => `
              <tr>
                <td>${esc(it.sku)}</td>
                <td>${esc(it.product_name)}</td>
                <td class="tabular">${it.quantity}</td>
                <td class="tabular">${fmtMoney(it.unit_price)}</td>
                <td class="tabular"><strong>${fmtMoney(it.line_total)}</strong></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
      <div style="display:flex;justify-content:flex-end;">
        <div style="width:240px;font-size:13px;">
          <div style="display:flex;justify-content:space-between;padding:3px 0;"><span>Subtotal:</span><span class="tabular">${fmtMoney(invoice.subtotal)}</span></div>
          <div style="display:flex;justify-content:space-between;padding:3px 0;"><span>Discount:</span><span class="tabular">-${fmtMoney(invoice.discount_amount)}</span></div>
          <div style="display:flex;justify-content:space-between;padding:3px 0;"><span>Tax:</span><span class="tabular">${fmtMoney(invoice.tax_amount)}</span></div>
          <div style="display:flex;justify-content:space-between;padding:6px 0;border-top:2px solid #0B1F3A;font-size:15px;font-weight:800;color:#0B1F3A;">
            <span>Total:</span><span class="tabular">${fmtMoney(invoice.total_amount)}</span>
          </div>
        </div>
      </div>
      <div style="margin-top:16px;font-size:11.5px;color:#64748B;">Issued by: ${esc(invoice.issued_by_name)} • Powered by INDUSTRYX</div>
    </div>
    <div class="flex-row no-print" style="justify-content:flex-end;margin-top:14px;">
      <button class="btn btn-outline" id="print-inv-btn">Print / Save PDF</button>
    </div>
  `;
  openModal(`Invoice ${invoice.invoice_number}`, html, () => {
    document.getElementById("print-inv-btn").onclick = () => window.print();
  });
}

export function iconSvg(name) {
  const icons = {
    overview: '<path d="M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z"/>',
    business: '<path d="M12 7V3H2v18h20V7H12zM6 19H4v-2h2v2zm0-4H4v-2h2v2zm0-4H4V9h2v2zm0-4H4V5h2v2zm4 12H8v-2h2v2zm0-4H8v-2h2v2zm0-4H8V9h2v2zm0-4H8V5h2v2zm10 12h-8v-2h2v-2h-2v-2h2v-2h-2V9h8v10z"/>',
    inventory: '<path d="M20 2H4c-1 0-2 .9-2 2v3.01c0 .72.43 1.34 1 1.69V20c0 1.1 1.1 2 2 2h14c.9 0 2-.9 2-2V8.7c.57-.35 1-.97 1-1.69V4c0-1.1-1-2-2-2zm-5 12H9v-2h6v2zm5-7H4V4h16v3z"/>',
    purchases: '<path d="M7 18c-1.1 0-1.99.9-1.99 2S5.9 22 7 22s2-.9 2-2-.9-2-2-2zM1 2v2h2l3.6 7.59-1.35 2.45c-.16.28-.25.61-.25.96 0 1.1.9 2 2 2h12v-2H7.42c-.14 0-.25-.11-.25-.25l.03-.12.9-1.63h7.45c.75 0 1.41-.41 1.75-1.03l3.58-6.49c.08-.14.12-.31.12-.48 0-.55-.45-1-1-1H5.21l-.94-2H1zm16 16c-1.1 0-1.99.9-1.99 2s.89 2 1.99 2 2-.9 2-2-.9-2-2-2z"/>',
    sales: '<path d="M19 3H5c-1.11 0-2 .9-2 2v14c0 1.1.89 2 2 2h14c1.11 0 2-.9 2-2V5c0-1.1-.89-2-2-2zm-2 10h-4v4h-2v-4H7v-2h4V7h2v4h4v2z"/>',
    customers: '<path d="M16 11c1.66 0 2.99-1.34 2.99-3S17.66 5 16 5c-1.66 0-3 1.34-3 3s1.34 3 3 3zm-8 0c1.66 0 2.99-1.34 2.99-3S9.66 5 8 5C6.34 5 5 6.34 5 8s1.34 3 3 3zm0 2c-2.33 0-7 1.17-7 3.5V19h14v-2.5c0-2.33-4.67-3.5-7-3.5z"/>',
    employees: '<path d="M12 12c2.21 0 4-1.79 4-4s-1.79-4-4-4-4 1.79-4 4 1.79 4 4 4zm0 2c-2.67 0-8 1.34-8 4v2h16v-2c0-2.66-5.33-4-8-4z"/>',
    attendance: '<path d="M17.81 4.47c-.08 0-.16-.02-.23-.06C15.66 3.42 14 3 12.01 3c-1.98 0-3.86.47-5.57 1.41-.24.13-.54.04-.68-.2-.13-.24-.04-.55.2-.68C7.82 2.52 9.86 2 12.01 2c2.13 0 3.99.47 6.03 1.52.25.13.34.43.21.67-.09.18-.26.28-.44.28zM3.5 9.72c-.1 0-.2-.03-.29-.09-.23-.16-.28-.47-.12-.7.99-1.4 2.25-2.5 3.75-3.27C9.98 4.04 14 4.03 17.15 5.65c1.5.77 2.76 1.86 3.75 3.25.16.22.11.54-.12.7-.23.16-.54.11-.7-.12-.9-1.26-2.04-2.25-3.39-2.94-2.87-1.47-6.54-1.47-9.4.01-1.36.7-2.5 1.7-3.4 2.96-.08.14-.23.21-.39.21zm6.25 12.07c-.13 0-.26-.05-.35-.15-.87-.87-1.34-1.43-2.01-2.64-.69-1.23-1.05-2.73-1.05-4.34 0-2.97 2.54-5.39 5.66-5.39s5.66 2.42 5.66 5.39c0 .28-.22.5-.5.5s-.5-.22-.5-.5c0-2.42-2.09-4.39-4.66-4.39-2.57 0-4.66 1.97-4.66 4.39 0 1.44.32 2.77.93 3.85.64 1.15 1.08 1.64 1.85 2.42.19.2.19.51 0 .71-.11.1-.24.15-.37.15z"/>',
    supply_chain: '<path d="M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5"/>',
    deliveries: '<path d="M20 8h-3V4H3c-1.1 0-2 .9-2 2v11h2c0 1.66 1.34 3 3 3s3-1.34 3-3h6c0 1.66 1.34 3 3 3s3-1.34 3-3h2v-5l-3-4zM6 18.5c-.83 0-1.5-.67-1.5-1.5s.67-1.5 1.5-1.5 1.5.67 1.5 1.5-.67 1.5-1.5 1.5zm13.5-9l1.96 2.5H17V9.5h2.5zm-1.5 9c-.83 0-1.5-.67-1.5-1.5s.67-1.5 1.5-1.5 1.5.67 1.5 1.5-.67 1.5-1.5 1.5z"/>',
    notifications: '<path d="M12 22c1.1 0 2-.9 2-2h-4c0 1.1.89 2 2 2zm6-6v-5c0-3.07-1.64-5.64-4.5-6.32V4c0-.83-.67-1.5-1.5-1.5s-1.5.67-1.5 1.5v.68C7.63 5.36 6 7.92 6 11v5l-2 2v1h16v-1l-2-2z"/>',
    analytics: '<path d="M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zM9 17H7v-7h2v7zm4 0h-2V7h2v10zm4 0h-2v-4h2v4z"/>',
    insights: '<path d="M9 21c0 .55.45 1 1 1h4c.55 0 1-.45 1-1v-1H9v1zm3-19C8.14 2 5 5.14 5 9c0 2.38 1.19 4.47 3 5.74V17c0 .55.45 1 1 1h6c.55 0 1-.45 1-1v-2.26c1.81-1.27 3-3.36 3-5.74 0-3.86-3.14-7-7-7z"/>',
    reports: '<path d="M14 2H6c-1.1 0-1.99.9-1.99 2L4 20c0 1.1.89 2 1.99 2H18c1.1 0 2-.9 2-2V8l-6-6zm2 16H8v-2h8v2zm0-4H8v-2h8v2zm-3-5V3.5L18.5 9H13z"/>',
    users: '<path d="M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm0 10.99h7c-.53 4.12-3.28 7.79-7 8.94V12H5V6.3l7-3.11v8.8z"/>',
    settings: '<path d="M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58c.18-.14.23-.41.12-.61l-1.92-3.32c-.12-.22-.37-.29-.59-.22l-2.39.96c-.5-.38-1.03-.7-1.62-.94l-.36-2.54c-.04-.24-.24-.41-.48-.41h-3.84c-.24 0-.43.17-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96c-.22-.08-.47 0-.59.22L2.74 8.87c-.12.21-.08.47.12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58c-.18.14-.23.41-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32c.12-.22.07-.47-.12-.61l-2.01-1.58zM12 15.6c-1.98 0-3.6-1.62-3.6-3.6s1.62-3.6 3.6-3.6 3.6 1.62 3.6 3.6-1.62 3.6-3.6 3.6z"/>',
  };
  return `<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" style="flex-shrink:0;">${icons[name] || icons.overview}</svg>`;
}
