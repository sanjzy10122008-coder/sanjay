import { api } from "./api.js";
import { esc, fmtMoney, fmtTs, openInvoiceModal, openModal, showToast, statusBadge } from "./components.js";

export async function renderInventory(container, state) {
  let search = "";
  let catFilter = "";
  let lowOnly = false;
  const canWrite = state.hasPerm("inventory:write");

  const load = async () => {
    const qs = new URLSearchParams({ search, category: catFilter, low_stock_only: String(lowOnly) });
    const [invData, supData] = await Promise.all([
      api.get(`/api/inventory?${qs}`),
      state.hasPerm("supply_chain:read") ? api.get("/api/suppliers") : Promise.resolve({ suppliers: [] }),
    ]);
    const { products, categories, transactions } = invData;
    const suppliers = supData.suppliers || [];
    const lowProducts = products.filter((p) => p.is_low_stock);

    container.innerHTML = `
      <div class="kpi-grid mb-16">
        <div class="kpi-card"><span class="kpi-label">Active SKUs</span><span class="kpi-value">${products.length}</span><span class="kpi-meta">Matching current filter</span></div>
        <div class="kpi-card"><span class="kpi-label">Total Units On Hand</span><span class="kpi-value">${products.reduce((s, p) => s + p.available_quantity, 0).toLocaleString()}</span><span class="kpi-meta">Synchronized stock</span></div>
        <div class="kpi-card" style="border-left:4px solid #F59E0B;"><span class="kpi-label">Low-Stock Alerts</span><span class="kpi-value">${lowProducts.length}</span><span class="kpi-meta">At or below reorder level</span></div>
        <div class="kpi-card"><span class="kpi-label">Inventory Valuation</span><span class="kpi-value">${fmtMoney(products.reduce((s, p) => s + p.available_quantity * p.cost_price, 0))}</span><span class="kpi-meta">At cost basis</span></div>
      </div>

      ${lowProducts.length ? `
        <div class="card mb-16" style="border-left:4px solid #F59E0B;">
          <div class="card-header">
            <div><h3 class="card-title">Low-Stock Intelligence & Replenishment Recommendations</h3><div class="card-subtitle">SKUs at or below minimum stock level</div></div>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>SKU</th><th>Product</th><th>Available</th><th>Min Level</th><th>Suggested Replenishment</th><th>Supplier</th></tr></thead>
              <tbody>
                ${lowProducts.map((p) => `
                  <tr>
                    <td><strong>${esc(p.sku)}</strong></td>
                    <td>${esc(p.name)}</td>
                    <td class="tabular"><span class="badge ${p.is_depleted ? "badge-danger" : "badge-warning"}">${p.available_quantity} ${esc(p.unit)}</span></td>
                    <td class="tabular">${p.reorder_threshold}</td>
                    <td class="tabular"><strong>+${p.required_replenishment} ${esc(p.unit)}</strong></td>
                    <td>${esc(p.supplier_name || "Unassigned")}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      ` : ""}

      <div class="card mb-16">
        <div class="card-header">
          <div><h3 class="card-title">Central Inventory Catalog</h3><div class="card-subtitle">Connected directly to purchasing and sales billing</div></div>
          <div class="flex-row">
            ${canWrite ? `<button class="btn btn-outline btn-sm" id="inv-adjust-btn">± Return / Damage / Adjust</button>` : ""}
            ${canWrite ? `<button class="btn btn-primary btn-sm" id="inv-add-prod-btn">+ Add Product</button>` : ""}
          </div>
        </div>

        <div class="flex-row mb-16">
          <input id="inv-search" value="${esc(search)}" placeholder="Search SKU, name, category..." style="max-width:260px;" />
          <select id="inv-cat" style="max-width:200px;">
            <option value="">All Categories</option>
            ${categories.map((c) => `<option value="${esc(c)}" ${catFilter === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
          </select>
          <label style="display:flex;align-items:center;gap:6px;margin:0;cursor:pointer;">
            <input type="checkbox" id="inv-low-cb" ${lowOnly ? "checked" : ""} style="width:auto;" /> Low-Stock Only
          </label>
          <button class="btn btn-outline btn-sm" id="inv-filter-btn">Apply</button>
        </div>

        <div class="table-wrap">
          <table>
            <thead><tr><th>SKU</th><th>Product</th><th>Category</th><th>Sale Price</th><th>Available</th><th>Min Level</th><th>Damaged</th><th>Status</th></tr></thead>
            <tbody>
              ${products.map((p) => `
                <tr>
                  <td><strong>${esc(p.sku)}</strong></td>
                  <td>${esc(p.name)}<br><span style="font-size:11.5px;color:#64748B;">${esc(p.supplier_name || "")}</span></td>
                  <td>${esc(p.category)}</td>
                  <td class="tabular">${fmtMoney(p.unit_price)}</td>
                  <td class="tabular"><strong>${p.available_quantity}</strong> ${esc(p.unit)}</td>
                  <td class="tabular">${p.reorder_threshold}</td>
                  <td class="tabular">${p.damaged_quantity}</td>
                  <td>${p.is_depleted ? '<span class="badge badge-danger">Depleted</span>' : p.is_low_stock ? '<span class="badge badge-warning">Low Stock</span>' : '<span class="badge badge-success">Healthy</span>'}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><div><h3 class="card-title">Central Stock Movement & Audit Ledger</h3><div class="card-subtitle">Every receipt, sale, return, damage, and authorized adjustment</div></div></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Timestamp</th><th>Product</th><th>Type</th><th>Prev Qty</th><th>Change</th><th>Updated Qty</th><th>User</th><th>Notes</th></tr></thead>
            <tbody>
              ${transactions.map((t) => `
                <tr>
                  <td class="tabular" style="font-size:12px;">${esc(fmtTs(t.created_at))}</td>
                  <td><strong>${esc(t.sku)}</strong> — ${esc(t.product_name)}</td>
                  <td>${statusBadge(t.transaction_type)}</td>
                  <td class="tabular">${t.previous_qty}</td>
                  <td class="tabular" style="font-weight:700;color:${t.delta_qty >= 0 ? "#0D9488" : "#EF4444"};">${t.delta_qty >= 0 ? `+${t.delta_qty}` : t.delta_qty}</td>
                  <td class="tabular"><strong>${t.updated_qty}</strong></td>
                  <td>${esc(t.user_name)}</td>
                  <td style="font-size:12px;color:#475569;">${esc(t.notes)}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    `;

    document.getElementById("inv-filter-btn").onclick = () => {
      search = document.getElementById("inv-search").value;
      catFilter = document.getElementById("inv-cat").value;
      lowOnly = document.getElementById("inv-low-cb").checked;
      load();
    };

    if (canWrite) {
      document.getElementById("inv-add-prod-btn").onclick = () => {
        openModal("Add Product to Central Inventory", `
          <form id="prod-form">
            <div class="form-grid">
              <div><label>SKU</label><input name="sku" required placeholder="SKU-1011" /></div>
              <div><label>Product Name</label><input name="name" required placeholder="Industrial Stepper Drive" /></div>
              <div><label>Category</label><input name="category" required placeholder="Automation" /></div>
              <div><label>Unit</label><input name="unit" value="unit" required /></div>
              <div><label>Unit Sale Price ($)</label><input name="unit_price" type="number" step="0.01" min="0.01" required /></div>
              <div><label>Unit Cost Price ($)</label><input name="cost_price" type="number" step="0.01" min="0" required /></div>
              <div><label>Initial Opening Stock</label><input name="initial_stock" type="number" min="0" value="25" required /></div>
              <div><label>Reorder Threshold</label><input name="reorder_threshold" type="number" min="0" value="10" required /></div>
              <div><label>Preferred Supplier</label>
                <select name="supplier_id">
                  <option value="">-- Optional --</option>
                  ${suppliers.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("")}
                </select>
              </div>
            </div>
            <div class="mt-16"><label>Description</label><input name="description" /></div>
            <button type="submit" class="btn btn-primary mt-16">Save Product</button>
          </form>
        `, (close) => {
          document.getElementById("prod-form").onsubmit = async (e) => {
            e.preventDefault();
            const fd = Object.fromEntries(new FormData(e.target).entries());
            const body = {
              ...fd,
              unit_price: Number(fd.unit_price),
              cost_price: Number(fd.cost_price),
              initial_stock: Number(fd.initial_stock),
              reorder_threshold: Number(fd.reorder_threshold),
              supplier_id: fd.supplier_id ? Number(fd.supplier_id) : null,
            };
            try {
              await api.post("/api/products", body);
              showToast("Product created and synchronized.");
              close();
              load();
            } catch (err) {
              showToast(err.message, true);
            }
          };
        });
      };

      document.getElementById("inv-adjust-btn").onclick = () => {
        openModal("Record Stock Return, Damage, or Adjustment", `
          <form id="adj-form">
            <div class="mb-16"><label>Product</label>
              <select name="product_id" required>
                ${products.map((p) => `<option value="${p.id}">${esc(p.sku)} — ${esc(p.name)} (Avail: ${p.available_quantity})</option>`).join("")}
              </select>
            </div>
            <div class="form-grid">
              <div><label>Transaction Type</label>
                <select name="transaction_type">
                  <option value="return">Customer Return (+ stock)</option>
                  <option value="damage">Damaged / Scrap (- stock)</option>
                  <option value="adjustment">Authorized Audit Adjustment (+/-)</option>
                </select>
              </div>
              <div><label>Quantity Delta</label><input name="quantity_delta" type="number" required value="1" /></div>
            </div>
            <div class="mt-16"><label>Reason / Audit Notes</label><input name="notes" required placeholder="e.g. Damaged during forklift transfer" /></div>
            <button type="submit" class="btn btn-primary mt-16">Apply Stock Update</button>
          </form>
        `, (close) => {
          document.getElementById("adj-form").onsubmit = async (e) => {
            e.preventDefault();
            const fd = Object.fromEntries(new FormData(e.target).entries());
            try {
              await api.post("/api/inventory/adjust", {
                product_id: Number(fd.product_id),
                transaction_type: fd.transaction_type,
                quantity_delta: Number(fd.quantity_delta),
                notes: fd.notes,
              });
              showToast("Inventory ledger updated.");
              close();
              load();
            } catch (err) {
              showToast(err.message, true);
            }
          };
        });
      };
    }
  };
  await load();
}

export async function renderPurchases(container, state) {
  const canWrite = state.hasPerm("purchases:write");
  const [{ purchases }, { products }, supRes] = await Promise.all([
    api.get("/api/purchases"),
    api.get("/api/inventory"),
    state.hasPerm("supply_chain:read") ? api.get("/api/suppliers") : Promise.resolve({ suppliers: [] }),
  ]);
  const suppliers = supRes.suppliers || [];

  container.innerHTML = `
    <div class="card">
      <div class="card-header">
        <div><h3 class="card-title">Stock Purchase Management</h3><div class="card-subtitle">Confirming receipt automatically increments central inventory</div></div>
        ${canWrite ? `<button class="btn btn-primary btn-sm" id="add-po-btn">+ New Purchase Order</button>` : ""}
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>PO Code</th><th>Product</th><th>Supplier</th><th>Ordered</th><th>Received</th><th>Unit Cost</th><th>Total Cost</th><th>Purchase Date</th><th>Status</th><th>Action</th></tr></thead>
          <tbody>
            ${purchases.map((po) => `
              <tr>
                <td><strong>${esc(po.purchase_code)}</strong></td>
                <td><strong>${esc(po.sku)}</strong> — ${esc(po.product_name)}<br><span style="font-size:11px;color:#64748B;">Current stock: ${po.available_quantity}</span></td>
                <td>${esc(po.supplier_name)}</td>
                <td class="tabular">${po.quantity_ordered}</td>
                <td class="tabular">${po.quantity_received}</td>
                <td class="tabular">${fmtMoney(po.unit_cost)}</td>
                <td class="tabular"><strong>${fmtMoney(po.total_cost)}</strong></td>
                <td class="tabular">${esc(po.purchase_date)}</td>
                <td>${statusBadge(po.status)}</td>
                <td>
                  ${canWrite && po.status !== "received" ? `<button class="btn btn-primary btn-sm recv-po-btn" data-id="${po.id}" data-rem="${po.quantity_ordered - po.quantity_received}">Confirm & Receive</button>` : `<span style="color:#64748B;font-size:12px;">${esc(po.received_date || "Completed")}</span>`}
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  if (canWrite) {
    document.getElementById("add-po-btn").onclick = () => {
      openModal("Create Stock Purchase Order", `
        <form id="po-form">
          <div class="form-grid">
            <div><label>Product</label>
              <select name="product_id" id="po-prod-sel" required>
                ${products.map((p) => `<option value="${p.id}" data-cost="${p.cost_price}" data-sup="${p.supplier_id || ""}">${esc(p.sku)} — ${esc(p.name)} (Stock: ${p.available_quantity})</option>`).join("")}
              </select>
            </div>
            <div><label>Supplier</label>
              <select name="supplier_id" id="po-sup-sel" required>
                ${suppliers.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("")}
              </select>
            </div>
            <div><label>Purchase Quantity</label><input name="quantity_ordered" type="number" min="1" value="25" required /></div>
            <div><label>Unit Cost ($)</label><input name="unit_cost" id="po-cost-inp" type="number" step="0.01" min="0" value="${products[0]?.cost_price || 10}" required /></div>
            <div><label>Expected Delivery Date</label><input name="expected_date" type="date" /></div>
            <div style="display:flex;align-items:center;padding-top:18px;">
              <label style="display:flex;align-items:center;gap:8px;cursor:pointer;margin:0;">
                <input type="checkbox" name="receive_immediately" style="width:auto;" /> Receive stock immediately
              </label>
            </div>
          </div>
          <div class="mt-16"><label>Notes</label><input name="notes" placeholder="Replenishment order" /></div>
          <button type="submit" class="btn btn-primary mt-16">Create Purchase Order</button>
        </form>
      `, (close) => {
        const prodSel = document.getElementById("po-prod-sel");
        prodSel.onchange = () => {
          const opt = prodSel.selectedOptions[0];
          if (opt) {
            document.getElementById("po-cost-inp").value = opt.dataset.cost || 0;
            if (opt.dataset.sup) document.getElementById("po-sup-sel").value = opt.dataset.sup;
          }
        };
        document.getElementById("po-form").onsubmit = async (e) => {
          e.preventDefault();
          const f = e.target;
          const body = {
            product_id: Number(f.product_id.value),
            supplier_id: Number(f.supplier_id.value),
            quantity_ordered: Number(f.quantity_ordered.value),
            unit_cost: Number(f.unit_cost.value),
            expected_date: f.expected_date.value,
            receive_immediately: f.receive_immediately.checked,
            notes: f.notes.value,
          };
          try {
            await api.post("/api/purchases", body);
            showToast(body.receive_immediately ? "Purchase received & stock increased!" : "Purchase order created.");
            close();
            state.refresh();
          } catch (err) {
            showToast(err.message, true);
          }
        };
      });
    };

    document.querySelectorAll(".recv-po-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const res = await api.post(`/api/purchases/${btn.dataset.id}/receive`, {
            quantity_received: Number(btn.dataset.rem),
            notes: "Confirmed & received into central warehouse",
          });
          showToast(`Stock increased: ${res.inventory_update.previous_qty} -> ${res.inventory_update.updated_qty}`);
          state.refresh();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    });
  }
}

export async function renderSalesBilling(container, state) {
  const canSell = state.hasPerm("sales:write");
  const [{ products }, { sales }, custRes, bizRes] = await Promise.all([
    api.get("/api/inventory"),
    api.get("/api/sales"),
    state.hasPerm("customers:read") ? api.get("/api/customers") : Promise.resolve({ customers: [] }),
    api.get("/api/business"),
  ]);
  const customers = custRes.customers || [];
  const taxRate = Number((bizRes.business && bizRes.business.tax_rate) ?? 8.5);
  const cart = [];

  const renderPage = () => {
    const subtotal = cart.reduce((s, item) => s + item.quantity * item.unit_price, 0);
    const discountInput = Number(document.getElementById("pos-discount")?.value || 0);
    const discount = Math.min(Math.max(discountInput, 0), subtotal);
    const tax = (subtotal - discount) * (taxRate / 100);
    const total = subtotal - discount + tax;
    const searchVal = (document.getElementById("pos-search")?.value || "").toLowerCase();
    const filteredProds = products.filter(
      (p) => !searchVal || p.name.toLowerCase().includes(searchVal) || p.sku.toLowerCase().includes(searchVal)
    );

    container.innerHTML = `
      <div class="grid-pos mb-16">
        <div class="card">
          <div class="card-header">
            <div><h3 class="card-title">Sales & Billing Counter (POS)</h3><div class="card-subtitle">Automatically deducts inventory and prevents overselling</div></div>
            <input id="pos-search" value="${esc(searchVal)}" placeholder="Search product or SKU..." style="max-width:220px;" />
          </div>
          <div class="table-wrap" style="max-height:380px;overflow-y:auto;">
            <table>
              <thead><tr><th>SKU</th><th>Product</th><th>Price</th><th>In Stock</th><th>Add</th></tr></thead>
              <tbody>
                ${filteredProds.map((p) => `
                  <tr>
                    <td><strong>${esc(p.sku)}</strong></td>
                    <td>${esc(p.name)}</td>
                    <td class="tabular">${fmtMoney(p.unit_price)}</td>
                    <td class="tabular"><span class="badge ${p.available_quantity === 0 ? "badge-danger" : p.is_low_stock ? "badge-warning" : "badge-success"}">${p.available_quantity}</span></td>
                    <td>
                      <button class="btn btn-primary btn-sm pos-add-btn" data-id="${p.id}" ${!canSell || p.available_quantity <= 0 ? "disabled" : ""}>+ Add</button>
                    </td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>

        <div class="card">
          <div class="card-header"><div><h3 class="card-title">Current Bill & Invoice</h3><div class="card-subtitle">Unique invoice generated on completion</div></div></div>
          <div class="form-grid mb-16">
            <div>
              <label>Customer</label>
              <select id="pos-customer">
                <option value="">Walk-in Customer</option>
                ${customers.map((c) => `<option value="${c.id}">${esc(c.name)} (${esc(c.customer_code)})</option>`).join("")}
              </select>
            </div>
            <div>
              <label>Payment Method</label>
              <select id="pos-payment">
                <option value="Card">Corporate Card</option>
                <option value="Wire Transfer">Wire / ACH</option>
                <option value="Cash">Cash</option>
              </select>
            </div>
          </div>

          <div class="table-wrap mb-16">
            <table>
              <thead><tr><th>Item</th><th>Qty</th><th>Total</th><th></th></tr></thead>
              <tbody>
                ${cart.length ? cart.map((item, idx) => `
                  <tr>
                    <td><strong>${esc(item.name)}</strong><br><span style="font-size:11px;color:#64748B;">${fmtMoney(item.unit_price)} (max ${item.max_stock})</span></td>
                    <td style="width:90px;"><input type="number" min="1" max="${item.max_stock}" value="${item.quantity}" class="pos-qty-inp" data-idx="${idx}" /></td>
                    <td class="tabular"><strong>${fmtMoney(item.quantity * item.unit_price)}</strong></td>
                    <td><button class="btn btn-ghost btn-sm pos-rem-btn" data-idx="${idx}">✕</button></td>
                  </tr>
                `).join("") : `<tr><td colspan="4" style="text-align:center;color:#64748B;padding:22px;">Select products from the left to build a bill.</td></tr>`}
              </tbody>
            </table>
          </div>

          <div style="border-top:1px solid #E2E8F0;padding-top:10px;font-size:13px;">
            <div class="flex-between" style="margin-bottom:6px;"><span>Subtotal:</span><strong class="tabular">${fmtMoney(subtotal)}</strong></div>
            <div class="flex-between" style="margin-bottom:6px;">
              <span>Discount ($):</span>
              <input id="pos-discount" type="number" min="0" step="0.01" value="${discount}" style="width:110px;text-align:right;" />
            </div>
            <div class="flex-between" style="margin-bottom:6px;"><span>Tax (${taxRate}%):</span><strong class="tabular">${fmtMoney(tax)}</strong></div>
            <div class="flex-between" style="font-size:16px;font-weight:800;color:#0B1F3A;border-top:1px solid #CBD5E1;padding-top:8px;margin-bottom:12px;">
              <span>Grand Total:</span><span class="tabular">${fmtMoney(total)}</span>
            </div>
            <button class="btn btn-primary" id="pos-checkout-btn" style="width:100%;padding:10px;" ${!canSell || !cart.length ? "disabled" : ""}>Complete Sale & Generate Invoice</button>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><div><h3 class="card-title">Recent Sales & Invoices</h3><div class="card-subtitle">Click View Invoice to inspect or export PDF</div></div></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Invoice</th><th>Customer</th><th>Items</th><th>Total</th><th>Payment</th><th>Operator</th><th>Date</th><th>Action</th></tr></thead>
            <tbody>
              ${sales.map((s) => `
                <tr>
                  <td><strong>${esc(s.invoice_number)}</strong></td>
                  <td>${esc(s.customer_name)}</td>
                  <td>${(s.items || []).map((i) => `${i.quantity}x ${esc(i.sku)}`).join(", ")}</td>
                  <td class="tabular"><strong>${fmtMoney(s.total_amount)}</strong></td>
                  <td>${esc(s.payment_method)}</td>
                  <td>${esc(s.cashier_name)}</td>
                  <td class="tabular" style="font-size:12px;">${esc(fmtTs(s.created_at))}</td>
                  <td><button class="btn btn-outline btn-sm view-inv-btn" data-inv="${esc(s.invoice_number)}">View Invoice</button></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    `;

    document.getElementById("pos-search").oninput = () => renderPage();
    document.getElementById("pos-discount").onchange = () => renderPage();

    document.querySelectorAll(".pos-add-btn").forEach((btn) => {
      btn.onclick = () => {
        const prod = products.find((p) => p.id === Number(btn.dataset.id));
        if (!prod) return;
        const existing = cart.find((c) => c.product_id === prod.id);
        if (existing) {
          if (existing.quantity >= prod.available_quantity) {
            showToast(`Cannot exceed available stock (${prod.available_quantity}) for ${prod.name}`, true);
            return;
          }
          existing.quantity += 1;
        } else {
          cart.push({
            product_id: prod.id,
            name: prod.name,
            unit_price: prod.unit_price,
            quantity: 1,
            max_stock: prod.available_quantity,
          });
        }
        renderPage();
      };
    });

    document.querySelectorAll(".pos-qty-inp").forEach((inp) => {
      inp.onchange = () => {
        const idx = Number(inp.dataset.idx);
        const val = Number(inp.value);
        if (val <= 0 || val > cart[idx].max_stock) {
          showToast(`Quantity must be between 1 and ${cart[idx].max_stock}`, true);
          inp.value = cart[idx].quantity;
          return;
        }
        cart[idx].quantity = val;
        renderPage();
      };
    });

    document.querySelectorAll(".pos-rem-btn").forEach((btn) => {
      btn.onclick = () => {
        cart.splice(Number(btn.dataset.idx), 1);
        renderPage();
      };
    });

    document.getElementById("pos-checkout-btn").onclick = async () => {
      const custSel = document.getElementById("pos-customer");
      const customer_id = custSel.value ? Number(custSel.value) : null;
      const payment_method = document.getElementById("pos-payment").value;
      const discount_amount = Number(document.getElementById("pos-discount").value || 0);
      try {
        const res = await api.post("/api/sales", {
          customer_id,
          customer_name: customer_id ? custSel.selectedOptions[0].text : "Walk-in Customer",
          items: cart.map((c) => ({ product_id: c.product_id, quantity: c.quantity })),
          discount_amount,
          payment_method,
        });
        showToast(`Sale completed! Invoice ${res.invoice.invoice_number} generated & stock deducted.`);
        openInvoiceModal(res.invoice, res.sale.items, bizRes.business);
        state.refresh();
      } catch (err) {
        showToast(err.message, true);
      }
    };

    document.querySelectorAll(".view-inv-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const data = await api.get(`/api/invoices/${encodeURIComponent(btn.dataset.inv)}`);
          openInvoiceModal(data.invoice, data.items, data.business);
        } catch (err) {
          showToast(err.message, true);
        }
      };
    });
  };

  renderPage();
}
