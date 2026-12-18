function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export function renderAreaLineChart(data, { valueKey = "revenue", labelKey = "label", color = "#0D9488", prefix = "$" } = {}) {
  if (!data || !data.length) {
    return `<div style="padding:36px;text-align:center;color:#64748B;">No chart data in selected range</div>`;
  }
  const w = 520, h = 210, padL = 48, padR = 16, padT = 18, padB = 30;
  const maxVal = Math.max(...data.map((d) => Number(d[valueKey] || 0)), 10);
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;
  const stepX = data.length > 1 ? innerW / (data.length - 1) : innerW / 2;

  const pts = data.map((d, i) => {
    const x = padL + (data.length > 1 ? i * stepX : innerW / 2);
    const val = Number(d[valueKey] || 0);
    const y = padT + innerH - (val / maxVal) * innerH;
    return { x, y, val, label: d[labelKey] };
  });

  const linePath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
  const areaPath = `${linePath} L${pts[pts.length - 1].x.toFixed(1)},${(padT + innerH).toFixed(1)} L${pts[0].x.toFixed(1)},${(padT + innerH).toFixed(1)} Z`;

  const gridLines = [0, 0.25, 0.5, 0.75, 1].map((t) => {
    const y = padT + innerH - t * innerH;
    const v = Math.round(maxVal * t);
    return `
      <line x1="${padL}" y1="${y}" x2="${w - padR}" y2="${y}" stroke="#E2E8F0" stroke-dasharray="3 3" />
      <text x="${padL - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="#64748B">${prefix}${v >= 1000 ? (v / 1000).toFixed(1) + "k" : v}</text>
    `;
  }).join("");

  const dots = pts.map((p) => `
    <g>
      <circle cx="${p.x}" cy="${p.y}" r="4.5" fill="#fff" stroke="${color}" stroke-width="2.5">
        <title>${esc(p.label)}: ${prefix}${p.val.toLocaleString()}</title>
      </circle>
      <text x="${p.x}" y="${h - 8}" text-anchor="middle" font-size="10.5" fill="#64748B">${esc(p.label)}</text>
    </g>
  `).join("");

  return `
    <svg viewBox="0 0 ${w} ${h}" class="chart-box">
      <defs>
        <linearGradient id="grad-${valueKey}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${color}" stop-opacity="0.28"/>
          <stop offset="100%" stop-color="${color}" stop-opacity="0.02"/>
        </linearGradient>
      </defs>
      ${gridLines}
      <path d="${areaPath}" fill="url(#grad-${valueKey})" />
      <path d="${linePath}" fill="none" stroke="${color}" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" />
      ${dots}
    </svg>
  `;
}

export function renderGroupedBarChart(data, { keyA = "inbound", keyB = "outbound", labelA = "Stock In", labelB = "Stock Out", colorA = "#0D9488", colorB = "#0F2942" } = {}) {
  if (!data || !data.length) {
    return `<div style="padding:36px;text-align:center;color:#64748B;">No movement data</div>`;
  }
  const w = 520, h = 210, padL = 38, padR = 14, padT = 16, padB = 30;
  const maxVal = Math.max(...data.flatMap((d) => [Number(d[keyA] || 0), Number(d[keyB] || 0)]), 5);
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;
  const groupW = innerW / data.length;
  const barW = Math.min(16, (groupW - 10) / 2);

  const grid = [0, 0.5, 1].map((t) => {
    const y = padT + innerH - t * innerH;
    return `
      <line x1="${padL}" y1="${y}" x2="${w - padR}" y2="${y}" stroke="#E2E8F0" stroke-dasharray="3 3" />
      <text x="${padL - 6}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="#64748B">${Math.round(maxVal * t)}</text>
    `;
  }).join("");

  const bars = data.map((d, i) => {
    const cx = padL + i * groupW + groupW / 2;
    const vA = Number(d[keyA] || 0);
    const vB = Number(d[keyB] || 0);
    const hA = (vA / maxVal) * innerH;
    const hB = (vB / maxVal) * innerH;
    return `
      <g>
        <rect x="${cx - barW - 2}" y="${padT + innerH - hA}" width="${barW}" height="${hA}" rx="3" fill="${colorA}">
          <title>${esc(d.label)} ${labelA}: ${vA}</title>
        </rect>
        <rect x="${cx + 2}" y="${padT + innerH - hB}" width="${barW}" height="${hB}" rx="3" fill="${colorB}">
          <title>${esc(d.label)} ${labelB}: ${vB}</title>
        </rect>
        <text x="${cx}" y="${h - 8}" text-anchor="middle" font-size="10.5" fill="#64748B">${esc(d.label)}</text>
      </g>
    `;
  }).join("");

  return `
    <svg viewBox="0 0 ${w} ${h}" class="chart-box">${grid}${bars}</svg>
    <div class="chart-legend">
      <span><i class="legend-dot" style="background:${colorA}"></i>${esc(labelA)}</span>
      <span><i class="legend-dot" style="background:${colorB}"></i>${esc(labelB)}</span>
    </div>
  `;
}

export function renderDonutChart(items) {
  const total = items.reduce((s, x) => s + Number(x.value || 0), 0);
  if (!total) {
    return `<div style="padding:36px;text-align:center;color:#64748B;">No records</div>`;
  }
  const cx = 90, cy = 90, r = 64, strokeW = 24;
  const circ = 2 * Math.PI * r;
  let offset = 0;

  const arcs = items.filter((x) => x.value > 0).map((item) => {
    const frac = item.value / total;
    const dash = frac * circ;
    const el = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="transparent" stroke="${item.color}" stroke-width="${strokeW}" stroke-dasharray="${dash} ${circ - dash}" stroke-dashoffset="${-offset}" transform="rotate(-90 ${cx} ${cy})"><title>${esc(item.label)}: ${item.value}</title></circle>`;
    offset += dash;
    return el;
  }).join("");

  const legend = items.map((item) => `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:4px 0;font-size:12.5px;">
      <span><i class="legend-dot" style="background:${item.color}"></i>${esc(item.label)}</span>
      <strong class="tabular">${item.value}</strong>
    </div>
  `).join("");

  return `
    <div style="display:flex;align-items:center;gap:22px;flex-wrap:wrap;">
      <svg width="180" height="180" viewBox="0 0 180 180">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="transparent" stroke="#F1F5F9" stroke-width="${strokeW}" />
        ${arcs}
        <text x="${cx}" y="${cy - 2}" text-anchor="middle" font-size="22" font-weight="800" fill="#0F172A">${total}</text>
        <text x="${cx}" y="${cy + 15}" text-anchor="middle" font-size="11" fill="#64748B">Total</text>
      </svg>
      <div style="flex:1;min-width:160px;">${legend}</div>
    </div>
  `;
}

export function renderHorizontalBars(items, { maxOverride = null, unit = "" } = {}) {
  if (!items || !items.length) {
    return `<div style="padding:24px;text-align:center;color:#64748B;">No items</div>`;
  }
  const maxVal = maxOverride || Math.max(...items.map((x) => Number(x.value || 0)), 1);
  return items.map((item) => {
    const pct = Math.min(100, Math.round((Number(item.value || 0) / maxVal) * 100));
    return `
      <div style="margin-bottom:10px;">
        <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:3px;">
          <span style="font-weight:600;color:#0F172A;">${esc(item.label)}</span>
          <span class="tabular" style="color:#475569;font-weight:600;">${item.value}${unit}</span>
        </div>
        <div style="height:8px;background:#E2E8F0;border-radius:999px;overflow:hidden;">
          <div style="height:100%;width:${pct}%;background:${item.color || "#0D9488"};border-radius:999px;"></div>
        </div>
      </div>
    `;
  }).join("");
}
