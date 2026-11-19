/* amazon_agent control panel. Plain JavaScript, no outside code, nothing loaded from the internet. */
"use strict";
(() => {
  const S = { state: null, stores: null, lastId: 0, acts: [], es: null, live: null, feeds: new Set(),
              connected: false, dismissed: new Set(), routeKey: "",
              gen: 0,            // goes up on every page change; async page code checks it after each await
              fatal: null,       // the agent's own message when /api/state fails (e.g. a settings problem)
              down: false,       // the agent window can't be reached at all
              inboxPick: {},     // product chosen for each Downloads-inbox file, kept across redraws
              starting: false };
  const MAX_UPLOAD = 50 * 1024 * 1024;   // same limit as the server
  const TOO_BIG = "That file is bigger than 50 MB.";
  const chars = s => [...(s || "")].length;   // counts characters like the server's len(), not UTF-16 units

  // ------------------------------------------------------------------ DOM helpers
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "style") el.setAttribute("style", v);
      else if (v === true) el.setAttribute(k, "");
      else el.setAttribute(k, v);
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }
  const $ = (sel, root = document) => root.querySelector(sel);
  // Let optional parts be written as `cond ? node : null` anywhere: skip empty children instead of printing "null".
  for (const name of ["append", "prepend", "replaceChildren"]) {
    const orig = Element.prototype[name];
    Element.prototype[name] = function (...kids) {
      return orig.apply(this, kids.flat().filter(k => k !== null && k !== undefined && k !== false));
    };
  }
  const modelLabel = m => m ? m.replace(/^claude-/, "").replace(/-(\d+)-(\d+)$/, " $1.$2").replace(/^\w/, c => c.toUpperCase()) : "Off";
  const ICONS = {
    home: '<path d="M4 11.5 12 5l8 6.5V19a1 1 0 0 1-1 1h-4v-5h-6v5H5a1 1 0 0 1-1-1z"/>',
    box: '<path d="M4 8l8-4 8 4v8l-8 4-8-4z"/><path d="M4 8l8 4 8-4M12 12v8"/>',
    pulse: '<path d="M3 12h4l2-5 4 10 2-5h6"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M5.6 18.4l1.8-1.8M16.6 7.4l1.8-1.8"/>',
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    x: '<path d="M6 6l12 12M18 6 6 18"/>',
    clock: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4.5l3 2"/>',
    chev: '<path d="M9 6l6 6-6 6"/>',
    alert: '<path d="M12 4 3 20h18z"/><path d="M12 10v4.5M12 17.5v.01"/>',
    play: '<path d="M8 5.5v13l10.5-6.5z"/>',
    pause: '<path d="M9 5.5v13M15 5.5v13"/>',
    shield: '<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/><path d="M9 12l2 2 4-4"/>',
    upload: '<path d="M12 16V5M7.5 9.5 12 5l4.5 4.5M5 19h14"/>',
    copy: '<rect x="8" y="8" width="11" height="11" rx="2"/><path d="M5 15V6a1 1 0 0 1 1-1h9"/>',
    dash: '<path d="M7 12h10"/>',
    chip: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2.5V6M15 2.5V6M9 18v3.5M15 18v3.5M2.5 9H6M2.5 15H6M18 9h3.5M18 15h3.5"/>',
    lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    bolt: '<path d="M13 3 5 13.5h6L10 21l8-10.5h-6z"/>',
  };
  function icon(name) {
    const span = h("span", { class: "ico", "aria-hidden": "true" });
    span.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ""}</svg>`;
    return span;
  }
  function hydrateIcons(root = document) {
    root.querySelectorAll("[data-icon]").forEach(el => { el.replaceWith(icon(el.dataset.icon)); });
  }

  // ------------------------------------------------------------------ formatting
  const money = v => {
    v = Number(v || 0);
    if (v === 0) return "$0.00";
    if (v < 0.01) return "$" + v.toFixed(4);
    return "$" + v.toFixed(2);
  };
  const clock = ts => ts ? new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "";
  const shortTime = ts => ts ? new Date(ts).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
  function dur(ms) {
    const s = Math.max(0, Math.round(ms / 1000));
    if (s < 1) return "";
    if (s < 60) return `${s} s`;
    const m = Math.floor(s / 60), r = s % 60;
    if (m < 60) return `${m} min ${String(r).padStart(2, "0")} s`;
    return `${Math.floor(m / 60)} h ${m % 60} min`;
  }
  function greeting() {
    const hr = new Date().getHours();
    return hr < 5 ? "Working late" : hr < 12 ? "Good morning" : hr < 18 ? "Good afternoon" : "Good evening";
  }
  const localDay = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
  const plural = (n, w, many = w + "s") => `${n} ${n === 1 ? w : many}`;
  // Chart values: enough decimals to tell small amounts apart ($0.015, $0.0021), where money() would round them.
  const moneyFine = v => {
    v = Number(v || 0);
    if (!(v > 0) || v >= 1) return money(v);
    return "$" + v.toFixed(Math.min(6, Math.max(2, 1 - Math.floor(Math.log10(v)))));
  };
  // A date as YYYY-MM-DD, or null. Also takes the compact 20261110 form (Python accepts it for --date).
  const isoDay = s => { const m = /^(\d{4})-?(\d{2})-?(\d{2})$/.exec(String(s || "").trim()); return m ? `${m[1]}-${m[2]}-${m[3]}` : null; };

  // ------------------------------------------------------------------ saved preferences (this browser only)
  const store = {
    get: k => { try { return localStorage.getItem(k); } catch { return null; } },
    set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* storage blocked: keep going */ } },
    del: k => { try { localStorage.removeItem(k); } catch { /* ignore */ } },
  };

  // ------------------------------------------------------------------ glossary tips
  const GLOSSARY = {
    "Search volume": "How often shoppers searched this. From Product Opportunity Explorer (past 360 days), or per week from Search Query Performance.",
    "Search rank": "Search Frequency Rank from Top Search Terms. 1 is the most-searched term in the store, so smaller means more searches.",
    "Score": "How useful this keyword is for you. Fit counts most, then search volume, then how easy it looks to win. A pin adds 1.",
    "Fit": "How well the search matches your product card. Exact and Close fit are used. Partial, Doesn't fit and Misleading are left out.",
    "Backend search terms": "Hidden keywords you enter in Seller Central. Shoppers don't see them, but Amazon searches them. No brand names allowed.",
    "Keyword demand covered": "The share of searches you can be found for: every word of the search appears somewhere in the title, highlights, bullets or backend.",
    "Second opinion": "Your writing model checks the top 30 keywords again. When the two models disagree, the more careful answer wins.",
    "Pin": "Always use this keyword: it goes in the title or a bullet of every draft. Amazon's rules still apply (no other brands, no wrong facts).",
    "Block": "Never use this keyword, whatever its score.",
    "Seed search terms": "The few words you type into Product Opportunity Explorer and Top Search Terms to find all related searches.",
    "Half-price mode": "Anthropic's Batch API: the same answers for half the price, but they can take minutes to hours to arrive.",
    "Test bench": "About 100 sample searches for 4 made-up products in 3 languages, with answers a careful seller would accept. Shows how often the agent gets it right.",
    "Opportunity": "How easy a search looks to win: lower when the top 3 products take most clicks, higher when searches are growing.",
  };
  // The explanation is shown on the page body (not inside the table), so scroll areas never cut it off.
  // The tip is a <button>: in a <label> that wraps its control, give the label for="<control id>", or the
  // button (when it comes first) becomes the label's control.
  let openTip = null;
  const closeTips = () => { if (openTip) { openTip.pop.remove(); openTip.btn.setAttribute("aria-expanded", "false"); openTip = null; } };
  function tip(term) {
    const text = GLOSSARY[term];
    if (!text) return null;
    const id = "tip-" + term.toLowerCase().replace(/[^a-z]+/g, "-");
    const btn = h("button", { class: "tip", type: "button", "aria-label": `What does "${term}" mean?`, "aria-expanded": "false",
      onclick: e => {
        e.stopPropagation();
        const same = openTip && openTip.btn === btn;
        closeTips();
        if (same) return;
        const pop = h("div", { class: "tip-pop", role: "tooltip", id, text });
        document.body.append(pop);
        const r = btn.getBoundingClientRect();
        pop.style.left = Math.max(8, Math.min(window.innerWidth - pop.offsetWidth - 8, r.left + r.width / 2 - pop.offsetWidth / 2)) + "px";
        const below = r.bottom + 8 + pop.offsetHeight < window.innerHeight;
        pop.style.top = (below ? r.bottom + 8 : Math.max(8, r.top - 8 - pop.offsetHeight)) + "px";
        btn.setAttribute("aria-expanded", "true"); btn.setAttribute("aria-describedby", id);
        openTip = { btn, pop };
      } }, "?");
    return h("span", { class: "tip-wrap" }, btn);
  }
  document.addEventListener("click", closeTips);
  document.addEventListener("keydown", e => { if (e.key === "Escape") closeTips(); });
  window.addEventListener("scroll", closeTips, true);
  window.addEventListener("hashchange", closeTips);
  const thTip = (text, term) => h("th", {}, text, term ? tip(term) : null);

  // ------------------------------------------------------------------ charts (plain SVG, one series each)
  const SVGNS = "http://www.w3.org/2000/svg";
  function sv(tag, attrs = {}, ...kids) {
    const el = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) el.setAttribute(k, v);
    for (const k of kids.flat()) if (k) el.append(k instanceof Node ? k : document.createTextNode(String(k)));
    return el;
  }
  // Clean axis steps (1, 2, 5 × 10ⁿ) so tick labels are never rounded into wrong values.
  function niceScale(maxV, n = 4) {
    if (!(maxV > 0)) return { max: 1, step: 0.25 };
    const raw = maxV / n, p = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 5, 10].map(m => m * p).find(st => st >= raw * 0.9999);
    return { max: Math.ceil(maxV / step - 1e-9) * step, step };
  }
  // Decimals an axis needs to show its step exactly (0.25 → 2, 0.005 → 3, 50 → 0), so no two ticks read the same.
  const stepDecimals = step => { for (let d = 0; d < 8; d++) { const x = step * 10 ** d; if (Math.abs(x - Math.round(x)) < 1e-6) return d; } return 8; };
  const compactNum = n => Math.abs(n) >= 1e6 ? `${+(n / 1e6).toFixed(1)}M` : Math.abs(n) >= 1e4 ? `${Math.round(n / 1e3)}K` : (+n.toFixed(2)).toLocaleString();
  const moneyTick = (v, dec) => "$" + v.toFixed(Math.max(2, dec));
  const dayLabel = iso => new Date(iso + "T12:00:00").toLocaleDateString([], { day: "numeric", month: "short" });
  const dayTime = d => /^\d{4}-\d{2}-\d{2}$/.test(d || "") ? new Date(d + "T12:00:00").getTime() : NaN;
  function chartTip(wrap) {
    const t = h("div", { class: "chart-tip", hidden: true });
    wrap.append(t);
    return {
      show(x, y, value, label) {
        t.replaceChildren(h("b", { text: value }), h("span", { text: label }));
        t.hidden = false;
        const w = wrap.clientWidth, tw = t.offsetWidth;
        t.style.left = Math.max(0, Math.min(w - tw, x - tw / 2)) + "px";
        t.style.top = Math.max(0, y - t.offsetHeight - 10) + "px";
      },
      hide() { t.hidden = true; },
    };
  }
  // Draw at the container's real width (1 SVG unit = 1 pixel), again whenever it changes size.
  function responsive(wrap, draw) {
    let lastW = 0;
    const go = () => {
      const W = Math.round(wrap.clientWidth);
      if (W < 120 || W === lastW) return;
      lastW = W;
      const old = wrap.querySelector("svg"); const svg = draw(W);
      if (old) old.replaceWith(svg); else wrap.prepend(svg);
    };
    if ("ResizeObserver" in window) new ResizeObserver(() => requestAnimationFrame(go)).observe(wrap);
    requestAnimationFrame(go);
  }
  // Line chart over dates. points: [{day:"2026-11-20", y:number}], markers: [{day, label}]
  // tick(v, decimals) labels the axis; by default fmt, with the decimals the step needs when it is below 1.
  function lineChart({ points, fmt = compactNum, tick = null, markers = [], label, height = 170 }) {
    // A day that isn't YYYY-MM-DD would turn every x position into NaN: leave such points and markers out.
    const pts = points.filter(p => Number.isFinite(p.y) && Number.isFinite(dayTime(p.day))).sort((a, b) => a.day < b.day ? -1 : 1);
    const marks = markers.filter(m => Number.isFinite(dayTime(m.day)));
    const tickFmt = tick || ((v, dec) => dec ? v.toFixed(dec) : fmt(v));
    const wrap = h("div", { class: "chart" });
    if (!pts.length) { wrap.append(h("p", { class: "empty", text: "No numbers yet." })); return wrap; }
    const tipBox = chartTip(wrap);
    let idx = pts.length - 1;
    responsive(wrap, W => {
      const H = height, L = 44, R = 12, T = 22, B = 24;
      const t = dayTime;
      const days = [...pts.map(p => p.day), ...marks.map(m => m.day)];
      let x0 = Math.min(...days.map(t)), x1 = Math.max(...days.map(t));
      if (x0 === x1) { x0 -= 3.5 * 864e5; x1 += 3.5 * 864e5; }
      const sc = niceScale(Math.max(...pts.map(p => p.y)));
      const dec = stepDecimals(sc.step);
      const X = d => L + (W - L - R) * (t(d) - x0) / (x1 - x0), Y = v => T + (H - T - B) * (1 - v / sc.max);
      const svg = sv("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": label, tabindex: "0", class: "chart-svg" });
      for (let v = 0; v <= sc.max + 1e-9; v += sc.step) {
        const y = Y(v);
        svg.append(sv("line", { x1: L, x2: W - R, y1: y, y2: y, class: "grid" }),
          sv("text", { x: L - 8, y: y + 4, "text-anchor": "end", class: "axis" }, tickFmt(v, dec)));
      }
      for (const m of marks) {
        const x = X(m.day);
        svg.append(sv("line", { x1: x, x2: x, y1: T - 6, y2: H - B, class: "marker" }),
          sv("text", { x: x + (x > W - 110 ? -4 : 4), y: T - 10, "text-anchor": x > W - 110 ? "end" : "start", class: "axis" }, m.label));
      }
      const first = pts[0].day, last = pts[pts.length - 1].day;
      svg.append(sv("text", { x: X(first), y: H - 6, "text-anchor": "start", class: "axis" }, dayLabel(first)));
      if (last !== first) svg.append(sv("text", { x: X(last), y: H - 6, "text-anchor": "end", class: "axis" }, dayLabel(last)));
      if (pts.length > 1) svg.append(sv("path", { d: pts.map((p, i) => `${i ? "L" : "M"}${X(p.day).toFixed(1)},${Y(p.y).toFixed(1)}`).join(""), class: "line" }));
      const end = pts[pts.length - 1];
      svg.append(sv("circle", { cx: X(end.day), cy: Y(end.y), r: 4.5, class: "dot" }),
        sv("text", { x: X(end.day) - 8, y: Y(end.y) - 10, "text-anchor": "end", class: "val" }, fmt(end.y)));
      const cross = sv("line", { y1: T, y2: H - B, class: "cross", visibility: "hidden" });
      const hot = sv("circle", { r: 5, class: "dot", visibility: "hidden" });
      svg.append(cross, hot);
      const showAt = i => {
        idx = Math.max(0, Math.min(pts.length - 1, i));
        const p = pts[idx], x = X(p.day), y = Y(p.y);
        cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.setAttribute("visibility", "visible");
        hot.setAttribute("cx", x); hot.setAttribute("cy", y); hot.setAttribute("visibility", "visible");
        tipBox.show(x, y, fmt(p.y), dayLabel(p.day));
      };
      const hide = () => { cross.setAttribute("visibility", "hidden"); hot.setAttribute("visibility", "hidden"); tipBox.hide(); };
      svg.addEventListener("pointermove", e => {
        const r = svg.getBoundingClientRect(), x = (e.clientX - r.left) * W / r.width;
        let best = 0; pts.forEach((p, i) => { if (Math.abs(X(p.day) - x) < Math.abs(X(pts[best].day) - x)) best = i; });
        showAt(best);
      });
      svg.addEventListener("pointerleave", hide);
      svg.addEventListener("focus", () => showAt(idx));
      svg.addEventListener("blur", hide);
      svg.addEventListener("keydown", e => {
        if (e.key === "ArrowLeft") { e.preventDefault(); showAt(idx - 1); }
        if (e.key === "ArrowRight") { e.preventDefault(); showAt(idx + 1); }
      });
      return svg;
    });
    return wrap;
  }
  // Column chart: bars [{label, value, detail}], optional reference line {value, label}
  function columnChart({ bars, fmt = moneyFine, tick = moneyTick, ref = null, label, height = 180 }) {
    const wrap = h("div", { class: "chart" });
    const tipBox = chartTip(wrap);
    const maxV = Math.max(0, ...bars.map(b => b.value));
    const refIn = !!(ref && ref.value > 0 && ref.value <= maxV * 1.6);
    responsive(wrap, W => {
      const H = height, L = 52, R = 12, T = 18, B = 24;
      const sc = niceScale(Math.max(maxV, refIn ? ref.value : 0) || 0.01);
      const dec = stepDecimals(sc.step);
      const Y = v => T + (H - T - B) * (1 - v / sc.max);
      const band = (W - L - R) / Math.max(1, bars.length), bw = Math.max(2, Math.min(24, band - 2));
      const svg = sv("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": label, class: "chart-svg" });
      for (let v = 0; v <= sc.max + 1e-9; v += sc.step) {
        const y = Y(v);
        svg.append(sv("line", { x1: L, x2: W - R, y1: y, y2: y, class: "grid" }),
          sv("text", { x: L - 8, y: y + 4, "text-anchor": "end", class: "axis" }, tick(v, dec)));
      }
      bars.forEach((b, i) => {
        const cx = L + band * i + band / 2, x = cx - bw / 2, y = Y(b.value), base = Y(0), hgt = base - y;
        const g = sv("g", { class: "bar-g", tabindex: b.value > 0 ? "0" : null, "aria-label": `${b.label}: ${fmt(b.value)}` });
        if (hgt > 0.5) {
          const r = Math.min(4, hgt, bw / 2);
          g.append(sv("path", { class: "bar", d: `M${x},${base}V${y + r}Q${x},${y} ${x + r},${y}H${x + bw - r}Q${x + bw},${y} ${x + bw},${y + r}V${base}Z` }));
        }
        g.append(sv("rect", { x: L + band * i, y: T, width: band, height: H - T - B, class: "hit" }));
        const show = () => tipBox.show(cx, Math.min(y, base - 2), fmt(b.value), b.detail || b.label);
        g.addEventListener("pointerenter", show); g.addEventListener("focus", show);
        g.addEventListener("pointerleave", () => tipBox.hide()); g.addEventListener("blur", () => tipBox.hide());
        svg.append(g);
      });
      if (bars.length) {
        svg.append(sv("text", { x: L, y: H - 6, "text-anchor": "start", class: "axis" }, bars[0].label),
          sv("text", { x: W - R, y: H - 6, "text-anchor": "end", class: "axis" }, bars[bars.length - 1].label));
      }
      if (refIn) {
        const y = Y(ref.value);
        svg.append(sv("line", { x1: L, x2: W - R, y1: y, y2: y, class: "ref" }),
          sv("text", { x: W - R, y: y - 6, "text-anchor": "end", class: "axis" }, ref.label));
      }
      return svg;
    });
    return { el: wrap, refShown: refIn };
  }
  function tableView(head, rows) {
    return h("details", { class: "table-view" }, h("summary", { class: "small muted", text: "Show as a table" }),
      h("table", { class: "rows" }, h("thead", {}, h("tr", {}, head.map(t => h("th", { text: t })))),
        h("tbody", {}, rows.map(r => h("tr", {}, r.map(c => h("td", { class: "num", text: c })))))));
  }

  // ------------------------------------------------------------------ API
  async function api(path, opts = {}) {
    const o = { method: opts.method || (opts.body !== undefined ? "POST" : "GET"), headers: {} };
    if (opts.body !== undefined) {
      if (opts.raw) { o.body = opts.body; o.headers["Content-Type"] = "application/octet-stream"; }
      else { o.body = JSON.stringify(opts.body); o.headers["Content-Type"] = "application/json"; }
    }
    if (o.method !== "GET") o.headers["X-Agent"] = "1";
    let r;
    try { r = await fetch(path, o); }
    catch { const e = new Error("Can't reach the agent window. Is it still open?"); e.network = true; throw e; }
    let data = null;
    try { data = await r.json(); } catch { /* not json */ }
    if (!r.ok) {
      const e = new Error((data && data.error) ||
        (r.status === 401 ? "This page is from an older start of amazon_agent. Open amazon_agent again from its shortcut (or Start amazon_agent.bat) to get a fresh link." : `Request failed (${r.status})`));
      e.data = data; e.status = r.status; throw e;
    }
    return data;
  }
  const post = (path, body = {}) => api(path, { body });

  // ------------------------------------------------------------------ toast, modal, busy buttons
  function toast(text, err = false) {
    const t = h("div", { class: "toast" + (err ? " err" : ""), text });
    $("#toast").append(t);
    setTimeout(() => t.remove(), err ? 6000 : 3000);
  }
  // buttons: { text, cls, run(close), busy: "label while it runs" } or a ready-made Node.
  // A button with `busy` is disabled while its run() is going; any error run() throws shows inside the modal.
  function modal(title, body, buttons) {
    const back = h("div", { class: "modal-back" });
    // Escape is caught on the document: a button that is disabled while it works drops the keyboard focus.
    const onKey = e => { if (e.key === "Escape" && back === $("#modal-root").lastElementChild) close(); };
    const close = () => { back.remove(); document.removeEventListener("keydown", onKey); };
    document.addEventListener("keydown", onKey);
    const err = h("p", { class: "small modal-err", role: "alert" });
    const box = h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": title },
      h("h2", { text: title }), body, err,
      h("div", { class: "actions" }, buttons.map(b => b instanceof Node ? b : h("button", {
        class: "btn " + (b.cls || ""), onclick: async e => {
          if (!b.run) return close();
          const btn = e.currentTarget;
          err.textContent = "";
          try { await (b.busy ? busy(btn, b.busy, () => b.run(close)) : b.run(close)); }
          catch (x) { err.textContent = x.message; if (btn.isConnected) btn.focus(); }
        } }, b.text))));
    back.addEventListener("click", e => { if (e.target === back) close(); });
    back.append(box);
    $("#modal-root").append(back);
    const first = box.querySelector("input, textarea, select") || box.querySelector("button.primary") || box.querySelector("button");
    if (first) first.focus();
    return close;
  }
  function copyBtn(text, label = "Copy") {
    return h("button", { class: "btn small ghost", type: "button", onclick: async e => {
      e.stopPropagation();
      try { await navigator.clipboard.writeText(typeof text === "function" ? text() : text); toast("Copied"); }
      catch { toast("Couldn't copy. Select the text and press Ctrl+C.", true); }
    } }, icon("copy"), label);
  }
  const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
  function notify(title, body) {
    if (store.get("alerts") !== "1" || !("Notification" in window) || Notification.permission !== "granted") return;
    if (document.visibilityState === "visible" && document.hasFocus()) return;
    try { new Notification(title, { body, tag: title }); } catch { /* ignore */ }
  }
  function alertOnChange(prev, st) {
    if (!prev) return;
    if (prev.run.live && !st.run.live) notify("amazon_agent: run finished", "Open the app to see what's next.");
    const before = Object.fromEntries(prev.products.map(p => [p.slug, p.next && p.next.text]));
    for (const p of st.products) {
      if (p.next && p.next.action !== "run" && before[p.slug] !== p.next.text) notify(`${p.product_name}: ${p.next.text}`, p.message || "");
    }
    if (st.last_error && (!prev.last_error || prev.last_error.id !== st.last_error.id)) notify("amazon_agent needs attention", st.last_error.text);
  }
  // Pass the button itself (e.currentTarget, never e.target: a click on its icon targets the icon).
  async function busy(btn, label, fn) {
    const old = [...btn.childNodes];   // keeps the icon, not only the text
    btn.disabled = true; btn.textContent = label;
    try { return await fn(); }
    finally { btn.disabled = false; btn.replaceChildren(...old); }
  }

  // ------------------------------------------------------------------ live connection
  let lastBeat = 0;
  function connect() {
    if (S.es) S.es.close();
    const es = new EventSource("/api/stream" + (S.lastId ? `?after=${S.lastId}` : ""));
    S.es = es;
    lastBeat = Date.now();
    es.addEventListener("state", e => { lastBeat = Date.now(); onState(JSON.parse(e.data)); });
    es.addEventListener("activity", e => onActivity(JSON.parse(e.data)));
    es.onopen = () => { S.connected = true; renderBanner(); };
    es.onerror = () => {
      S.connected = false; renderBanner(); es.close();
      probe();
      setTimeout(connect, 2500);
    };
  }
  // The agent sends its state every 2 s. If none comes for a while the stream is stuck (for example the agent
  // hit an error after opening it): treat it like a dropped connection, so probe() can show why.
  setInterval(() => { if (S.es && S.es.readyState !== EventSource.CLOSED && Date.now() - lastBeat > 12000) S.es.onerror(); }, 2000);
  // The live stream can't say why it stopped. Ask for the state once: a server error (for example a broken
  // settings file) comes back with the agent's own plain message, which the banner then shows.
  async function probe() {
    let st = null;
    try { st = await api("/api/state"); }
    catch (e) { S.fatal = e.network ? null : e.message; S.down = Boolean(e.network); }
    if (st) onState(st);
    renderBanner();
  }
  function onActivity(row) {
    if (row.id <= S.lastId) return;
    S.lastId = row.id;
    S.acts.push(row);
    if (S.acts.length > 2000) S.acts.splice(0, S.acts.length - 2000);
    S.feeds.forEach(f => f.add(row, true));
  }
  function onState(st) {
    const first = !S.state;
    alertOnChange(S.state, st);
    S.state = st;
    S.connected = true; S.fatal = null; S.down = false;
    if (first) { route(); return; }
    updateLive();
  }
  function updateLive() {
    renderSide(); renderRunControls(); renderBanner();
    if (S.live) S.live();
    S.feeds.forEach(f => f.markLive());
  }

  // ------------------------------------------------------------------ chrome: sidebar, run controls, banner
  function renderSide() {
    const st = S.state; if (!st) return;
    const err = st.last_error;
    const ai = !st.key.set ? ["warn", "API key not added"]
      : err && /AI service|API key|credit/i.test(err.text) ? ["err", "AI service problem"] : ["ok", "AI ready"];
    const box = $("#side-status");
    box.replaceChildren(
      h("div", { class: "row" }, h("span", { class: "dot " + ai[0] }), ai[1]),
      h("div", { class: "row" }, h("span", { class: "dot " + (sandboxOn(st) ? "ok" : "warn") }), sandboxOn(st) ? "Sandbox on" : "Sandbox off"),
      h("div", { class: "row" }, h("span", { class: "dot " + (autoOn(st) ? "clay" : "") }), autoOn(st) ? "Auto mode on" : "Auto mode off"),
      h("div", { class: "row" }, h("span", { class: "dot " + (st.schedule.installed ? "ok" : "") }),
        st.schedule.installed ? "Scheduled" : "Not scheduled"),
      h("div", { class: "row faint" }, `Version ${st.version}`));
    $("#nav-live").hidden = !st.run.live;
  }
  function renderRunControls() {
    const st = S.state; if (!st) return;
    const box = $("#run-controls");
    const run = st.run;
    if (st.paused) {
      box.replaceChildren(h("span", { class: "chip" }, icon("pause"), run.live ? "Pausing…" : "Paused"),
        h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Resuming…", async () => {
          try { await post("/api/resume"); toast("Resumed"); } catch (err) { toast(err.message, true); } }) }, "Resume"));
      return;
    }
    if (run.live) {
      const since = run.run ? run.run.started_at : null;
      const step = run.starting ? "Starting" : (run.step_text || "Working");
      box.replaceChildren(
        h("span", { class: "chip live" }, h("span", { class: "pulse" }), step,
          since ? h("span", { class: "faint num", "data-since": since }, "") : null),
        h("button", { class: "btn", onclick: e => busy(e.currentTarget, "Pausing…", async () => {
          try { await post("/api/pause"); toast("The agent stops at the next safe point"); } catch (err) { toast(err.message, true); } }) }, "Pause"));
      tick();
      return;
    }
    const last = run.last_run;
    const est = st.estimate && st.estimate.usd !== null && st.estimate.usd !== undefined ? st.estimate : null;
    box.replaceChildren(
      est && est.calls ? h("span", { class: "faint small", title: est.based_on_history ? "Based on what your runs have cost so far" : "Typical cost; gets more exact after a few runs" },
        `Next run about ${money(est.usd)}`) : null,
      h("span", { class: "chip" }, last && last.finished_at ? `Last run ${shortTime(last.finished_at)}` : "Ready"),
      h("button", { class: "btn primary", disabled: st.products.length && !S.starting ? null : true,
        onclick: e => busy(e.currentTarget, "Starting…", startRun) }, icon("play"), "Run now"));
  }
  const AUTO_KEYS = ["auto_seeds", "auto_approve", "auto_retry", "auto_run_on_files"];
  const autoOn = st => AUTO_KEYS.some(k => st.settings[k]);
  const sandboxOn = st => Boolean(st.sandbox && st.sandbox.ui && st.sandbox.ui.on);
  const workerHosts = () => ((S.state.sandbox && S.state.sandbox.worker && S.state.sandbox.worker.network) || []);
  const hostsLine = () => { const n = workerHosts(); return n.length ? `The agent's sandbox can reach only ${n.join(", ")} and refuses every other address.`
    : "The agent's sandbox refuses every internet address."; };
  async function startRun(product) {
    if (S.starting) return;   // the run buttons are redrawn every 2 s; don't let a fresh one send a second start
    S.starting = true;
    try {
      await post("/api/run", typeof product === "string" ? { product } : {});
      toast("Run started");
    } catch (e) { toast(e.message, true); }
    finally { S.starting = false; renderRunControls(); }
  }
  function renderBanner() {
    const box = $("#banner"); const st = S.state;
    const out = [];
    if (S.fatal) {
      out.push(h("div", { class: "banner" }, icon("alert"), h("div", { class: "t" },
        h("b", { text: S.fatal }),
        h("span", { text: "The agent tries again every few seconds. If the message doesn't go away, close this window and open amazon_agent again from its shortcut (or Start amazon_agent.bat)." }))));
    } else if (!S.connected && (st || S.down)) {
      out.push(h("div", { class: "banner warn" }, icon("alert"), h("div", { class: "t" },
        h("b", { text: "Lost connection to the agent window" }),
        h("span", { text: "Reconnecting by itself. If it doesn't come back, open amazon_agent again from its shortcut (or Start amazon_agent.bat)." }))));
    }
    const loading = $("#page .loading");
    if (loading) loading.textContent = S.fatal ? "The agent couldn't load. The message above says why." : "Connecting to the agent…";
    if (!st) { box.replaceChildren(...out); return; }
    const warns = st.settings_warnings || [];
    if (warns.length) {
      out.push(h("div", { class: "banner warn" }, icon("alert"), h("div", { class: "t" },
        h("b", { text: "Some settings you saved in the app were skipped" }),
        warns.map(w => h("span", { style: "display:block", text: w }))),
        h("a", { class: "btn small", href: "#/settings" }, "Open settings")));
    }
    const err = st.last_error;
    if (S.connected && err && !S.dismissed.has(err.id)) {
      const keyIssue = /API key|credit|refused/i.test(err.text + " " + (err.detail || ""));
      out.push(h("div", { class: "banner" }, icon("alert"), h("div", { class: "t" },
        h("b", { text: err.text }),
        err.detail ? h("span", { text: err.detail }) : null,
        h("span", { class: "faint", text: ` ${shortTime(err.ts)}` })),
        keyIssue ? h("a", { class: "btn small", href: "#/settings" }, "Open settings") : null,
        h("button", { class: "btn small ghost", onclick: () => { S.dismissed.add(err.id); renderBanner(); } }, "Dismiss")));
    }
    box.replaceChildren(...out);
  }
  function tick() {
    const now = Date.now();
    document.querySelectorAll("[data-since]").forEach(el => {
      el.textContent = dur(now - new Date(el.dataset.since).getTime());
    });
  }
  setInterval(tick, 1000);

  // ------------------------------------------------------------------ router
  function route() {
    if (!S.state) return;
    const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
    const page = parts[0] || "home";
    S.gen++; S.live = null; S.feeds.clear();
    document.querySelectorAll(".nav a").forEach(a => a.classList.toggle("on", a.dataset.nav === page ||
      (page === "product" && a.dataset.nav === "products")));
    renderSide(); renderRunControls(); renderBanner();
    const root = $("#page");
    root.replaceChildren();
    window.scrollTo(0, 0);
    if (!S.state.key.set && !store.get("skipKey") && page !== "settings") return pageSetup(root);
    const pages = { home: pageHome, products: pageProducts, product: () => pageProduct(root, parts[1], parts[2] || "overview"),
                    new: pageNew, activity: pageActivity, agent: pageAgent, settings: pageSettings };
    (pages[page] || pageHome)(root);
  }
  window.addEventListener("hashchange", route);
  const crumb = (...items) => $("#crumb").replaceChildren(...items.flatMap((it, i) =>
    [i ? h("span", { class: "faint" }, " / ") : null, it.href ? h("a", { href: it.href, text: it.text }) : h("span", { text: it.text })]).filter(Boolean));

  // ------------------------------------------------------------------ tracker
  function segClass(p, st, run) {
    const mine = run.live && run.product === p.slug;
    if (mine && run.step === st.name) return "run";
    if (st.status === "done") return "done";
    if (st.status === "waiting_user") return "wait";
    if (st.status === "failed" || st.status === "retry_later") return "fail";
    return "";
  }
  function tracker(p, { title = true } = {}) {
    const run = S.state.run;
    const mine = run.live && run.product === p.slug;
    const segs = p.steps.map(st => {
      const cls = segClass(p, st, run);
      const fill = h("i");
      if (cls === "run") fill.style.width = run.inner && run.inner.total ? `${Math.round(100 * run.inner.done / run.inner.total)}%` : "0%";
      return h("div", { class: "seg " + cls, title: `${st.label}: ${st.message || st.status.replace("_", " ")}` },
        h("div", { class: "bar" }, fill), h("div", { class: "seg-label", text: st.label }));
    });
    const since = mine && run.run ? run.run.started_at : null;
    const next = p.next;
    return h("div", { class: "tracker" },
      h("div", { class: "tracker-head" },
        title ? h("div", {}, h("div", { class: "tracker-title", text: p.product_name || p.slug }),
          h("div", { class: "tracker-sub", text: `${p.brand} on ${p.store}` }))
          : h("div", { class: "tracker-sub", text: mine ? "Working now" : p.state === "complete" ? "Up to date" : "Progress" }),
        h("div", { class: "tracker-meta" },
          mine ? h("div", {}, h("span", { class: "pulse" }), " Live") : h("div", { text: `${p.done_steps} of 10 steps done` }),
          since ? h("div", { class: "num", "data-since": since }) : null)),
      h("div", { class: "track", role: "list", "aria-label": "Steps" }, segs),
      h("div", { class: "tracker-foot" },
        h("div", { class: "msg", text: mine ? (run.step_text || "Working…") + (run.inner && run.inner.total ? ` (${run.inner.done} of ${run.inner.total})` : "") : p.message }),
        !mine && next ? nextButton(p, next) : null));
  }
  function nextButton(p, next, small = false) {
    const cls = "btn " + (small ? "small" : "primary");
    if (next.action === "run") return h("button", { class: cls, disabled: S.state.run.live || S.state.paused || S.starting ? true : null,
      onclick: e => busy(e.currentTarget, "Starting…", () => startRun(p.slug)) }, next.text);
    if (next.page) return h("a", { class: cls, href: `#/${next.page}` }, next.text);
    return h("a", { class: cls, href: `#/product/${p.slug}/${next.tab}` }, next.text);
  }
  function miniTrack(p) {
    const run = S.state.run;
    return h("div", { class: "mini-track", "aria-label": `${p.done_steps} of 10 steps done` },
      p.steps.map(st => h("i", { class: segClass(p, st, run) })));
  }

  // ------------------------------------------------------------------ activity feed
  class Feed {
    constructor(el, { limit = 400, product = null } = {}) {
      this.el = el; this.limit = limit; this.product = product; this.cur = null; this.groups = [];
      const rows = S.acts.filter(r => this.wants(r)).slice(-limit);
      rows.forEach(r => this.add(r, false));
      if (!rows.length) this.el.append(h("p", { class: "empty", text: "Nothing yet. Press Run now and every step shows up here as it happens." }));
      this.markLive();
    }
    wants(r) { return !this.product || r.product === this.product; }
    add(r, fresh) {
      if (!this.wants(r)) return;
      const empty = this.el.querySelector(".empty"); if (empty) empty.remove();
      const k = r.kind;
      if (k === "run_start") { this.close("idle"); this.push(h("div", { class: "divider", text: `${r.text}, ${shortTime(r.ts)}` })); return; }
      if (k === "run_end") { this.close("idle"); this.push(h("div", { class: "divider", text: `${r.text}${r.detail ? ". " + r.detail : ""}` })); return; }
      if (k === "product_start") { this.close("idle"); this.push(this.line(r, fresh)); return; }
      if (k === "step_start") { this.close("idle"); this.cur = this.group(r, fresh); this.push(this.cur.el); return; }
      const g = this.cur;
      const same = g && g.run === r.run_id && g.product === r.product && g.step === r.step;
      if (k === "step_done" && same) return this.finish(g, "ok", r);
      if (k === "wait" && same) return this.finish(g, "wait", r);
      if (k === "error" && same) { g.body.append(this.line(r, fresh)); return this.finish(g, "err", r); }
      if (same && r.run_id) { g.body.append(this.line(r, fresh)); g.count++; return; }
      this.push(this.line(r, fresh));
    }
    push(el) {
      this.el.append(el);
      while (this.el.children.length > this.limit) this.el.firstElementChild.remove();
    }
    group(r, fresh) {
      const st = h("span", { class: "st run" });
      const res = h("span", { class: "res" });
      const when = h("span", { class: "when num", "data-since": r.ts });
      const body = h("div", { class: "grp-body" });
      const el = h("div", { class: "grp open" + (fresh ? " new" : "") },
        h("button", { class: "grp-head", "aria-expanded": "true", onclick: () => {
          el.classList.toggle("open"); g.touched = true;
          el.firstElementChild.setAttribute("aria-expanded", el.classList.contains("open"));
        } }, st, h("span", { class: "t" }, r.text, res), when, h("span", { class: "chev" }, icon("chev"))),
        body);
      const g = { el, st, res, when, body, run: r.run_id, product: r.product, step: r.step, start: r.ts, status: "run", touched: false, count: 0 };
      this.groups.push(g);
      if (this.groups.length > 300) this.groups.shift();
      return g;
    }
    finish(g, status, r) {
      g.status = status;
      g.st.className = "st " + status;
      g.st.replaceChildren(icon(status === "ok" ? "check" : status === "err" ? "x" : "clock"));
      if (r && r.text) g.res.textContent = `: ${r.text}`;
      g.when.removeAttribute("data-since");
      g.when.textContent = r ? dur(new Date(r.ts) - new Date(g.start)) : "";
      if (!g.touched) g.el.classList.toggle("open", status === "err");
      if (this.cur === g) this.cur = null;
    }
    close(status) { if (this.cur) this.finish(this.cur, status, null); }
    markLive() {
      const live = S.state && S.state.run.live;
      for (const g of this.groups) {
        if (g.status === "run" && !live) {
          g.status = "idle"; g.st.className = "st idle"; g.st.replaceChildren(icon("dash"));
          g.when.removeAttribute("data-since"); g.when.textContent = "stopped";
          if (this.cur === g) this.cur = null;
        }
      }
    }
    line(r, fresh) {
      const kind = { ai_start: "ai", ai_done: "ai", warn: "warn", error: "err", wait: "wait" }[r.kind] || "";
      const cost = r.kind === "ai_done" ? h("span", { class: "cost", text: r.cost_usd ? money(r.cost_usd) : "no cost" }) : null;
      const prod = !this.product && r.product && !r.run_id ? h("span", { class: "faint" }, ` (${r.product})`) : null;
      return h("div", { class: `line ${kind}${fresh ? " new" : ""}` },
        h("span", { class: "glyph " + kind }),
        h("span", { class: "t" }, r.kind === "product_start" ? h("b", { text: r.text }) : r.text, prod,
          r.detail && r.kind !== "ai_start" ? h("span", { class: "det", text: r.detail }) : null),
        cost, h("span", { class: "when", text: clock(r.ts) }));
    }
  }

  // ------------------------------------------------------------------ pages
  function pageSetup(root) {
    crumb({ text: "Welcome" });
    const input = h("input", { type: "password", placeholder: "sk-ant-…", autocomplete: "off", spellcheck: "false", "aria-label": "Anthropic API key" });
    const msg = h("p", { class: "small muted" });
    const save = h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Testing the key…", async () => {
      msg.className = "small muted"; msg.textContent = "";
      try {
        const r = await post("/api/key", { key: input.value, test: true });
        toast(`Key saved in ${r.store}`);
        input.value = "";
      } catch (err) { msg.className = "small"; msg.style.color = "var(--err)"; msg.textContent = err.message; }
    }) }, "Test and save key");
    root.append(h("div", { class: "setup" },
      h("h1", { text: "Connect your Anthropic account" }),
      h("p", { class: "lead", text: "The agent uses your own Anthropic API key to sort keywords and write drafts. Paste it once; you won't need to again." }),
      h("label", { class: "field" }, h("span", { text: "API key" }), input,
        h("small", {}, "In the Claude Console, choose Get API key, then copy it here.")),
      h("div", { class: "actions" }, save,
        h("button", { class: "btn ghost", onclick: () => { store.set("skipKey", "1"); route(); } }, "Skip for now")),
      msg,
      h("ul", { class: "promise" },
        h("li", {}, icon("shield"), `Stored in ${S.state.key.secure_store ? S.state.key.store_name : "your .env file"} on this PC. It never appears on screen again.`),
        h("li", {}, icon("shield"), `Sent only to api.anthropic.com. ${hostsLine()}`),
        h("li", {}, icon("shield"), `Spending stops before it could pass $${S.state.budget.limit.toFixed(0)}. A test costs well under a cent.`))));
    input.addEventListener("keydown", e => { if (e.key === "Enter") save.click(); });
    input.focus();
    S.live = () => { if (S.state.key.set) route(); };
  }

  function focusProduct() {
    const st = S.state; const run = st.run;
    if (run.live && run.product) { const p = st.products.find(x => x.slug === run.product); if (p) return p; }
    const ok = st.products.filter(p => !p.error);
    return ok.find(p => p.state === "waiting_user") || ok.find(p => p.state === "failed" || p.state === "retry_later")
      || ok.find(p => p.next) || ok[0] || null;
  }

  function spendingPanel() {
    const b = S.state.budget;
    const pct = Math.min(100, 100 * b.total / b.limit), dpct = Math.min(100, 100 * b.day / b.day_limit);
    const meter = p => { const i = h("i"); i.style.width = p.toFixed(1) + "%"; return h("div", { class: "meter" + (p >= 90 ? " err" : p >= 80 ? " warn" : "") }, i); };
    return h("div", { class: "panel" },
      h("div", { class: "panel-head" }, h("h3", { text: "AI spending" }), h("a", { href: "#/settings", class: "small" }, "Limits")),
      h("div", { class: "big-num num", text: money(b.total) }),
      h("div", { class: "muted small", text: `of your ${money(b.limit)} limit. ${money(Math.max(0, b.limit - b.total))} left.` }),
      meter(pct),
      h("div", { class: "meter-label" }, h("span", { text: `Today ${money(b.day)}` }), h("span", { text: `daily limit ${money(b.day_limit)}` })),
      meter(dpct),
      b.by_model.length ? h("ul", { class: "model-list" }, b.by_model.map(m =>
        h("li", {}, h("span", {}, h("b", { text: m.name }), ` ${plural(m.calls, "call")}`), h("span", { class: "num", text: money(m.usd) })))) : null);
  }

  function needsPanel() {
    const st = S.state;
    const items = [];
    if (!st.key.set) items.push(h("li", {}, h("div", { class: "what" }, h("b", { text: "Add your API key" }),
      h("span", { class: "muted small", text: "Needed for sorting keywords and writing drafts" })), h("a", { class: "btn small", href: "#/settings" }, "Settings")));
    for (const it of st.inbox || []) {
      const sel = h("select", { style: "width:auto;max-width:220px", "aria-label": `Product for ${it.name}` }, h("option", { value: "", text: "Choose a product" }),
        st.products.map(p => h("option", { value: p.slug, text: p.product_name || p.slug })));
      sel.value = S.inboxPick[it.id] || "";   // the panel is redrawn when the inbox changes; keep the seller's choice
      sel.addEventListener("change", () => { S.inboxPick[it.id] = sel.value; });
      items.push(h("li", {}, h("div", { class: "what" }, h("b", { text: `New file: ${it.name}` }),
        h("span", { class: "muted small", text: `${it.kind_name}, ${it.rows} keywords, found in your Downloads folder` })),
        h("div", { class: "actions", style: "margin:0;flex-wrap:nowrap" }, sel,
          h("button", { class: "btn small", onclick: async e => { if (!sel.value) { toast("Choose a product first", true); return; }
            await busy(e.currentTarget, "Adding…", async () => { try { await post("/api/inbox", { id: it.id, slug: sel.value }); toast("Added"); } catch (err) { toast(err.message, true); } }); } }, "Add"),
          h("button", { class: "btn small ghost", onclick: e => busy(e.currentTarget, "Ignoring…", async () => {
            try { await post("/api/inbox", { id: it.id, slug: null }); toast("Ignored"); } catch (err) { toast(err.message, true); } }) }, "Ignore"))));
    }
    for (const p of st.products) {
      if (p.error || !p.next || p.next.action === "run") continue;
      items.push(h("li", {}, h("div", { class: "what" }, h("b", { text: p.next.text }), h("span", { class: "muted small", text: p.product_name })),
        nextButton(p, { ...p.next, text: "Open" }, true)));
    }
    return h("div", { class: "panel" },
      h("div", { class: "panel-head" }, h("h3", { text: "Waiting for you" })),
      items.length ? h("ul", { class: "todo" }, items) : h("p", { class: "empty", text: "Nothing right now. The agent tells you here when it needs a decision." }));
  }

  function checklistPanel() {
    const items = S.state.checklist || [];
    const done = items.filter(i => i.done).length;
    if (!items.length || done === items.length || store.get("hideChecklist") === "1") return null;
    const next = items.find(i => !i.done);
    const pct = Math.round(100 * done / items.length);
    const bar = h("i"); bar.style.width = pct + "%";
    return h("div", { class: "panel getting-started" },
      h("div", { class: "panel-head" }, h("h3", { text: "Getting started" }),
        h("button", { class: "btn small ghost", onclick: () => { store.set("hideChecklist", "1"); route(); } }, "Hide")),
      h("div", { class: "meter-label" }, h("span", { text: `${done} of ${items.length} done` })),
      h("div", { class: "meter" }, bar),
      h("ol", { class: "checklist-steps" }, items.map(i => h("li", { class: i.done ? "done" : i === next ? "next" : null },
        h("span", { class: "st " + (i.done ? "ok" : "idle") }, icon(i.done ? "check" : "dash")),
        i.done ? h("span", { class: "muted", text: i.text }) : h("a", { href: i.href, text: i.text }),
        i === next ? h("span", { class: "tag clay small-tag", text: "Next" }) : null))));
  }

  function pageHome(root) {
    crumb({ text: "Home" });
    const st = S.state;
    const head = h("div", { class: "page-head" });
    const trackBox = h("div");
    const checkBox = h("div");
    let checkSig = "";
    const cols = h("div", { class: "cols" });
    const feedEl = h("div", { class: "feed" });
    root.append(head, checkBox, trackBox, cols,
      h("div", { class: "panel", style: "margin-top:18px" },
        h("div", { class: "panel-head" }, h("h3", { text: "Live activity" }), h("a", { href: "#/activity", class: "small" }, "All activity")),
        feedEl));
    S.feeds.add(new Feed(feedEl, { limit: 60 }));
    let spend = null, needs = null, needsSig = "";
    const draw = () => {
      const s = S.state;
      const last = s.run.last_run;
      head.replaceChildren(h("div", {}, h("h1", { text: greeting() }),
        h("p", { text: s.products.length ? `${plural(s.products.length, "product")}. ` + (s.run.live ? "The agent is working now." :
          last && last.finished_at ? `Last run finished ${shortTime(last.finished_at)}.` : "No runs yet.")
          + (autoOn(s) ? " Auto mode is on, so it only stops for things it can't do by itself." : "") : "Let's add your first product." })));
      const p = focusProduct();
      trackBox.replaceChildren(p ? tracker(p) : h("div", { class: "panel" },
        h("h2", { text: "Add your first product" }),
        h("p", { class: "muted", text: "Tell the agent about one product: brand, store and what it is. It takes about five minutes." }),
        h("a", { class: "btn primary", href: "#/new" }, "New product")));
      const cl = checklistPanel();
      const csig = JSON.stringify(s.checklist || []) + store.get("hideChecklist");
      if (csig !== checkSig) { checkSig = csig; checkBox.replaceChildren(cl); }
      const sp = spendingPanel();
      if (spend) spend.replaceWith(sp); else cols.append(sp);
      spend = sp;
      // "Waiting for you" holds the inbox product pickers: redraw it only when what it lists changed, and never
      // while the seller has a picker open (focused), or the open list would close under their mouse.
      const sig = JSON.stringify([s.key.set, s.inbox || [], s.products.map(p => [p.slug, p.product_name, p.error || "", p.next])]);
      const a = document.activeElement;
      const picking = needs && a && a.tagName === "SELECT" && needs.contains(a);
      if (!needs || (sig !== needsSig && !picking)) {
        const np = needsPanel();
        if (needs) needs.replaceWith(np); else cols.append(np);
        needs = np; needsSig = sig;
      }
      tick();
    };
    draw();
    S.live = draw;
  }

  function pageProducts(root) {
    crumb({ text: "Products" });
    const box = h("div");
    root.append(h("div", { class: "page-head" }, h("div", {}, h("h1", { text: "Products" }),
      h("p", { text: "One card per product. Each has its own keywords, drafts and history." })),
      h("div", { class: "actions", style: "margin:0" },
        h("a", { class: "btn", href: "/api/export/approved.csv", title: "One row per product, ready to copy into Amazon's upload template" }, "Download approved listings"),
        h("a", { class: "btn primary", href: "#/new" }, "New product"))), box);
    const draw = () => {
      const ps = S.state.products;
      if (!ps.length) { box.replaceChildren(h("div", { class: "panel" }, h("p", { class: "empty", text: "No products yet." }))); return; }
      box.replaceChildren(h("div", { class: "panel" }, h("table", { class: "rows" },
        h("thead", {}, h("tr", {}, ["Product", "Store", "Progress", "Status", ""].map(t => h("th", { text: t })))),
        h("tbody", {}, ps.map(p => p.error ? h("tr", {}, h("td", { text: p.slug }), h("td", { colspan: "4", class: "muted", text: p.error })) :
          h("tr", { class: "click", onclick: e => { if (!e.target.closest("a,button")) location.hash = `#/product/${p.slug}`; } },
            h("td", {}, h("b", { text: p.product_name }), h("div", { class: "muted small", text: p.brand })),
            h("td", { text: p.store }),
            h("td", {}, miniTrack(p), h("div", { class: "faint small", text: `${p.done_steps} of 10` })),
            h("td", { class: "muted", text: p.message }),
            h("td", {}, p.next ? nextButton(p, p.next, true) : h("span", { class: "tag ok" }, "Up to date"))))))));
    };
    draw(); S.live = draw;
  }

  // ---------------- product page
  async function pageProduct(root, slug, tab) {
    const gen = S.gen;   // if the seller moves to another page while this loads, don't touch the new page
    let d;
    try { d = await api(`/api/products/${encodeURIComponent(slug)}`); }
    catch (e) {
      if (gen !== S.gen) return;
      const failed = h("div", { class: "panel" }, h("p", { text: e.message }));
      root.append(failed);
      return storeFixer(failed, slug, gen);
    }
    if (gen !== S.gen) return;
    crumb({ text: "Products", href: "#/products" }, { text: d.card.product_name });
    const tabs = [["overview", "Overview"], ["files", "Keyword files"], ["keywords", "Keywords"], ["drafts", "Drafts"], ["history", "History"], ["card", "Product card"]];
    const trackBox = h("div");
    const body = h("div");
    const note = h("div", { class: "refresh-note", role: "status", hidden: true },
      h("span", { text: "New results are ready. Save your changes first, or press Refresh to see them now." }));
    root.append(
      h("div", { class: "page-head" }, h("div", {}, h("h1", { text: d.card.product_name }),
        h("p", { text: `${d.card.brand} on ${d.card.store}, written in ${d.summary.language_name}` })),
        h("button", { class: "btn", disabled: S.state.run.live ? true : null, onclick: e => busy(e.currentTarget, "Starting…", () => startRun(slug)) }, icon("play"), "Run this product")),
      trackBox,
      h("nav", { class: "tabs" }, tabs.map(([k, t]) => h("a", { href: `#/product/${slug}/${k}`, class: k === tab ? "on" : null, text: t }))),
      note, body);
    const sig = () => { const p = S.state.products.find(x => x.slug === slug); return p ? p.steps.map(s => s.status).join() + p.latest_version : ""; };
    let lastSig = sig();
    const drawTracker = () => { const p = S.state.products.find(x => x.slug === slug); if (p) trackBox.replaceChildren(tracker(p, { title: false })); tick(); };
    drawTracker();
    const tabsFn = { overview: tabOverview, files: tabFiles, keywords: tabKeywords, drafts: tabDrafts, history: tabHistory, card: tabCard };
    // Anything typed or chosen in the tab (or an editor opened) marks it unsaved: new results then wait behind
    // the "Refresh" note instead of wiping the seller's input. Saving or Refresh reloads and clears the mark.
    // A file picker isn't unsaved input: the file is sent at once (or refused when too big).
    const markDirty = e => { if (e.target.type !== "file") body.dataset.dirty = "1"; };
    body.addEventListener("input", markDirty);
    body.addEventListener("change", markDirty);
    // Live updates can start a reload while another is still loading: only the newest one draws, and a tab that
    // loads more by itself (Keywords) checks current() after its await, so it never adds a second copy.
    let loads = 0, drawn = 0;
    const showTab = () => {
      const mine = ++drawn;
      const current = () => mine === drawn && gen === S.gen;
      (tabsFn[tab] || tabOverview)(body, d, slug, reload, current);
    };
    const reload = async () => {
      const mine = ++loads;
      let nd;
      try { nd = await api(`/api/products/${encodeURIComponent(slug)}`); }
      catch (e) { if (gen === S.gen && mine === loads) toast(e.message, true); return; }
      if (gen !== S.gen || mine !== loads) return;   // left the page, or a newer reload is on its way
      d = nd; delete body.dataset.dirty; note.hidden = true;
      body.replaceChildren();
      showTab();
    };
    note.append(h("button", { class: "btn small", onclick: e => busy(e.currentTarget, "Loading…", reload) }, "Refresh"));
    showTab();
    S.live = () => {
      drawTracker();
      const now = sig();
      if (now !== lastSig) {
        lastSig = now;
        if (body.dataset.dirty) note.hidden = false; else reload();
      }
    };
  }

  function stepList(d, slug, reload) {
    const names = { card: "Product card", seeds: "Seed search terms", files: "Keyword files", import: "Read files",
      relevance: "Check keyword fit", score: "Score keywords", plan: "Group by shopper intent", write: "Write 3 drafts",
      review: "Final review", approval: "Your approval" };
    return h("table", { class: "rows" }, h("tbody", {}, d.summary.steps.map(st => {
      const cls = st.status === "done" ? "ok" : st.status === "waiting_user" ? "wait" : (st.status === "failed" || st.status === "retry_later") ? "err" : "idle";
      return h("tr", {},
        h("td", { style: "width:28px" }, h("span", { class: "st " + cls }, icon(cls === "ok" ? "check" : cls === "err" ? "x" : cls === "wait" ? "clock" : "dash"))),
        h("td", { style: "width:200px" }, names[st.name]),
        h("td", { class: "muted", text: st.message || (st.status === "not_started" ? "Not started" : st.status.replace("_", " ")) }),
        h("td", { style: "width:90px;text-align:right" }, cls === "err" ? h("button", { class: "btn small", onclick: e => busy(e.currentTarget, "…", async () => {
          try { await post(`/api/products/${slug}/retry`, { step: st.name }); toast("Will retry on the next run"); reload(); }
          catch (err) { toast(err.message, true); }
        }) }, "Retry") : null));
    })));
  }

  function tabOverview(body, d, slug, reload) {
    const p = d.summary;
    if (d.missing.length) body.append(h("div", { class: "panel" }, h("h3", { text: "The product card needs a few things" }),
      h("ul", {}, d.missing.map(m => h("li", { class: "muted", text: m }))), h("a", { class: "btn primary", href: `#/product/${slug}/card` }, "Edit the product card")));
    body.append(qualityPanel(d));
    const seedsWaiting = p.steps.find(s => s.name === "seeds").status !== "done" && !d.missing.length;
    if (seedsWaiting || !d.card.seed_words.length) body.append(seedsEditor(d, slug, reload));
    else body.append(h("div", { class: "panel" }, h("div", { class: "panel-head" }, h("h3", { text: "Seed search terms" }),
      h("button", { class: "btn small ghost", onclick: () => { body.dataset.dirty = "1"; body.replaceChildren(seedsEditor(d, slug, reload)); } }, "Change")),
      h("div", { class: "seeds" }, d.card.seed_words.map(s => h("span", { class: "tag", text: s })))));
    body.append(h("div", { class: "panel" }, h("h3", { text: "Steps" }), stepList(d, slug, reload)),
      h("p", { class: "faint small", style: "margin-top:14px", text: `Files for this product are in ${d.folder}` }));
  }

  function seedsEditor(d, slug, reload) {
    const chosen = new Set(d.card.seed_words.length ? d.card.seed_words : d.seed_suggestions.map(s => s.term));
    const list = h("div", { class: "seeds" });
    const all = () => [...new Set([...d.seed_suggestions.map(s => s.term), ...d.card.seed_words, ...chosen])];
    const draw = () => list.replaceChildren(...all().map(t => {
      const why = (d.seed_suggestions.find(s => s.term === t) || {}).why;
      return h("label", { class: "seed" + (chosen.has(t) ? " on" : ""), title: why || "" },
        h("input", { type: "checkbox", checked: chosen.has(t) ? true : null, onchange: e => { e.target.checked ? chosen.add(t) : chosen.delete(t); draw(); } }), t);
    }));
    draw();
    const add = h("input", { type: "text", placeholder: "Add your own, e.g. steel water bottle", style: "flex:1;width:auto;min-width:220px" });
    const addIt = () => { const v = add.value.trim(); if (v) { chosen.add(v); add.value = ""; draw(); } };
    add.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); addIt(); } });
    return h("div", { class: "panel" },
      h("h3", {}, "Choose seed search terms", tip("Seed search terms")),
      h("p", { class: "muted", text: "These are the words you'll type into Product Opportunity Explorer and Top Search Terms. Click to keep or drop." }),
      list,
      h("div", { class: "actions" }, add, h("button", { class: "btn", onclick: addIt }, "Add")),
      h("div", { class: "actions", style: "margin-top:14px" },
        h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Saving…", async () => {
          try { await post(`/api/products/${slug}/seeds`, { seeds: [...chosen] }); toast("Seed terms saved. Run the agent to get your download checklist."); reload(); }
          catch (err) { toast(err.message, true); }
        }) }, "Save seed terms"),
        h("button", { class: "btn", disabled: S.state.key.set ? null : true, onclick: e => busy(e.currentTarget, "Asking Sonnet…", async () => {
          try { const r = await post(`/api/products/${slug}/seeds/suggest`); d.seed_suggestions = r.seeds; r.seeds.forEach(s => chosen.add(s.term)); draw();
            list.dispatchEvent(new Event("change", { bubbles: true })); }   // new choices not saved yet: the tab keeps them
          catch (err) { toast(err.message, true); }
        }) }, "Suggest with AI"),
        h("span", { class: "faint small", text: "Suggestions cost about a cent." })));
  }

  function tabFiles(body, d, slug, reload) {
    const input = h("input", { type: "file", multiple: true, accept: ".csv,.tsv,.txt,.xlsx,.xlsm", hidden: true });
    let kind = "poe";
    const send = async files => {
      let sent = 0;
      for (const f of files) {
        if (f.size > MAX_UPLOAD) { toast(`${f.name}: ${TOO_BIG}`, true); continue; }   // don't send it at all
        sent++;
        try {
          await api(`/api/products/${slug}/files?kind=${kind}&name=${encodeURIComponent(f.name)}`, { body: f, raw: true, method: "POST" });
          toast(`Added ${f.name}`);
        } catch (e) { toast(`${f.name}: ${e.message}`, true); }
      }
      if (sent) reload();
    };
    input.addEventListener("change", () => { const files = [...input.files]; input.value = ""; send(files); });
    const drops = Object.entries(d.file_kinds).map(([k, label]) => {
      const n = d.files.filter(f => f.kind === k).length;
      const el = h("button", { class: "drop", onclick: () => { kind = k; input.click(); } },
        icon("upload"), h("b", { text: label }), h("span", { class: "muted small", text: n ? `${plural(n, "file")} added` : "Drop files here or click to choose" }));
      el.addEventListener("dragover", e => { e.preventDefault(); el.classList.add("over"); });
      el.addEventListener("dragleave", () => el.classList.remove("over"));
      el.addEventListener("drop", e => { e.preventDefault(); el.classList.remove("over"); kind = k; send([...e.dataTransfer.files]); });
      return el;
    });
    body.append(
      h("div", { class: "section" }, h("h2", { text: "Add your downloads" }),
        h("p", { class: "lead", text: "Download these from Seller Central yourself, then add them here. The agent never logs in to Amazon." }),
        h("div", { class: "drops" }, drops), input),
      d.files.length ? h("div", { class: "panel" }, h("table", { class: "rows" },
        h("thead", {}, h("tr", {}, ["File", "Type", "Size", "Added", ""].map(t => h("th", { text: t })))),
        h("tbody", {}, d.files.map(f => h("tr", {}, h("td", { text: f.name }), h("td", { class: "muted", text: d.file_kinds[f.kind] || f.kind }),
          h("td", { class: "muted num", text: `${Math.max(1, Math.round(f.size / 1024))} KB` }), h("td", { class: "muted", text: f.modified.replace("T", " ") }),
          h("td", { style: "text-align:right;white-space:nowrap" }, h("button", { class: "btn small ghost",
            onclick: e => busy(e.currentTarget, "Reading…", () => fileCheck(slug, f, reload)) }, "Check"),
            h("button", { class: "btn small ghost danger", onclick: () => modal("Remove this file?",
            h("p", { class: "muted", text: `${f.name} is removed from this product. Keywords from it drop out on the next run.` }),
            [{ text: "Cancel" }, { text: "Remove", cls: "primary", busy: "Removing…", run: async close => { await post(`/api/products/${slug}/files/delete`, { path: f.path }); close(); toast("Removed"); reload(); } }]) }, "Remove")))))),
        h("p", { class: "faint small", style: "margin:10px 0 0", text: "Press Check to see what the agent reads from a file, and pick the columns yourself if it guessed wrong." })) : null,
      S.state.amazon.connected ? h("div", { class: "panel" }, h("h3", { text: "Get it from Amazon" }),
        d.store_problem || !d.card.store
          // blank or unknown store: brand_analytics_api is false then too, but the fix is the store, not a download
          ? [h("p", { class: "muted", text: d.card.store
              ? `"${d.card.store}" isn't an Amazon store the agent knows, so it can't ask Amazon for this product. Fix the store on the product card first.`
              : "Choose this product's Amazon store on the product card first, so the agent knows which store to ask." }),
            h("a", { class: "btn", href: `#/product/${slug}/card` }, "Edit the product card")]
          : d.brand_analytics_api === false
          // Amazon's API has no Brand Analytics reports for this store: asking would only fail.
          ? h("p", { class: "muted", text: `Amazon doesn't offer Search Query Performance for ${d.card.store} through its connection for apps, so the agent can't fetch it here. If Seller Central lets you download the report, add the file above.` })
          : [h("p", { class: "muted", text: d.card.asin ? "Fetch last week's Search Query Performance for your ASIN now (it also happens weekly by itself)." : "Add your ASIN on the Product card tab to fetch Search Query Performance from Amazon." }),
            d.card.asin ? h("button", { class: "btn", onclick: e => busy(e.currentTarget, "Asking Amazon…", async () => {
              try { const r = await post(`/api/products/${slug}/sqp/fetch`); toast(`Got ${r.rows} searches from Amazon`); reload(); } catch (err) { toast(err.message, true); } }) }, "Get Search Query Performance") : null]) : null,
      businessReportPanel(slug, reload),
      h("div", { class: "panel" }, h("h3", { text: "What to download" }),
        d.checklist ? h("div", { class: "checklist", text: d.checklist }) : h("p", { class: "muted", text: "Save your seed search terms on the Overview tab and run the agent. It then writes a step-by-step download list here." })));
  }

  async function fileCheck(slug, f, reload) {
    const gen = S.gen;
    let info;
    try { info = await api(`/api/products/${slug}/inspect?path=${encodeURIComponent(f.path)}`); }
    catch (e) { if (gen === S.gen) toast(e.message, true); return; }
    if (gen !== S.gen) return;   // the seller went to another page while the file was read
    const box = h("div", { class: "file-check" });
    const pick = { header_row: null, term: 0, volume: null, sfr: null };
    const colSelect = (key, allowNone) => {
      const sel = h("select", {}, allowNone ? h("option", { value: "", text: "None" }) : null,
        info.columns.map(c => h("option", { value: String(c.index), text: `${c.name || "Column " + (c.index + 1)}` })));
      sel.value = pick[key] === null || pick[key] === undefined ? "" : String(pick[key]);
      sel.addEventListener("change", () => { pick[key] = sel.value === "" ? null : Number(sel.value); });
      return sel;
    };
    const draw = () => {
      const det = info.detected;
      Object.assign(pick, { header_row: det.header_row, term: det.term ?? 0, volume: det.volume, sfr: det.sfr });
      const role = i => i === det.term ? "Keywords" : i === det.volume ? "Search volume" : i === det.sfr ? "Search rank" : "";
      const hdr = h("input", { type: "number", min: "1", max: "40", value: det.header_row === null ? "" : String(det.header_row + 1),
        placeholder: "None (plain list)", style: "width:150px" });
      hdr.addEventListener("input", () => { pick.header_row = hdr.value ? Number(hdr.value) - 1 : null; });
      box.replaceChildren(
        info.mapping_problem ? h("p", { class: "warn-text", text: info.mapping_problem }) : null,
        h("p", { class: det.guessed ? "warn-text" : "muted", text: det.guessed
          ? "The agent couldn't find a 'Search term' heading and guessed the keyword column. Check it below."
          : info.mapping ? "You chose these columns for this file." : `The agent reads ${info.rows.toLocaleString()} keywords from this file.` }),
        h("div", { class: "table-scroll" }, h("table", { class: "rows" },
          h("thead", {}, h("tr", {}, ["Column", "First values", "Read as"].map(t => h("th", { text: t })))),
          h("tbody", {}, info.columns.slice(0, 20).map(c => h("tr", {},
            h("td", { text: c.name || `Column ${c.index + 1}` }),
            h("td", { class: "muted small", text: c.samples.filter(Boolean).slice(0, 3).join("  ·  ") }),
            h("td", {}, role(c.index) ? h("span", { class: "tag clay", text: role(c.index) }) : null)))))),
        h("div", { class: "grid2" },
          h("label", { class: "field" }, h("span", { text: "Keyword column" }), colSelect("term", false)),
          h("label", { class: "field" }, h("span", { text: "Heading row number" }), hdr,
            h("small", { text: "Leave empty if the file is a plain list without headings." })),
          h("label", { class: "field" }, h("span", { text: "Search volume column" }), colSelect("volume", true)),
          h("label", { class: "field" }, h("span", { text: "Search rank column" }), colSelect("sfr", true))),
        h("div", {}, h("div", { class: "lbl", text: `First keywords it will read (${info.rows.toLocaleString()} in total)` }),
          info.sample_terms.length ? h("div", { class: "seeds" }, info.sample_terms.map(t => h("span", { class: "tag", text: t })))
            : h("p", { class: "warn-text", text: "No keywords found with these settings." })));
    };
    draw();
    // busy: disabled while saving, so a double click can't send twice. An error shows inside this dialog.
    modal(`Check ${f.name}`, box, [
      { text: "Close" },
      info.mapping ? { text: "Use automatic", busy: "Saving…", run: async close => {
        await post(`/api/products/${slug}/files/mapping`, { path: f.path, mapping: null }); close(); toast("Back to automatic reading"); reload(); } } : null,
      { text: "Try these columns", cls: "primary", busy: "Checking…", run: async () => {
        info = await post(`/api/products/${slug}/files/mapping`, { path: f.path, mapping: pick }); draw(); toast("Saved. The next run reads the file this way."); } },
    ].filter(Boolean));
  }

  function qualityPanel(d) {
    const q = d.quality;
    if (!q || !(q.alarms || []).length) return null;
    const lv = { warn: ["warn", "alert", "Check"], info: ["", "dash", "Note"], err: ["err", "x", "Problem"] };
    return h("div", { class: "panel" },
      h("div", { class: "panel-head" }, h("h3", { text: "Things to check" }),
        h("span", { class: "faint small", text: q.checked_at ? `Checked ${shortTime(q.checked_at)}` : "" })),
      h("ul", { class: "alarms" }, q.alarms.map(a => {
        const [cls, ic, word] = lv[a.level] || lv.info;
        const text = String(a.text || "");
        return h("li", {}, h("span", { class: "st " + (cls || "idle") }, icon(ic)),
          h("div", {}, h("b", { text: `${word}: ${text.charAt(0).toUpperCase()}${text.slice(1)}` }), h("div", { class: "muted small", text: a.fix || "" })));
      })));
  }

  function businessReportPanel(slug, reload) {
    const day = h("input", { type: "date", value: localDay(), style: "width:170px" });
    const file = h("input", { type: "file", accept: ".csv,.xlsx,.tsv,.txt", hidden: true });
    const choose = h("button", { class: "btn", onclick: () => file.click() }, icon("upload"), "Choose the report");
    file.addEventListener("change", async () => {
      const f = file.files[0]; if (!f) return;
      file.value = "";
      if (f.size > MAX_UPLOAD) { toast(TOO_BIG, true); return; }   // don't send it at all
      // The button is disabled while the report uploads, so a second one can't be sent on top.
      await busy(choose, "Adding the report…", async () => {
        try {
          const r = await api(`/api/products/${slug}/business_report?date=${encodeURIComponent(day.value)}&name=${encodeURIComponent(f.name)}`, { body: f, raw: true, method: "POST" });
          toast(`Saved: ${r.values.sessions ?? "?"} sessions, ${r.values.units_ordered ?? "?"} units`); reload();
        } catch (e) { toast(e.message, true); }
      });
    });
    return h("div", { class: "panel" }, h("h3", { text: "Add a Business Report" }),
      h("p", { class: "muted", text: "Seller Central > Reports > Business Reports > Detail Page Sales and Traffic by Child Item. Download it as CSV; the agent copies your sessions, units and conversion into History." }),
      h("div", { class: "actions" }, h("span", {}, "Report period ends on"), day, choose, file));
  }

  const FIT = { exact: ["ok", "Exact fit"], close: ["ok", "Close fit"], loose: ["warn", "Partial"], unrelated: ["", "Doesn't fit"],
    wrong_attribute: ["err", "Misleading"], unjudged: ["", "Not checked"] };
  const fitTag = l => FIT[l] || ["", l];

  async function tabKeywords(body, d, slug, reload, current) {
    let data;
    try { data = await api(`/api/products/${encodeURIComponent(slug)}/keywords`); }
    catch (e) { if (current()) body.append(h("div", { class: "panel" }, h("p", { text: e.message }))); return; }
    if (!current()) return;   // the tab was drawn again (or the page left) while this loaded
    if (!data.keywords.length) {
      body.append(h("div", { class: "panel" }, h("p", { class: "empty", text: "No keywords yet. Add keyword files, then run the agent." })));
      return;
    }
    const all = data.keywords;
    let choices = { pin: data.choices.pin || [], block: data.choices.block || [] };
    const ui = { q: "", show: store.get("kwShow") || "all", sort: "score", dir: -1, limit: 200 };
    const isMisleading = k => k.label === "wrong_attribute";
    const FILTERS = [
      ["all", "All", () => true], ["used", "Used", k => k.used], ["not", "Not used", k => !k.used],
      ["pinned", "Pinned", k => choices.pin.includes(k.norm)], ["blocked", "Blocked", k => choices.block.includes(k.norm)],
      ["misleading", "Misleading", isMisleading], ["brand", "Other brands", k => !!k.brand],
    ];
    const search = h("input", { type: "search", placeholder: "Search keywords", "aria-label": "Search keywords", class: "grow" });
    const filterBox = h("div", { class: "seg-ctl", role: "group", "aria-label": "Show" });
    const count = h("span", { class: "muted small" });
    const pending = h("div");
    const tbody = h("tbody");
    const more = h("div", { class: "actions" });
    const COLS = [["term", "Keyword"], ["label", "Fit", "Fit"], ["volume", "Search volume", "Search volume"],
      ["sfr", "Search rank", "Search rank"], ["score", "Score", "Score"], ["used", "Used?"], [null, ""]];
    const headRow = h("tr");
    const rank = { exact: 5, close: 4, loose: 3, unjudged: 2, unrelated: 1, wrong_attribute: 0 };
    const val = (k, col) => col === "volume" ? (k.volume ?? k.sqp_volume ?? null) : col === "label" ? rank[k.label] ?? 0
      : col === "used" ? (k.used ? 1 : 0) : col === "term" ? k.term : k[col];
    const drawHead = () => headRow.replaceChildren(...COLS.map(([key, text, term]) => {
      if (!key) return h("th", { text: "" });
      const on = ui.sort === key;
      return h("th", { "aria-sort": on ? (ui.dir > 0 ? "ascending" : "descending") : null },
        h("button", { class: "sort" + (on ? " on" : ""), type: "button", onclick: () => {
          if (ui.sort === key) ui.dir = -ui.dir; else { ui.sort = key; ui.dir = key === "term" || key === "sfr" ? 1 : -1; }
          ui.limit = 200; draw();
        } }, text, on ? (ui.dir > 0 ? " ↑" : " ↓") : ""), term ? tip(term) : null);
    }));
    const markPending = () => {
      pending.replaceChildren(h("div", { class: "banner soft" }, icon("clock"), h("div", { class: "t" },
        h("b", { text: "Your changes apply on the next run" }),
        h("span", { text: "Rescoring is free. Drafts are rewritten only if the top keywords change." })),
        h("button", { class: "btn small primary", disabled: S.state.run.live ? true : null,
          onclick: e => busy(e.currentTarget, "Starting…", () => startRun(slug)) }, "Run this product")));
    };
    const choose = async (k, action, btn) => {
      try {
        const r = await busy(btn, "…", () => post(`/api/products/${slug}/keywords/choice`, { norm: k.norm, action }));
        if (!current()) return;   // saved; the tab was drawn again meanwhile and shows it
        choices = r.choices; markPending(); draw();
      } catch (e) { toast(e.message, true); }
    };
    const row = k => {
      const [c, t] = fitTag(k.label);
      const pinned = choices.pin.includes(k.norm), blocked = choices.block.includes(k.norm);
      // A pin a hard rule refused (other brand, misleading, ASIN, number not in the card) stays unused: say why.
      const refused = pinned && !blocked && !!k.pin_refused;
      const changed = (pinned !== !!k.pinned && !refused) || blocked !== !!k.blocked;
      const second = k.second && k.ai_label && k.second !== k.ai_label ? `First check said ${fitTag(k.ai_label)[1].toLowerCase()}, second said ${fitTag(k.second)[1].toLowerCase()}` : "";
      return h("tr", { class: blocked ? "dim" : null },
        h("td", {}, h("span", { text: k.term }),
          refused ? h("span", { class: "tag warn small-tag", title: k.why || null, text: "Pinned, but not allowed" })
            : pinned ? h("span", { class: "tag clay small-tag", text: changed ? "Pinned (next run)" : "Pinned" }) : null,
          blocked ? h("span", { class: "tag small-tag", text: changed ? "Blocked (next run)" : "Blocked" }) : null,
          k.in_plan && !pinned ? h("span", { class: "tag small-tag", title: "Planned for the title", text: "Title plan" }) : null),
        h("td", {}, h("span", { class: "tag " + c, text: t, title: second || null }), second ? h("span", { class: "faint small", text: " 2nd look" }) : null),
        h("td", { class: "num muted", text: k.volume ? k.volume.toLocaleString() : (k.sqp_volume ? `${k.sqp_volume.toLocaleString()}/wk` : "") }),
        h("td", { class: "num muted", text: k.sfr ? k.sfr.toLocaleString() : "" }),
        h("td", { class: "num", text: k.score ? k.score.toFixed(2) : "0" }),
        h("td", { class: "why" }, k.used ? h("span", { class: "tag clay", text: "Used" }) : h("span", { class: "faint small", text: k.why || (k.eligible ? "fit too loose for the listing" : "") }),
          (k.signals || []).length ? h("div", { class: "faint small", text: k.signals.join("; ") }) : null),
        h("td", { class: "row-actions" },
          h("button", { class: "btn small ghost", type: "button", "aria-pressed": pinned ? "true" : "false",
            title: GLOSSARY.Pin, onclick: e => choose(k, pinned ? "clear" : "pin", e.currentTarget) }, pinned ? "Unpin" : "Pin"),
          h("button", { class: "btn small ghost", type: "button", "aria-pressed": blocked ? "true" : "false",
            title: GLOSSARY.Block, onclick: e => choose(k, blocked ? "clear" : "block", e.currentTarget) }, blocked ? "Unblock" : "Block")));
    };
    const draw = () => {
      const f = (FILTERS.find(x => x[0] === ui.show) || FILTERS[0])[2];
      const q = ui.q.trim().toLowerCase();
      let rows = all.filter(k => f(k) && (!q || k.term.toLowerCase().includes(q)));
      rows.sort((a, b) => {
        const x = val(a, ui.sort), y = val(b, ui.sort);
        if (x === y) return b.score - a.score;
        if (x === null || x === undefined) return 1;
        if (y === null || y === undefined) return -1;
        return (x < y ? -1 : 1) * ui.dir;
      });
      filterBox.replaceChildren(...FILTERS.map(([key, text, fn]) => h("button", { type: "button", class: ui.show === key ? "on" : null,
        "aria-pressed": ui.show === key ? "true" : "false", onclick: () => { ui.show = key; store.set("kwShow", key); ui.limit = 200; draw(); } },
        text, h("span", { class: "n", text: String(all.filter(fn).length) }))));
      count.textContent = `${rows.length.toLocaleString()} of ${all.length.toLocaleString()} keywords`;
      tbody.replaceChildren(...rows.slice(0, ui.limit).map(row));
      if (!rows.length) tbody.append(h("tr", {}, h("td", { colspan: "7", class: "empty", text: "No keywords match." })));
      more.replaceChildren(rows.length > ui.limit ? h("button", { class: "btn", onclick: () => { ui.limit += 300; draw(); } },
        `Show ${Math.min(300, rows.length - ui.limit)} more`) : null);
      drawHead();
    };
    search.addEventListener("input", debounce(() => { ui.q = search.value; ui.limit = 200; draw(); }, 150));
    body.append(pending, h("div", { class: "panel" },
      h("div", { class: "panel-head" }, h("h3", { text: "Keyword explorer" }), count),
      h("p", { class: "muted small", text: "Pin a keyword to put it in every draft, or block one to keep it out. The agent's rules still apply to pins: no other brands, no facts your product card doesn't state." }),
      (S.state.settings || {}).share_keyword_text === false ? h("p", { class: "warn-text small", text:
        "Keyword text sharing is off (Settings), so pins aren't sent to the AI writer. \"Things to check\" lists the pins a draft leaves out; add them with Edit." }) : null,
      h("div", { class: "actions", style: "margin:0 0 12px" }, search),
      filterBox,
      h("div", { class: "table-scroll" }, h("table", { class: "rows kw" }, h("thead", {}, headRow), tbody)),
      more,
      data.scored_at ? h("p", { class: "faint small", text: `Scored ${shortTime(data.scored_at)}` }) : null));
    draw();
  }

  function coverMeter(cov) {
    const i = h("i"); i.style.width = Math.min(100, cov.pct) + "%";
    return h("div", { class: "fit" }, h("div", { class: "meter" }, i),
      h("span", { class: "num", text: `${Math.round(cov.pct)}% (${cov.covered} of ${cov.total} searches)` }));
  }
  function fitMeter(n, limit, unit) {
    const i = h("i"); i.style.width = Math.min(100, 100 * n / limit) + "%";
    return h("div", { class: "fit" }, h("div", { class: "meter" + (n > limit ? " err" : "") }, i), h("span", { class: "num", text: `${n}/${limit} ${unit}` }));
  }

  function reviewLine(rv) {
    const why = rv.reason ? ` ${rv.reason}` : "";
    if (rv.recommended === "none") return "The final review found serious problems in every draft." + why;
    if (!rv.recommended) return rv.reason || "Pick the draft you like. Drafts that break a rule can't be approved.";
    return `The final review recommends draft ${rv.recommended}.` + why;
  }

  function tabDrafts(body, d, slug, reload) {
    if (!d.drafts) { body.append(h("div", { class: "panel" }, h("p", { class: "empty", text: "No drafts yet. They appear here after the agent's writing step." }))); return; }
    const dr = d.drafts, rv = dr.review;
    const approved = d.versions.filter(v => v.draft_version === dr.version);
    body.append(h("div", { class: "page-head" }, h("div", {}, h("h2", { text: `Draft ${dr.version}` }),
      h("p", { text: (rv ? reviewLine(rv) : "Pick the draft you like. Drafts that break a rule can't be approved.")
        + (dr.note ? ` Kept from the earlier drafts because your top keywords didn't change.` : "") })),
      approved.length ? h("span", { class: "tag ok", text: `You approved draft ${approved[approved.length - 1].variant}` }) : null));
    const enc = new TextEncoder();
    body.append(h("div", { class: "drafts" }, dr.variants.map(v => {
      const r = v.report, errs = r.errors, warns = r.warnings;
      const review = rv && (rv.variants || []).find(x => x.label === v.label);
      const cov = v.coverage;
      const card = h("div", { class: "draft" + (rv && rv.recommended === v.label ? " pick" : "") });
      const lblRow = (text, copyText, term) => h("div", { class: "lbl-row" }, h("span", { class: "lbl" }, text, term ? tip(term) : null), copyText ? copyBtn(copyText) : null);
      card.append(
        h("div", { class: "draft-head" }, h("span", { class: "serif", text: `Draft ${v.label}` }),
          errs.length ? h("span", { class: "tag err", text: `${plural(errs.length, "rule problem")}` }) : h("span", { class: "tag ok", text: "Passes every rule" })),
        cov ? h("div", { title: cov.top_missing && cov.top_missing.length ? "Not covered yet: " + cov.top_missing.map(m => m.term).join(", ") : "" },
          h("div", { class: "lbl" }, "Keyword demand covered", tip("Keyword demand covered")), coverMeter(cov)) : null,
        h("div", {}, lblRow("Title", v.title), h("div", { class: "title-text", text: v.title }), fitMeter(chars(v.title), d.limits.title, "characters")),
        v.item_highlights ? h("div", {}, lblRow("Item highlights", v.item_highlights), h("div", { class: "muted", text: v.item_highlights })) : null,
        h("div", {}, lblRow("Bullet points", (v.bullets || []).join("\n")), h("ul", {}, (v.bullets || []).map(b => h("li", { text: b })))),
        h("details", {}, h("summary", { class: "lbl", text: "Description" }), h("p", { class: "muted", text: v.description || "" }), v.description ? copyBtn(v.description) : null),
        h("div", {}, lblRow("Backend search terms", v.backend || "", "Backend search terms"), h("div", { class: "backend", text: v.backend || "(none)" }),
          fitMeter(enc.encode(v.backend || "").length, d.limits.backend, "bytes")),
        (errs.length || warns.length) ? h("ul", { class: "issues" },
          errs.map(e => h("li", { class: "e", text: `${e.field}: ${e.message}` })), warns.map(w => h("li", { class: "w", text: `${w.field}: ${w.message}` }))) : null,
        review ? h("div", { class: "muted small" }, `Reviewer: readability ${review.readability_1_to_10}/10`,
          (review.unsupported_statements || []).map(s => h("div", { class: "small", style: "color:var(--warn)", text: `Not in your product card: ${s}` }))) : null,
        (v.fixed_by || []).length ? h("div", { class: "faint small", text: "Fixed by: " + [...new Set(v.fixed_by)].map(m => m === "code (no AI)" ? "free automatic fix" : m === "edited by you" ? "you" : modelLabel(m)).join(", ") }) : null,
        h("div", { class: "actions" },
          h("button", { class: "btn " + (errs.length ? "" : "primary"), disabled: errs.length ? true : null,
            onclick: () => approveModal(dr.version, v, slug, reload) }, `Approve draft ${v.label}`),
          h("button", { class: "btn ghost", onclick: () => { body.dataset.dirty = "1"; card.replaceWith(draftEditor(dr.version, v, d, slug, reload)); } }, "Edit"),
          h("button", { class: "btn ghost", onclick: () => phonePreview(v, d) }, "Phone preview")));
      return card;
    })));
    body.append(coverageGrid(slug));
  }

  function phonePreview(v, d) {
    const LIMIT = 80;
    const sep = /[\s,;:–-]+$/;
    const title = v.title || "";
    const cut = title.length <= LIMIT ? title : (/\s/.test(title[LIMIT]) ? title.slice(0, LIMIT)
      : title.slice(0, LIMIT).replace(/[\s,;:–-]+\S*$/, "")).replace(sep, "");
    const rest = title.slice(cut.length);
    const bullets = v.bullets || [];
    const screen = (label, ...kids) => h("figure", { class: "phone" }, h("figcaption", { class: "lbl", text: label }),
      h("div", { class: "phone-screen" }, kids));
    modal(`Draft ${v.label} on a phone`, h("div", {},
      h("p", { class: "muted small", text: "An approximation. Phones show roughly the first 80 characters of a title in search results; the exact cut depends on the screen size." }),
      h("div", { class: "phones" },
        screen("In search results",
          h("div", { class: "ph-img", "aria-hidden": "true" }),
          h("div", { class: "ph-title", text: cut + (rest ? "…" : "") })),
        screen("On the product page",
          h("div", { class: "ph-brand", text: d.card.brand }),
          h("div", { class: "ph-title full" }, h("mark", { text: cut }), rest),
          h("div", { class: "ph-img big", "aria-hidden": "true" }),
          h("div", { class: "ph-sub", text: "Bullet points" }),
          h("ul", {}, bullets.slice(0, 3).map(b => h("li", { text: b.length > 170 ? b.slice(0, 167) + "…" : b }))),
          bullets.length > 3 ? h("div", { class: "ph-more", text: `and ${plural(bullets.length - 3, "more bullet")} behind "See more"` }) : null)),
      rest ? h("p", { class: "small", text: `Cut off in search results: "${rest.trim()}". Keep the words shoppers search for most in the highlighted part.` })
        : h("p", { class: "small muted", text: "The whole title shows in search results." })),
      [{ text: "Close", cls: "primary" }]);
  }

  function coverageGrid(slug) {
    const box = h("div", { class: "panel" },
      h("div", { class: "panel-head" }, h("h3", {}, "Your top searches in each draft", tip("Keyword demand covered"))),
      h("p", { class: "muted small", text: "Loading…" }));
    api(`/api/products/${slug}/coverage`).then(g => {
      if (!g.rows.length || !g.variants.length) { box.remove(); return; }
      const W = { title: ["ok", "check", "Title"], shown: ["ok", "check", "Bullets"], backend: ["idle", "dash", "Backend"],
        missing: ["err", "x", "Missing"] };
      const inTitle = g.variants.map(v => v.cells.filter(c => c.where === "title").length);
      const found = g.variants.map(v => v.cells.filter(c => c.where !== "missing").length);
      box.replaceChildren(
        h("div", { class: "panel-head" }, h("h3", {}, "Your top searches in each draft", tip("Keyword demand covered")),
          h("span", { class: "muted small", text: `Draft ${g.version}` })),
        h("p", { class: "muted small", text: "Where every word of each search appears. Title counts most, then highlights and bullets, then the hidden backend terms." }),
        h("div", { class: "table-scroll" }, h("table", { class: "rows cov-grid" },
          h("thead", {}, h("tr", {}, h("th", { text: "Search" }), thTip("Volume", "Search volume"),
            g.variants.map(v => h("th", { text: `Draft ${v.label}` })))),
          h("tbody", {}, g.rows.map((r, i) => h("tr", {},
            h("td", { text: r.term }),
            h("td", { class: "num muted", text: r.volume ? compactNum(r.volume) : r.sqp_volume ? `${compactNum(r.sqp_volume)}/wk` : "" }),
            g.variants.map(v => {
              const c = v.cells[i] || { where: "missing", missing: [] }, [cls, ic, word] = W[c.where] || W.missing;
              const miss = c.missing || [];
              return h("td", { title: miss.length ? `Missing: ${miss.join(", ")}` : null },
                h("span", { class: "cov " + cls }, icon(ic), word));
            }))),
            h("tr", { class: "sum" }, h("td", { text: "Found" }), h("td"),
              g.variants.map((v, j) => h("td", { class: "num", text: `${found[j]} of ${g.rows.length} (${inTitle[j]} in title)` })))))));
    }).catch(e => { box.replaceChildren(h("p", { class: "muted", text: e.message })); });
    return box;
  }

  function draftEditor(version, v, d, slug, reload) {
    const enc = new TextEncoder();
    const title = h("input", { type: "text", value: v.title });
    const hl = h("input", { type: "text", value: v.item_highlights || "" });
    const bullets = [0, 1, 2, 3, 4].map(i => h("textarea", { rows: "2" }));
    bullets.forEach((b, i) => { b.value = (v.bullets || [])[i] || ""; });
    const desc = h("textarea", { rows: "4" }); desc.value = v.description || "";
    const backend = h("textarea", { rows: "3" }); backend.value = v.backend || "";
    const titleCount = h("span", { class: "faint small num" }), backendCount = h("span", { class: "faint small num" });
    const result = h("div", { class: "small" });
    const listing = () => ({ title: title.value, item_highlights: hl.value, bullets: bullets.map(b => b.value), description: desc.value, backend: backend.value });
    const counts = () => {
      titleCount.textContent = `${chars(title.value)}/${d.limits.title}`;
      backendCount.textContent = `${enc.encode(backend.value).length}/${d.limits.backend} bytes`;
    };
    const show = r => {
      const e = r.report.errors, w = r.report.warnings;
      result.replaceChildren(
        h("div", { style: `color:var(--${e.length ? "err" : "ok"})`, text: e.length ? `${plural(e.length, "rule problem")}` : "Passes every rule" }),
        h("div", { class: "muted", text: `Covers ${r.coverage.pct}% of keyword demand` }),
        h("ul", { class: "issues" }, e.map(x => h("li", { class: "e", text: `${x.field}: ${x.message}` })), w.map(x => h("li", { class: "w", text: `${x.field}: ${x.message}` }))));
    };
    const check = debounce(async () => {
      try { show(await post(`/api/products/${slug}/drafts/check`, { listing: listing() })); } catch (e) { result.textContent = e.message; }
    }, 450);
    [title, hl, desc, backend, ...bullets].forEach(el => el.addEventListener("input", () => { counts(); check(); }));
    counts(); check();
    return h("div", { class: "draft pick" },
      h("div", { class: "draft-head" }, h("span", { class: "serif", text: `Editing draft ${v.label}` })),
      h("p", { class: "faint small", text: "Rules are checked as you type. Saving keeps the original and adds your version." }),
      h("label", { class: "field" }, h("span", {}, "Title ", titleCount), title),
      h("label", { class: "field" }, h("span", { text: "Item highlights" }), hl),
      bullets.map((b, i) => h("label", { class: "field" }, h("span", { text: `Bullet ${i + 1}` }), b)),
      h("label", { class: "field" }, h("span", { text: "Description" }), desc),
      h("label", { class: "field" }, h("span", {}, "Backend search terms ", backendCount), backend,
        h("button", { class: "btn small", type: "button", onclick: e => busy(e.currentTarget, "Refilling…", async () => {
          try { const r = await post(`/api/products/${slug}/drafts/check`, { listing: listing(), refill_backend: true });
            backend.value = r.backend; counts(); show(r); }
          catch (err) { toast(err.message, true); }
        }) }, "Refill with the best unused keywords")),
      result,
      h("div", { class: "actions" },
        h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Saving…", async () => {
          try { const r = await post(`/api/products/${slug}/drafts/save`, { version, base_label: v.label, listing: listing() });
            toast(`Saved as draft ${r.label}`); reload(); } catch (err) { toast(err.message, true); }
        }) }, "Save as my version"),
        h("button", { class: "btn ghost", onclick: () => reload() }, "Cancel")));
  }

  function approveModal(version, v, slug, reload) {
    const note = h("input", { type: "text", placeholder: "Optional note for your log, e.g. first launch" });
    modal(`Approve draft ${v.label}?`, h("div", {},
      h("p", { class: "muted", text: "You'll get the text to paste into Seller Central. The agent doesn't change anything on Amazon itself." }),
      h("label", { class: "field" }, h("span", { text: "Note" }), note)),
      // busy: the button is disabled while approving, so a double click can't approve twice.
      // An error shows inside this dialog, which stays open.
      [{ text: "Cancel" }, { text: `Approve draft ${v.label}`, cls: "primary", busy: "Approving…", run: async close => {
        const r = await post(`/api/products/${slug}/approve`, { version, label: v.label, note: note.value });
        close();
        const copy = h("button", { class: "btn", onclick: async () => {
          try { await navigator.clipboard.writeText(r.text); toast("Copied"); }
          catch { toast("Couldn't copy. Select the text and press Ctrl+C.", true); }
        } }, icon("copy"), "Copy all");
        modal("Approved. Paste this into Seller Central", h("div", {}, h("pre", { class: "paste", text: r.text }),
          h("p", { class: "muted small", text: `Also saved to ${r.file}. After you paste it, mark it as published on the History tab.` })),
          [copy, { text: "Done", run: c => { c(); reload(); } }]);
      } }]);
  }

  function wordDiff(a, b) {
    const x = (a || "").split(/\s+/).filter(Boolean), y = (b || "").split(/\s+/).filter(Boolean);
    const n = x.length, m = y.length;
    const L = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
      L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    const out = [];
    const push = (kind, w) => {
      const last = out[out.length - 1];
      if (last && last.kind === kind) last.words.push(w); else out.push({ kind, words: [w] });
    };
    let i = 0, j = 0;
    while (i < n && j < m) {
      if (x[i] === y[j]) { push("same", x[i]); i++; j++; }
      else if (L[i + 1][j] >= L[i][j + 1]) push("del", x[i++]);
      else push("ins", y[j++]);
    }
    while (i < n) push("del", x[i++]);
    while (j < m) push("ins", y[j++]);
    return out.flatMap((part, k) => [k ? " " : null,
      part.kind === "same" ? part.words.join(" ")
        : h(part.kind, { "aria-label": part.kind === "ins" ? "added" : "removed" }, part.words.join(" "))]);
  }

  function comparePanel(slug) {
    const box = h("div", { class: "panel" }, h("div", { class: "panel-head" }, h("h3", { text: "Compare drafts" })),
      h("p", { class: "muted small", text: "Loading…" }));
    api(`/api/products/${slug}/versions`).then(data => {
      const opts = data.versions.flatMap(ver => ver.variants.map(v => ({ key: `${ver.version}|${v.label}`, v, ver })));
      if (opts.length < 2) { box.remove(); return; }
      const appr = Object.fromEntries(data.approved.map(a => [`${a.draft_version}|${a.variant}`, a.published_on ? "published" : "approved"]));
      const name = o => `Draft ${o.ver.version} ${o.v.label}${appr[o.key] ? ` (${appr[o.key]})` : ""}`;
      const lastAppr = [...data.approved].reverse().find(a => opts.some(o => o.key === `${a.draft_version}|${a.variant}`));
      let aKey = lastAppr ? `${lastAppr.draft_version}|${lastAppr.variant}` : opts[0].key;
      const latest = data.versions[data.versions.length - 1];
      let bKey = (opts.find(o => o.ver === latest) || opts[opts.length - 1]).key;
      if (bKey === aKey) bKey = (opts.find(o => o.key !== aKey) || opts[1]).key;
      const sel = (val, set) => {
        const el = h("select", { style: "width:auto" }, opts.map(o => h("option", { value: o.key, text: name(o) })));
        el.value = val; el.addEventListener("change", () => { set(el.value); draw(); });
        return el;
      };
      const out = h("div", { class: "diffs" });
      const draw = () => {
        const A = opts.find(o => o.key === aKey).v, B = opts.find(o => o.key === bKey).v;
        const fields = [["Title", A.title, B.title], ["Item highlights", A.item_highlights, B.item_highlights],
          ...[0, 1, 2, 3, 4].map(i => [`Bullet ${i + 1}`, (A.bullets || [])[i], (B.bullets || [])[i]]),
          ["Backend search terms", A.backend, B.backend]].filter(f => f[1] || f[2]);
        const covA = A.coverage ? Math.round(A.coverage.pct) : null, covB = B.coverage ? Math.round(B.coverage.pct) : null;
        out.replaceChildren(
          covA !== null && covB !== null ? h("p", { class: "small" }, "Keyword demand covered: ", h("b", { text: `${covA}%` }), " → ",
            h("b", { text: `${covB}%` }), covB !== covA ? h("span", { class: "muted", text: ` (${covB > covA ? "+" : ""}${covB - covA} points)` }) : null) : null,
          fields.filter(([, a, b]) => (a || "") !== (b || "")).map(([label, a, b]) => h("div", { class: "diff-row" },
            h("div", { class: "lbl", text: label }), h("p", { class: "diff" }, wordDiff(a, b)))),
          (() => { const same = fields.filter(([, a, b]) => (a || "") === (b || "")).map(f => f[0]);
            return same.length ? h("p", { class: "muted small diff-row", text: same.length === fields.length ? "These two drafts are the same."
              : `No change in: ${same.join(", ")}.` }) : null; })());
      };
      box.replaceChildren(h("div", { class: "panel-head" }, h("h3", { text: "Compare drafts" })),
        h("div", { class: "actions", style: "margin:0 0 12px" }, sel(aKey, k => { aKey = k; }), h("span", { class: "muted", text: "with" }), sel(bKey, k => { bKey = k; })),
        h("p", { class: "faint small" }, "Words only in the first are ", h("del", { text: "struck through" }), "; words only in the second are ", h("ins", { text: "underlined" }), "."),
        out);
      draw();
    }).catch(e => { box.replaceChildren(h("p", { class: "muted", text: e.message })); });
    return box;
  }

  function resultsCharts(d) {
    const num = v => { const n = parseFloat(String(v ?? "").replace(/[^\d.\-]/g, "")); return Number.isFinite(n) ? n : null; };
    const rows = d.metrics.map(m => ({ ...m, date: isoDay(m.date) })).filter(m => m.date);
    const pct = (v, dec) => `${dec === undefined ? +v.toFixed(v < 1 ? 2 : 1) : v.toFixed(dec)}%`;
    const series = [["sessions", "Sessions", compactNum], ["units_ordered", "Units ordered", compactNum],
      ["conversion_pct", "Conversion", v => pct(v), pct]]
      .map(([k, t, fmt, tick]) => ({ k, t, fmt, tick, pts: rows.map(m => ({ day: m.date, y: num(m[k]) })).filter(p => p.y !== null) }))
      .filter(x => x.pts.length);
    if (!series.length) return null;
    const markers = d.versions.map(v => ({ day: isoDay(v.published_on), label: `${v.draft_version} ${v.variant} live` })).filter(m => m.day);
    return h("div", { class: "panel" },
      h("div", { class: "panel-head" }, h("h3", { text: "Results over time" }),
        h("span", { class: "muted small", text: "Vertical lines: the day each version went live" })),
      h("div", { class: "multiples" }, series.map(sr => h("div", {}, h("div", { class: "lbl", text: sr.t }),
        lineChart({ points: sr.pts, fmt: sr.fmt, tick: sr.tick, markers, label: `${sr.t} over time` })))),
      // One column per chart shown, so a missing series never shifts the next one's numbers under its heading.
      tableView(["Date", ...series.map(sr => sr.t)], rows.map(m => [m.date, ...series.map(sr => m[sr.k] || "")])));
  }

  function tabHistory(body, d, slug, reload) {
    const last = d.versions[d.versions.length - 1];
    body.append(resultsCharts(d));
    const pubDate = h("input", { type: "date", value: localDay() });
    body.append(h("div", { class: "panel" }, h("div", { class: "panel-head" }, h("h3", { text: "Approved versions" })),
      d.versions.length ? h("table", { class: "rows" },
        h("thead", {}, h("tr", {}, ["Approved", "Draft", "Title", "Published"].map(t => h("th", { text: t })))),
        h("tbody", {}, d.versions.map(v => h("tr", {}, h("td", { class: "num", text: v.approved_on }), h("td", { text: `${v.draft_version} ${v.variant}` }),
          h("td", { text: v.title }), h("td", { class: "muted", text: v.published_on || "Not yet" }))))) : h("p", { class: "empty", text: "Nothing approved yet." }),
      last && !last.published_on ? h("div", { class: "actions", style: "margin-top:14px" }, h("span", { class: "muted", text: "Pasted it into Seller Central on" }),
        h("div", { style: "width:170px" }, pubDate),
        h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Saving…", async () => {
          try { await post(`/api/products/${slug}/published`, { date: pubDate.value }); toast("Marked as published"); reload(); } catch (err) { toast(err.message, true); }
        }) }, "Mark as published")) : null));
    const labels = { sessions: "Sessions", page_views: "Page views", units_ordered: "Units ordered", conversion_pct: "Conversion %",
      rating: "Star rating", review_count: "Reviews", best_sellers_rank: "Best Sellers Rank", badge_seen_for_target_queries: "Amazon's Choice seen for", notes: "Notes" };
    const inputs = {};
    const form = h("div", { class: "grid2" }, h("label", { class: "field" }, h("span", { text: "Date" }), inputs.date = h("input", { type: "date", value: localDay() })),
      d.metrics_fields.map(f => h("label", { class: "field" }, h("span", { text: labels[f] || f }), inputs[f] = h("input", { type: "text" }))));
    body.append(h("div", { class: "panel" }, h("div", { class: "panel-head" }, h("h3", { text: "Results after each version" })),
      h("p", { class: "muted", text: "Copy the numbers from Seller Central > Reports > Business Reports once a week. This turns your launch into its own case study." }),
      d.metrics.length ? h("table", { class: "rows", style: "margin-bottom:16px" },
        h("thead", {}, h("tr", {}, ["Date", "Version", "Sessions", "Units", "Conversion", "Rating", "Reviews"].map(t => h("th", { text: t })))),
        h("tbody", {}, d.metrics.map(m => h("tr", {}, [m.date, m.listing_version, m.sessions, m.units_ordered, m.conversion_pct, m.rating, m.review_count].map(x => h("td", { class: "num", text: x || "" })))))) : null,
      form,
      h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Saving…", async () => {
        const vals = Object.fromEntries(Object.entries(inputs).map(([k, el]) => [k, el.value]));
        try { await post(`/api/products/${slug}/metrics`, vals); toast("Saved"); reload(); } catch (err) { toast(err.message, true); }
      }) }, "Save numbers")),
      comparePanel(slug));
  }

  // ---------------- product card form (used by the card tab and the new-product wizard)
  const CARD_LABELS = {
    brand: "Brand (exactly as in Brand Registry)", product_name: "Your short name for it", what_it_is: "What it is",
    category: "Category", key_features: "Key facts, most important first", material: "Material", size_or_capacity: "Size or capacity",
    colour_or_variants: "Colours or variants", pack_count: "How many in a pack", whats_in_the_box: "What's in the box",
    who_it_is_for: "Who it's for", used_for: "What it's used for", used_where: "Where it's used", season_or_occasion: "Seasons or occasions",
    works_with: "Works with", do_not_say: "Never say", competitor_brands: "Competitor brands to keep out", not_a_brand: "Words that aren't brands",
    seed_words: "Seed search terms", competitor_asins: "Competitor ASINs", asin: "Your ASIN (once the listing exists)",
  };
  const FORM_TEXT = ["what_it_is", "category", "material", "size_or_capacity", "pack_count", "asin"];
  const FORM_LIST = ["key_features", "colour_or_variants", "whats_in_the_box", "who_it_is_for", "used_for", "used_where",
    "season_or_occasion", "works_with", "do_not_say", "competitor_brands"];
  function cardForm(card) {
    const inputs = {};
    const claims = (card.claims_with_proof || []).map(c => ({ ...c }));
    const claimBox = h("div");
    // Adding or removing a claim is a click, not typing: send a change event so the product page counts it as unsaved.
    const edited = () => { drawClaims(); claimBox.dispatchEvent(new Event("change", { bubbles: true })); };
    const drawClaims = () => claimBox.replaceChildren(...claims.map((c, i) => h("div", { class: "grid2" },
      h("label", { class: "field" }, h("span", { text: "Claim" }), h("input", { type: "text", value: c.claim, oninput: e => { c.claim = e.target.value; } })),
      h("label", { class: "field" }, h("span", { text: "Proof document" }), h("div", { class: "actions", style: "margin:0;flex-wrap:nowrap" },
        h("input", { type: "text", value: c.proof, placeholder: "e.g. lab report, March 2026", oninput: e => { c.proof = e.target.value; } }),
        h("button", { class: "btn small ghost", onclick: () => { claims.splice(i, 1); edited(); } }, "Remove"))))),
      h("button", { class: "btn small", onclick: () => { claims.push({ claim: "", proof: "" }); edited(); } }, "Add a claim"));
    drawClaims();
    const el = h("div", {},
      h("div", { class: "grid2" }, FORM_TEXT.map(f => h("label", { class: "field" }, h("span", { text: CARD_LABELS[f] }),
        inputs[f] = h("input", { type: "text", value: card[f] || "" })))),
      h("div", { class: "grid2" }, FORM_LIST.map(f => h("label", { class: "field" }, h("span", { text: CARD_LABELS[f] }),
        inputs[f] = h("textarea", { rows: "3" }), h("small", { text: "One per line" })))),
      h("h3", { text: "Claims that need proof", style: "margin-top:8px" }),
      h("p", { class: "muted small", text: "Things like waterproof, BPA free or certified. The agent only uses a claim if you name the document that proves it." }),
      claimBox);
    FORM_LIST.forEach(f => { inputs[f].value = (card[f] || []).join("\n"); });
    const read = () => {
      const out = {};
      FORM_TEXT.forEach(f => { out[f] = inputs[f].value.trim(); });
      FORM_LIST.forEach(f => { out[f] = inputs[f].value.split("\n").map(x => x.trim()).filter(Boolean); });
      out.claims_with_proof = claims.filter(c => c.claim.trim()).map(c => ({ claim: c.claim.trim(), proof: c.proof.trim() }));
      return out;
    };
    return { el, read };
  }

  // Store and language pickers (S.stores must be loaded). A store the list doesn't know (only possible in a
  // hand-edited card) stays visible and selected, so saving other fields doesn't drop it without a word.
  function storePickers(storeVal, langVal) {
    const known = S.stores.some(s => s.domain === storeVal);
    const store = h("select", {}, h("option", { value: "", text: "Choose a store" }),
      S.stores.map(s => h("option", { value: s.domain, text: `${s.domain} (${s.name})` })),
      storeVal && !known ? h("option", { value: storeVal, text: `${storeVal} (not an Amazon store)` }) : null);
    store.value = storeVal || "";
    const lang = h("select", {});
    let want = langVal || "";
    lang.addEventListener("change", () => { want = lang.value; });
    const fillLang = () => {
      const s = S.stores.find(x => x.domain === store.value);
      const odd = s && store.value === storeVal && langVal && !s.languages.some(l => l.code === langVal);
      lang.replaceChildren(h("option", { value: "", text: s ? "Choose a language" : "Choose the store first" }),
        ...(s ? s.languages.map(l => h("option", { value: l.code, text: l.name })) : []),
        odd ? h("option", { value: langVal, text: `${langVal} (not used on ${s.domain})` }) : null);
      lang.value = s && [...lang.options].some(o => o.value === want) ? want : "";
      lang.disabled = !s;
    };
    store.addEventListener("change", fillLang); fillLang();
    return { store, lang };
  }

  // What still needs choosing in storePickers, in plain words ("" when both are fine). A blank or unknown store
  // must never be saved: the product page can't open without a real store.
  function pickProblem(picks) {
    const s = S.stores.find(x => x.domain === picks.store.value);
    if (!s) return "Choose the Amazon store from the list.";
    if (!s.languages.some(l => l.code === picks.lang.value)) return `Choose the listing language for ${s.domain}.`;
    return "";
  }

  // The product page can't open when a hand-edited card names no store, or one Amazon doesn't have. Offer the
  // store and language pickers on their own (in place of the error), so the seller can fix it here instead of in the file.
  async function storeFixer(failed, slug, gen) {
    let products = (S.state && S.state.products) || [];
    try { products = (await api("/api/state")).products; } catch (e) { /* the last update will do */ }   // the card may have just changed
    const p = products.find(x => x.slug === slug);
    if (!p || p.error) return;
    if (!S.stores) {
      try { S.stores = await api("/api/stores"); } catch (e) { return; }
    }
    if (gen !== S.gen || S.stores.some(s => s.domain === p.store)) return;   // left the page, or the store is fine
    const picks = storePickers(p.store, p.language);
    const msg = h("p", { class: "small", style: "color:var(--err)" });
    failed.replaceWith(h("div", { class: "panel" },
      h("h3", { text: "Choose the Amazon store" }),
      h("p", { class: "muted", text: p.store ? `The product card names the store "${p.store}", which isn't one of Amazon's stores, so this page can't open. Choose the store and the listing language, then save.`
        : "The product card doesn't name an Amazon store, so this page can't open. Choose the store and the listing language, then save." }),
      h("div", { class: "grid2" },
        h("label", { class: "field" }, h("span", { text: "Amazon store" }), picks.store, h("small", { text: "The agent never guesses this." })),
        h("label", { class: "field" }, h("span", { text: "Listing language" }), picks.lang)),
      msg,
      h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Saving…", async () => {
        const problem = pickProblem(picks);
        if (problem) { msg.textContent = problem; return; }
        try { await post(`/api/products/${slug}/card`, { card: { store: picks.store.value, language: picks.lang.value } }); }
        catch (err) { msg.textContent = err.message; return; }
        toast("Product card saved");
        if (gen === S.gen) route();   // open the product page again, now with a real store
      }) }, "Save"))));
  }

  function tabCard(body, d, slug, reload) {
    const f = cardForm(d.card);
    const msg = h("p", { class: "small", style: "color:var(--warn)", text: d.missing.length ? "Still needed: " + d.missing.join("; ") : "" });
    const brand = h("input", { type: "text", value: d.card.brand || "" });
    const where = h("div", { class: "grid2" }, h("p", { class: "muted small", text: "Loading the list of Amazon stores…" }));
    let picks = null;
    const showPickers = () => {
      picks = storePickers(d.card.store, d.card.language);
      where.replaceChildren(
        h("label", { class: "field" }, h("span", { text: "Amazon store" }), picks.store, h("small", { text: "The agent never guesses this." })),
        h("label", { class: "field" }, h("span", { text: "Listing language" }), picks.lang));
    };
    if (S.stores) showPickers();
    else api("/api/stores").then(list => { S.stores = list; showPickers(); })
      .catch(e => where.replaceChildren(h("p", { class: "small", style: "color:var(--err)", text: `Couldn't load the list of stores: ${e.message}` })));
    const read = () => ({ ...f.read(), brand: brand.value.trim(), ...(picks ? { store: picks.store.value, language: picks.lang.value } : {}) });
    body.append(h("div", { class: "panel" },
      h("p", { class: "muted", text: "The listing writer may only use facts written here. Change anything, then save. The next run rewrites the drafts." }),
      h("label", { class: "field" }, h("span", { text: CARD_LABELS.brand }), brand, h("small", { text: "Every title starts with it." })),
      where,
      f.el, msg,
      h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Saving…", async () => {
        const problem = [brand.value.trim() ? "" : "Fill in the brand.", picks ? pickProblem(picks) : ""].filter(Boolean).join(" ");
        if (problem) { msg.textContent = problem; msg.style.color = "var(--err)"; return; }
        try { await post(`/api/products/${slug}/card`, { card: read() }); }
        catch (err) { toast(err.message, true); return; }
        toast("Product card saved");
        await reload();   // shows the saved card, what's still needed, and any results that were waiting behind the note
      }) }, "Save product card"))));
  }

  // ---------------- new product wizard
  async function pageNew(root) {
    crumb({ text: "Products", href: "#/products" }, { text: "New product" });
    const gen = S.gen;
    if (!S.stores) {
      let list;
      try { list = await api("/api/stores"); }
      catch (e) {
        if (gen === S.gen) root.append(h("div", { class: "panel" }, h("p", { text: `Couldn't load the list of Amazon stores: ${e.message}` }),
          h("button", { class: "btn", onclick: () => route() }, "Try again")));
        return;
      }
      S.stores = list;
      if (gen !== S.gen) return;   // the seller already went to another page
    }
    const card = { brand: "", product_name: "", store: "", language: "", claims_with_proof: [] };
    let step = 1;
    const wrap = h("div", { style: "max-width:760px" });
    root.append(h("div", { class: "page-head" }, h("div", {}, h("h1", { text: "New product" }),
      h("p", { text: "Tell the agent about one product. Only facts you write here go into the listing." }))), wrap);
    const stepsBar = () => h("ol", { class: "steps-n" }, ["Basics", "Your notes", "Check and save"].map((t, i) => h("li", { class: i + 1 === step ? "on" : null, text: t })));

    const one = () => {
      const brand = h("input", { type: "text", value: card.brand, placeholder: "e.g. Trailo" });
      const name = h("input", { type: "text", value: card.product_name, placeholder: "e.g. Steel bottle 750 ml" });
      const { store, lang } = storePickers(card.store, card.language);
      const msg = h("p", { class: "small", style: "color:var(--err)" });
      wrap.replaceChildren(stepsBar(), h("div", { class: "panel" },
        h("label", { class: "field" }, h("span", { text: "Brand" }), brand, h("small", { text: "Exactly as registered in Brand Registry. Every title starts with it." })),
        h("label", { class: "field" }, h("span", { text: "Product name" }), name, h("small", { text: "Just for you, to tell your products apart." })),
        h("div", { class: "grid2" },
          h("label", { class: "field" }, h("span", { text: "Amazon store" }), store, h("small", { text: "The agent never guesses this." })),
          h("label", { class: "field" }, h("span", { text: "Listing language" }), lang)),
        msg,
        h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: () => {
          Object.assign(card, { brand: brand.value.trim(), product_name: name.value.trim(), store: store.value, language: lang.value });
          if (!card.brand || !card.product_name || !card.store || !card.language) { msg.textContent = "Fill in all four to continue."; return; }
          step = 2; two();
        } }, "Continue"))));
      brand.focus();
    };
    const two = () => {
      const notes = h("textarea", { rows: "10", placeholder: "Everything you know: what it is, materials, sizes, colours, what's in the box, who it's for, how it's used, any certificates or test reports." });
      const msg = h("p", { class: "small", style: "color:var(--err)" });
      wrap.replaceChildren(stepsBar(), h("div", { class: "panel" },
        h("label", { class: "field" }, h("span", { text: "Your notes about the product" }), notes,
          h("small", { text: "Write it any way you like. Sonnet sorts it into the product card; you check every field next." })),
        msg,
        h("div", { class: "actions" },
          h("button", { class: "btn primary", disabled: S.state.key.set ? null : true, onclick: e => busy(e.currentTarget, "Sonnet is sorting your notes…", async () => {
            try {
              const r = await post("/api/products/extract", { notes: notes.value, language: card.language });
              const f = r.fields;
              FORM_TEXT.concat(FORM_LIST).forEach(k => { if (f[k] && (Array.isArray(f[k]) ? f[k].length : f[k])) card[k] = f[k]; });
              card.claims_with_proof = (f.claims || []).map(c => ({ claim: c, proof: "" }));
              step = 3; three(f.unclear || []);
            } catch (err) { msg.textContent = err.message; }
          }) }, "Sort my notes"),
          h("button", { class: "btn", onclick: () => { step = 3; three([]); } }, "Fill in by hand"),
          h("button", { class: "btn ghost", onclick: () => { step = 1; one(); } }, "Back")),
        S.state.key.set ? h("p", { class: "faint small", style: "margin-top:10px", text: "Sorting notes usually costs under 2 cents." }) :
          h("p", { class: "faint small", style: "margin-top:10px" }, "Add your API key in ", h("a", { href: "#/settings", text: "Settings" }), " to sort notes automatically.")));
      notes.focus();
    };
    const three = unclear => {
      const f = cardForm(card);
      const msg = h("p", { class: "small", style: "color:var(--err)" });
      wrap.replaceChildren(stepsBar(),
        unclear.length ? h("div", { class: "banner warn" }, icon("alert"), h("div", { class: "t" }, h("b", { text: "Sonnet wasn't sure about these" }),
          unclear.map(u => h("span", { style: "display:block", text: u })))) : null,
        h("div", { class: "panel" }, h("p", { class: "muted", text: `${card.brand} on ${card.store}. Check each field; the listing can only use what's here.` }),
          f.el, msg,
          h("div", { class: "actions" },
            h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Saving…", async () => {
              try {
                const r = await post("/api/products", { card: { ...card, ...f.read() } });
                toast("Product saved");
                location.hash = `#/product/${r.slug}/overview`;
              } catch (err) { msg.textContent = err.message; }
            }) }, "Save product"),
            h("button", { class: "btn ghost", onclick: () => { Object.assign(card, f.read()); step = 2; two(); } }, "Back"))));
    };
    one();
  }

  const SEARCH_LIMIT = 300;   // the most matches /api/activity/search returns (newest first)
  function pageActivity(root) {
    crumb({ text: "Activity" });
    const gen = S.gen;
    const feedEl = h("div", { class: "feed" });
    const results = h("div", { class: "feed", hidden: true });
    const sel = h("select", { style: "width:auto", "aria-label": "Product" }, h("option", { value: "", text: "All products" }),
      S.state.products.map(p => h("option", { value: p.slug, text: p.product_name || p.slug })));
    const q = h("input", { type: "search", placeholder: "Search all activity", "aria-label": "Search all activity", style: "width:240px" });
    const problems = h("input", { type: "checkbox" });
    const info = h("p", { class: "muted small", hidden: true });
    let feed = new Feed(feedEl, { limit: 600 });
    S.feeds.add(feed);
    const liner = new Feed(h("div"), { limit: 1 });
    let asked = 0;
    // The server applies every filter (words, product, problems only) before its row limit, so nothing that
    // matches is hidden behind newer rows of other kinds or products.
    const searchNow = async () => {
      const text = q.value.trim(), onlyProblems = problems.checked;
      const mine = ++asked;
      if (!text && !onlyProblems) { results.hidden = true; info.hidden = true; feedEl.hidden = false; return; }
      const params = new URLSearchParams({ q: text });
      if (sel.value) params.set("product", sel.value);
      if (onlyProblems) params.set("problems", "1");
      let rows;
      try { rows = await api(`/api/activity/search?${params}`); }
      catch (e) { if (gen === S.gen && mine === asked) toast(e.message, true); return; }
      if (gen !== S.gen || mine !== asked) return;   // left the page, or a newer search is on its way
      rows = [...rows].sort((a, b) => b.id - a.id);
      feedEl.hidden = true; results.hidden = false; info.hidden = false;
      info.textContent = `${plural(rows.length, "match", "matches")}${rows.length >= SEARCH_LIMIT ? " (newest first; narrow the search to see older ones)" : ", newest first"}`;
      // line() names the product itself on rows outside a run when no product is chosen; add it to the others.
      liner.product = sel.value || null;
      results.replaceChildren(...(rows.length ? rows.map(r => {
        const el = liner.line(r, false);
        el.querySelector(".when").textContent = shortTime(r.ts);
        if (r.product && r.run_id && !sel.value) el.querySelector(".t").firstChild.after(h("span", { class: "faint", text: ` (${r.product})` }));
        return el;
      }) : [h("p", { class: "empty", text: "Nothing found." })]));
    };
    q.addEventListener("input", debounce(searchNow, 250));
    problems.addEventListener("change", searchNow);
    sel.addEventListener("change", () => {
      S.feeds.delete(feed); feedEl.replaceChildren();
      feed = new Feed(feedEl, { limit: 600, product: sel.value || null }); S.feeds.add(feed);
      searchNow();
    });
    root.append(h("div", { class: "page-head" }, h("div", {}, h("h1", { text: "Activity" }),
      h("p", { text: "Every step the agent takes, as it happens. Written by the agent itself, so it costs nothing." }))),
      h("div", { class: "actions filters" }, q, h("label", { class: "check inline" }, problems, h("span", { text: "Problems only" })), sel),
      h("div", { class: "panel" }, info, feedEl, results));
  }

  // ---------------- agent page
  async function pageAgent(root) {
    crumb({ text: "Agent" });
    const gen = S.gen;
    const head = h("div", { class: "page-head" });
    const body = h("div");
    root.append(head, body);
    const drawHead = () => {
      const st = S.state, run = st.run;
      const status = st.paused ? "Paused. Press Resume to let it continue." : run.live ? `Working now: ${run.step_text || "starting"}.`
        : run.last_run && run.last_run.finished_at ? `Idle. Last run finished ${shortTime(run.last_run.finished_at)}.` : "Idle. No runs yet.";
      head.replaceChildren(h("div", {}, h("h1", { text: "Agent" }), h("p", { text: status })),
        h("a", { class: "btn", href: "#/settings" }, "Change settings"));
    };
    let draws = 0;
    const draw = async () => {
      const mine = ++draws;
      let a;
      try { a = await api("/api/agent"); } catch (e) { if (gen === S.gen && mine === draws) body.replaceChildren(h("p", { text: e.message })); return; }
      if (gen !== S.gen || mine !== draws) return;   // left the page, or a newer redraw is on its way
      const auto = a.automation;
      body.replaceChildren(
        h("div", { class: "cols", style: "margin-top:0" },
          h("div", { class: "panel" }, h("div", { class: "panel-head" }, h("h3", { text: "Does by itself" }),
            h("span", { class: "tag " + (auto.some(x => x.on) ? "clay" : ""), text: auto.some(x => x.on) ? "Auto mode on" : "Auto mode off" })),
            h("ul", { class: "promise", style: "margin:0" }, auto.map(x => h("li", {}, h("span", { class: "st " + (x.on ? "ok" : "idle") }, icon(x.on ? "check" : "dash")),
              h("span", { class: x.on ? "" : "muted", text: x.text + (x.on ? "" : " (off: waits for you)") }))))),
          h("div", { class: "panel" }, h("div", { class: "panel-head" }, h("h3", { text: "Always waits for you" })),
            h("ul", { class: "promise", style: "margin:0" }, a.always_manual.map(t => h("li", {}, icon("lock"), h("span", { text: t })))))),
        h("div", { class: "panel", style: "margin-top:18px" },
          h("div", { class: "panel-head" }, h("h3", { text: "Jobs and the model each one uses" }),
            h("span", { class: "muted small", text: a.share_keyword_text ? "Keyword text is shared with the AI model" : "Keyword text sharing is off" })),
          h("table", { class: "rows" },
            h("thead", {}, h("tr", {}, ["Job", "Model", "Calls", "Saved answers", "Cost", "Last used"].map(t => h("th", { text: t })))),
            h("tbody", {}, a.jobs.map(j => h("tr", {},
              h("td", { text: j.label }),
              h("td", {}, j.model ? h("span", { class: "tag clay", text: modelLabel(j.model) }) : h("span", { class: "tag", text: "Off" })),
              h("td", { class: "num", text: j.calls }), h("td", { class: "num muted", text: j.saved }),
              h("td", { class: "num", text: money(j.usd) }), h("td", { class: "muted", text: j.last_ts ? shortTime(j.last_ts) : "Never" })))))),
        h("div", { class: "panel" },
          h("div", { class: "panel-head" }, h("h3", { text: "Models" })),
          h("table", { class: "rows" },
            h("thead", {}, h("tr", {}, ["Model", "Status", "Used for", "Price per million tokens", "Spent"].map(t => h("th", { text: t })))),
            h("tbody", {}, a.models.map(m => h("tr", {},
              h("td", {}, h("b", { text: m.name })),
              h("td", {}, m.status === "in_use" ? h("span", { class: "tag ok", text: "In use" }) : m.status === "blocked"
                ? h("span", { class: "tag err", text: "Blocked" }) : h("span", { class: "tag", text: "Not used" })),
              h("td", { class: "muted", text: m.status === "blocked" ? m.why : (m.uses.length ? m.uses.join(", ") : "Nothing right now") }),
              h("td", { class: "num muted", text: m.price_in !== undefined ? `$${m.price_in} in, $${m.price_out} out` : "" }),
              h("td", { class: "num", text: m.status === "blocked" ? "" : money(m.usd) })))))),
        benchPanel(),
        spendingChart(),
        h("div", { class: "panel" }, h("h3", { text: "Work done on your PC without any AI model" }),
          h("p", { class: "muted", text: "These parts cost nothing and send nothing anywhere." }),
          h("div", { class: "seeds" }, a.no_ai_work.map(t => h("span", { class: "tag", text: t })))));
    };
    drawHead(); await draw();
    if (gen !== S.gen) return;   // the seller went to another page meanwhile: leave its live updates alone
    let lastCalls = S.state.budget.by_model.reduce((n, m) => n + m.calls, 0), lastLive = S.state.run.live;
    S.live = () => {
      drawHead();
      const calls = S.state.budget.by_model.reduce((n, m) => n + m.calls, 0);
      // Also when a run starts or ends: the last AI call comes before the end, and the test bench panel and its
      // button must follow the run (a repeat bench reuses saved answers and makes no calls at all).
      if (calls !== lastCalls || S.state.run.live !== lastLive) { lastCalls = calls; lastLive = S.state.run.live; draw(); }
    };
  }

  function benchPanel() {
    const box = h("div", { class: "panel" }, h("div", { class: "panel-head" }, h("h3", {}, "Test bench", tip("Test bench"))));
    const errLine = h("p", { class: "muted" });
    // A score is null when the AI model answered none of those searches: say so instead of "null%".
    const pct = x => x === null || x === undefined ? "not scored" : `${x}%`;
    let timer = null;
    const draw = b => {
      const r = b.latest;
      // While the bench runs, look again every few seconds, so the results show as soon as it finishes.
      clearTimeout(timer);
      if (b.running) timer = setTimeout(() => { if (box.isConnected) load(); }, 3000);
      const stat = (label, value, sub) => h("div", { class: "stat" }, h("div", { class: "stat-label", text: label }),
        h("div", { class: "stat-value", text: value }), sub ? h("div", { class: "faint small", text: sub }) : null);
      const run = h("button", { class: "btn" + (r ? "" : " primary"), disabled: b.running || S.state.run.live || !S.state.key.set ? true : null,
        onclick: e => busy(e.currentTarget, "Starting…", async () => {
          try { await post("/api/bench/run"); toast("Test bench started. Results appear here in a few minutes."); await load(); }
          catch (err) { toast(err.message, true); } }) }, r ? "Run again" : "Run the test bench");
      box.replaceChildren(
        h("div", { class: "panel-head" }, h("h3", {}, "Test bench", tip("Test bench")),
          b.running ? h("span", { class: "chip live" }, h("span", { class: "pulse" }), "Running") : null),
        h("p", { class: "muted", text: `Checks how well the agent sorts ${b.searches} sample searches with known answers, using your real AI models.`
          + (b.estimate_usd !== null ? ` Costs under ${money(b.estimate_usd)}; repeat runs reuse saved answers and cost nothing.` : " Needs your API key.") }),
        r ? h("div", { class: "stats" },
          stat("Sorted correctly", pct(r.score), `AI model alone: ${pct(r.score_ai_alone)}`),
          stat("Wrongly used", String(r.wrongly_used), "searches that would mislead"),
          stat("Wrongly skipped", String(r.wrongly_skipped), "good searches left out"),
          stat("Other brands found", pct(r.brand_detection))) : null,
        r && r.not_answered ? h("details", {}, h("summary", { class: "small warn-text",
            text: `Not answered by the AI model: ${r.not_answered} (left out of the score)` }),
          h("p", { class: "muted small", text: (r.not_answered_searches || []).slice(0, 50).map(x => `${x.search} (${x.product})`).join(" · ") })) : null,
        r ? h("p", { class: "faint small", text: `Last run ${shortTime(r.finished_at)}, ${money(r.cost_usd)}, models: ${modelLabel((r.models || {}).fast)}${(r.models || {}).main ? " + second opinion by " + modelLabel(r.models.main) : ""}.` }) : null,
        r && r.products ? h("div", { class: "seeds" }, r.products.map(p => h("span", { class: "tag", text: `${p.product}: ${pct(p.score)}` + (p.not_answered ? `, ${p.not_answered} not answered` : "") }))) : null,
        r && (r.mistakes || []).length ? h("details", {}, h("summary", { class: "small", text: `See the ${plural(r.mistakes.length, "mistake")}` }),
          h("table", { class: "rows" }, h("thead", {}, h("tr", {}, ["Search", "Should", "Agent", "AI said", "Why"].map(t => h("th", { text: t })))),
            h("tbody", {}, r.mistakes.map(m => h("tr", {}, h("td", { text: m.search }), h("td", { text: m.should }),
              h("td", {}, h("span", { class: "tag " + (m.did === "used" ? "err" : "warn"), text: m.did })),
              h("td", { class: "muted", text: (fitTag(m.ai_label)[1] || "") }), h("td", { class: "muted small", text: m.why || "" })))))) : null,
        (b.history || []).length > 1 ? h("p", { class: "faint small", text: "Earlier scores: " + b.history.slice(0, -1).slice(-6).map(x => pct(x.score)).join(", ") }) : null,
        h("div", { class: "actions" }, run));
    };
    const load = () => api("/api/bench").then(draw).catch(e => { errLine.textContent = e.message; box.append(errLine); });
    load();
    return box;
  }

  function spendingChart() {
    const box = h("div", { class: "panel" }, h("div", { class: "panel-head" }, h("h3", { text: "Spending per day" })));
    api("/api/spending").then(sp => {
      const byDay = Object.fromEntries(sp.days.map(d => [d.day, d]));
      const bars = [];
      const today = new Date();
      for (let i = 29; i >= 0; i--) {
        const dt = new Date(today); dt.setDate(today.getDate() - i);
        const key = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
        const d = byDay[key];
        bars.push({ key, label: dayLabel(key), value: d ? d.usd : 0,
          detail: `${dayLabel(key)}${d ? `, ${plural(d.calls, "call")}` : ", no AI calls"}` });
      }
      const total30 = bars.reduce((n, b) => n + b.value, 0);
      box.append(
        h("p", { class: "muted small", text: `Last 30 days: ${money(total30)}. All time: ${money(sp.total)} of your ${money(sp.limit)} limit.` }),
        ...(total30 > 0 ? (() => {
          const ch = columnChart({ bars, ref: { value: sp.daily_limit, label: `daily limit ${money(sp.daily_limit)}` }, label: "AI spending per day, last 30 days" });
          return [ch.el, ch.refShown ? null : h("p", { class: "faint small", text: `Your daily limit (${money(sp.daily_limit)}) is far above these amounts, so it isn't drawn.` })];
        })() : [h("p", { class: "empty", text: "No AI spending in the last 30 days." })]),
        sp.by_product.length ? h("ul", { class: "model-list" }, sp.by_product.map(p =>
          h("li", {}, h("span", { text: p.product === "general" || p.product === "-" ? "Not tied to a product" : p.product === "test-bench" ? "Test bench"
            : ((S.state.products.find(x => x.slug === p.product) || {}).product_name || p.product) }),
            h("span", { class: "num", text: money(p.usd) })))) : null,
        tableView(["Day", "Spent"], bars.filter(b => b.value > 0).map(b => [b.label, moneyFine(b.value)])));
    }).catch(e => box.append(h("p", { class: "muted", text: e.message })));
    return box;
  }

  // Redrawn whenever state.amazon changes (keys saved or removed, store chosen); live() checks that.
  function amazonPanel() {
    const box = h("div", { class: "panel" });
    const out = h("div", { class: "small muted" });   // "Your stores" from Test connection; kept across redraws
    const draw = () => {
      const a = S.state.amazon;
      box.dataset.sig = JSON.stringify(a);
      if (!a.connected) out.replaceChildren();
      const id = h("input", { type: "text", placeholder: "amzn1.application-oa2-client…", autocomplete: "off" });
      const secret = h("input", { type: "password", autocomplete: "off" });
      const token = h("input", { type: "password", placeholder: "Atzr|…", autocomplete: "off" });
      const region = h("select", {}, [["", "Choose"], ["na", "North America (US, CA, MX, BR)"], ["eu", "Europe, Middle East, India, Africa"], ["fe", "Far East (JP, AU, SG)"]]
        .map(([v, t]) => h("option", { value: v, selected: a.region === v ? true : null, text: t })));
      const market = h("input", { type: "text", value: a.marketplace_id || "", placeholder: "Use Test connection to see your store IDs" });
      box.replaceChildren(h("h2", { text: "Amazon connection (read-only)" }),
        h("p", { class: "muted", text: "Optional. With your SP-API private-developer keys, the agent fetches Search Query Performance for your ASINs every week by itself. It only reads; it never changes anything on Amazon." }),
        a.connected ? h("div", { class: "actions", style: "margin-bottom:12px" }, h("span", { class: "tag ok" }, icon("check"), "Connected"),
          h("span", { class: "muted", text: `${a.client_id}, region ${a.region}${a.marketplace_id ? ", store " + a.marketplace_id : ", choose your store"}` })) : null,
        h("div", { class: "grid2" },
          h("label", { class: "field" }, h("span", { text: "LWA client ID" }), id),
          h("label", { class: "field" }, h("span", { text: "LWA client secret" }), secret),
          h("label", { class: "field" }, h("span", { text: "Refresh token" }), token),
          h("label", { class: "field" }, h("span", { text: "Region" }), region),
          h("label", { class: "field" }, h("span", { text: "Store (marketplace ID)" }), market)),
        h("div", { class: "actions" },
          h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Saving…", async () => {
            try { await post("/api/amazon/keys", { client_id: id.value, client_secret: secret.value, refresh_token: token.value, region: region.value, marketplace_id: market.value });
              toast("Amazon keys saved in the secure store"); } catch (err) { toast(err.message, true); } }) }, a.connected ? "Replace keys" : "Save keys"),
          a.connected ? h("button", { class: "btn", onclick: e => busy(e.currentTarget, "Testing…", async () => {
            try { const r = await post("/api/amazon/test");
              out.replaceChildren(h("div", { text: "Your stores:" }), ...r.marketplaces.map(m => h("div", {},
                h("button", { class: "btn small ghost", onclick: e => busy(e.currentTarget, "…", async () => {
                  try { await post("/api/settings", { spapi_marketplace_id: m.id }); toast(`Store set to ${m.domain || m.name}`); }
                  catch (err) { toast(err.message, true); } }) }, "Use"),
                ` ${m.domain || m.name} (${m.id})${m.active ? "" : ", not active"}`)));
            } catch (err) { toast(err.message, true); } }) }, "Test connection") : null,
          a.connected ? h("button", { class: "btn ghost danger", onclick: e => busy(e.currentTarget, "Removing…", async () => {
            try { await post("/api/amazon/remove"); toast("Amazon keys removed"); } catch (err) { toast(err.message, true); } }) }, "Remove") : null),
        out,
        h("p", { class: "faint small", style: "margin-top:10px", text: "Needs the Brand Analytics role on your SP-API app. Ask Seller Support in writing first (see concern C15 in docs)." }));
    };
    draw();
    return { el: box, live: () => { if (JSON.stringify(S.state.amazon) !== box.dataset.sig) draw(); } };
  }

  function healthPanel() {
    const box = h("div", { class: "panel" }, h("h2", { text: "Health and backups" }), h("p", { class: "muted small", text: "Checking…" }));
    const draw = hl => {
      const ic = { ok: ["ok", "check"], warn: ["wait", "alert"], err: ["err", "x"] };
      box.replaceChildren(h("h2", { text: "Health and backups" }),
        h("ul", { class: "alarms" }, hl.checks.map(c => {
          const [cls, i] = ic[c.state] || ic.warn;
          return h("li", {}, h("span", { class: "st " + cls }, icon(i)),
            h("div", {}, h("b", { text: c.name }), h("span", { class: "muted", text: `: ${c.text}${c.ts ? " " + shortTime(c.ts) : ""}` }),
              c.fix ? h("div", { class: "small", style: "color:var(--warn)", text: c.fix }) : null));
        })),
        h("p", { class: "muted small", text: "A backup is a zip of your products, settings, history and progress. It leaves out saved AI answers (they can be asked again) and logs. The last 5 are kept." }),
        h("div", { class: "actions" },
          h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Making a backup…", async () => {
            try { const r = await post("/api/backup"); toast(`Backup saved: ${r.name}`); draw(await api("/api/health")); } catch (err) { toast(err.message, true); } }) }, "Make a backup"),
          h("button", { class: "btn ghost", onclick: e => busy(e.currentTarget, "Checking…", async () => {
            try { draw(await api("/api/health")); toast("Checked"); } catch (err) { toast(err.message, true); } }) }, "Check again")),
        hl.backups.length ? h("table", { class: "rows" }, h("tbody", {}, hl.backups.map(b => h("tr", {},
          h("td", { text: shortTime(b.created) }), h("td", { class: "num muted", text: `${Math.max(1, Math.round(b.size / 1024)).toLocaleString()} KB` }),
          h("td", { style: "text-align:right" }, h("a", { class: "btn small ghost", href: `/api/backup/${encodeURIComponent(b.name)}`, download: b.name }, "Download")))))) : null,
        h("p", { class: "faint small", text: `To restore: close the agent, delete state/ledger.sqlite-wal and state/ledger.sqlite-shm in ${S.state.data_dir} if they are there, then unzip a backup into that folder. Each backup has a RESTORE.txt with the steps (README, 'Backups').` }));
    };
    api("/api/health").then(draw).catch(e => box.append(h("p", { class: "muted", text: e.message })));
    return box;
  }

  // ---------------- settings
  function pageSettings(root) {
    crumb({ text: "Settings" });
    const st = S.state, cfg = st.settings;
    const keyBox = h("div");
    const drawKey = () => {
      const k = S.state.key;
      const input = h("input", { type: "password", placeholder: "sk-ant-…", autocomplete: "off", spellcheck: "false", "aria-label": "New API key" });
      const msg = h("p", { class: "small" });
      const saveBtn = h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Testing the key…", async () => {
        msg.textContent = "";
        try { const r = await post("/api/key", { key: input.value, test: true }); toast(`Key saved in ${r.store}`); input.value = ""; replace.hidden = true; }
        catch (err) { msg.style.color = "var(--err)"; msg.textContent = err.message; }
      }) }, "Test and save key");
      input.addEventListener("keydown", e => { if (e.key === "Enter") saveBtn.click(); });
      const replace = h("div", { hidden: k.set ? true : null }, h("label", { class: "field" }, h("span", { text: k.set ? "New key" : "API key" }), input), h("div", { class: "actions" }, saveBtn));
      keyBox.replaceChildren(
        k.set ? h("div", { class: "actions", style: "margin-bottom:12px" },
          h("span", { class: "tag ok" }, icon("check"), "Key saved"), h("span", { class: "num", text: k.masked }),
          h("span", { class: "muted", text: k.source === "secure store" ? `in ${k.store_name}` : "in the .env file" })) : null,
        k.set ? h("div", { class: "actions" },
          h("button", { class: "btn", onclick: e => busy(e.currentTarget, "Testing…", async () => {
            try { await post("/api/key/test"); toast("Connected. The AI service answered."); } catch (err) { toast(err.message, true); }
          }) }, "Test connection"),
          h("button", { class: "btn", onclick: () => { replace.hidden = !replace.hidden; if (!replace.hidden) input.focus(); } }, "Replace key"),
          k.source === "secure store" ? h("button", { class: "btn ghost danger", onclick: () => modal("Remove the API key?",
            h("p", { class: "muted", text: "The agent can still read keyword files, but can't sort keywords or write drafts until you add a key again." }),
            [{ text: "Cancel" }, { text: "Remove key", cls: "primary", busy: "Removing…", run: async close => { await post("/api/key/delete"); close(); toast("Key removed"); } }]) }, "Remove") : null) : null,
        replace, msg,
        !k.secure_store ? h("p", { class: "small", style: "color:var(--warn)", text: "This computer has no secure key store, so the key has to go in the .env file (LLM_API_KEY=...). On Windows, Credential Manager is used." }) : null);
    };
    drawKey();
    let keySig = JSON.stringify(st.key);

    const sel = (val, allowOff) => h("select", {}, allowOff ? h("option", { value: "off", selected: !val ? true : null, text: "Off" }) : null,
      cfg.choices.map(m => h("option", { value: m, selected: m === val ? true : null, text: modelLabel(m) })));
    const mFast = sel(cfg.model_fast), mMain = sel(cfg.model_main), mStrong = sel(cfg.model_strong, true);
    const total = h("input", { type: "number", min: "1", max: String(st.budget.ceiling), step: "1", value: cfg.budget_total_usd });
    const daily = h("input", { type: "number", min: "0.1", max: String(st.budget.ceiling), step: "0.5", value: cfg.budget_daily_usd });
    const share = h("input", { type: "checkbox", checked: cfg.share_keyword_text ? true : null });
    const review = h("input", { type: "checkbox", checked: cfg.strong_review ? true : null });
    const second = h("input", { type: "checkbox", checked: cfg.second_opinion ? true : null });
    const saveSettings = async (btn, body, label = "Saved") => busy(btn, "Saving…", async () => {
      try { await post("/api/settings", body); toast(label); } catch (err) { toast(err.message, true); }
    });
    const autoBoxes = {};
    const AUTO_TEXT = {
      auto_seeds: ["Accept suggested seed search terms", "Uses the AI's seed terms without asking. You can still change them later."],
      auto_approve: ["Approve the best draft by itself", "Only a draft that passes every rule and the final review. You still paste it into Seller Central."],
      auto_retry: ["Retry failed steps", "Tries a failed step again after 6 hours instead of waiting for you."],
      auto_run_on_files: ["Run when I add keyword files", "Starts a run a few seconds after you drop files in the app."],
    };
    const master = h("input", { type: "checkbox" });
    const syncMaster = () => {
      const on = AUTO_KEYS.filter(k => autoBoxes[k].checked).length;
      master.checked = on === AUTO_KEYS.length; master.indeterminate = on > 0 && on < AUTO_KEYS.length;
    };
    AUTO_KEYS.forEach(k => { autoBoxes[k] = h("input", { type: "checkbox", checked: cfg[k] ? true : null, onchange: syncMaster }); });
    master.addEventListener("change", () => { AUTO_KEYS.forEach(k => { autoBoxes[k].checked = master.checked; }); syncMaster(); });
    syncMaster();
    const batchSel = h("select", { id: "batch-mode" }, [["off", "Off"], ["overnight", "Overnight runs only"], ["always", "Always"]].map(([v, t]) =>
      h("option", { value: v, selected: cfg.batch_mode === v ? true : null, text: t })));
    const watchBox = h("input", { type: "checkbox", checked: cfg.watch_downloads ? true : null });
    const watchFolder = h("input", { type: "text", value: cfg.watch_folder || "", placeholder: cfg.watch_dir });
    const alertsBox = h("input", { type: "checkbox", checked: store.get("alerts") === "1" ? true : null });
    alertsBox.addEventListener("change", async () => {
      if (alertsBox.checked) {
        if (!("Notification" in window)) { toast("This browser can't show alerts", true); alertsBox.checked = false; return; }
        const perm = await Notification.requestPermission();
        if (perm !== "granted") { toast("The browser blocked alerts. Allow them in the address bar.", true); alertsBox.checked = false; return; }
        store.set("alerts", "1"); toast("Alerts on");
      } else { store.del("alerts"); toast("Alerts off"); }
    });
    const schedText = h("span", { class: "muted" });
    const schedTime = h("input", { type: "time", value: "02:30", style: "width:130px" });
    const sandboxW = st.sandbox.worker;
    const amazon = amazonPanel();
    // The worker's allowed hosts can change (Amazon keys saved or removed), so this line follows the live state.
    const netLine = h("span");
    const pauseBox = h("div");
    let pausedNow = null;
    const drawPause = () => {   // follows state.paused, so the button flips as soon as the agent reports it
      pausedNow = S.state.paused;
      pauseBox.replaceChildren(pausedNow
        ? h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Resuming…", async () => {
          try { await post("/api/resume"); toast("Resumed"); } catch (err) { toast(err.message, true); } }) }, "Resume")
        : h("button", { class: "btn", onclick: e => busy(e.currentTarget, "Pausing…", async () => {
          try { await post("/api/pause"); toast("Paused"); } catch (err) { toast(err.message, true); } }) }, "Pause the agent"));
    };
    const theme = store.get("theme") || "dark";

    root.append(h("div", { class: "page-head" }, h("div", {}, h("h1", { text: "Settings" }), h("p", { text: "Changes apply to the next run." }))),
      h("div", { class: "panel" }, h("h2", { text: "Anthropic API key" }), keyBox),
      h("div", { class: "panel" }, h("h2", { text: "Automation" }),
        h("p", { class: "muted", text: "Let the agent decide things by itself instead of waiting for you. Spending limits and every rule check still apply." }),
        h("label", { class: "check", style: "padding-bottom:12px;border-bottom:1px solid var(--line)" }, master,
          h("span", {}, h("b", { text: "Don't wait for me" }), h("span", { class: "muted small", text: "Turns on everything below." }))),
        AUTO_KEYS.map(k => h("label", { class: "check", style: "margin-left:26px" }, autoBoxes[k],
          h("span", {}, h("b", { text: AUTO_TEXT[k][0] }), h("span", { class: "muted small", text: AUTO_TEXT[k][1] })))),
        h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: e => saveSettings(e.currentTarget,
          Object.fromEntries(AUTO_KEYS.map(k => [k, autoBoxes[k].checked])), "Automation saved") }, "Save automation"),
          h("a", { href: "#/agent", class: "small" }, "See what the agent does by itself")),
        h("p", { class: "faint small", style: "margin-top:12px", text: "Always waits for you: downloading files from Seller Central, naming proof for claims, and anything that changes your Amazon listing." })),
      h("div", { class: "panel" }, h("h2", { text: "Save money and time" }),
        h("label", { class: "field", for: "batch-mode" }, h("span", {}, "Half-price mode", tip("Half-price mode")), batchSel,
          h("small", { text: "Anthropic charges half for requests that may wait. Answers can take minutes to hours, so 'Overnight runs only' is the usual choice." })),
        h("label", { class: "check" }, watchBox, h("span", {}, h("b", { text: "Pick up my Seller Central downloads" }),
          h("span", { class: "muted small", text: "Looks in the folder below for new keyword reports and adds them to the right product. Files it can't place wait on the Home page." }))),
        h("label", { class: "field" }, h("span", { text: "Folder to watch" }), watchFolder, h("small", { text: `Leave empty for your Downloads folder (${cfg.watch_dir}).` })),
        h("div", { class: "actions" },
          h("button", { class: "btn primary", onclick: e => saveSettings(e.currentTarget, { batch_mode: batchSel.value, watch_downloads: watchBox.checked, watch_folder: watchFolder.value }) }, "Save"),
          h("button", { class: "btn", onclick: e => busy(e.currentTarget, "Looking…", async () => {
            try {
              const r = await post("/api/inbox/scan");
              let waiting = r.inbox;   // new ones only; the Home page lists every file still waiting
              try { waiting = ((await api("/api/state")).inbox || []).length; } catch { /* keep the scan's count */ }
              toast(`Checked ${r.folder}: ${r.added} added. ${waiting === 1 ? "1 file is" : `${waiting} files are`} waiting for you on the Home page.`);
            } catch (err) { toast(err.message, true); } }) }, "Check the folder now")),
        h("label", { class: "check", style: "margin-top:16px" }, alertsBox, h("span", {}, h("b", { text: "Desktop alerts" }),
          h("span", { class: "muted small", text: "A pop-up when a run finishes or something needs you, while this page is open in your browser." })))),
      amazon.el,
      h("div", { class: "panel" }, h("h2", { text: "AI models" }),
        h("p", { class: "muted", text: "Only Haiku, Sonnet and Opus can be chosen. Fable models are blocked." }),
        h("div", { class: "grid2" },
          h("label", { class: "field" }, h("span", { text: "Sorting and grouping keywords" }), mFast, h("small", { text: "Many small jobs. Haiku is the cheapest." })),
          h("label", { class: "field" }, h("span", { text: "Writing" }), mMain, h("small", { text: "Product card, seed terms and the 3 drafts." })),
          h("label", { class: "field" }, h("span", { text: "Hard cases and final review" }), mStrong, h("small", { text: "Last repair attempt and one review per draft set." }))),
        h("button", { class: "btn primary", onclick: e => saveSettings(e.currentTarget, { model_fast: mFast.value, model_main: mMain.value, model_strong: mStrong.value }) }, "Save models")),
      h("div", { class: "panel" }, h("h2", { text: "Spending limits" }),
        h("p", { class: "muted", text: `Before every AI call the agent books the most it could cost. If that would pass a limit, the call isn't sent. The total can never be more than $${st.budget.ceiling}.` }),
        h("div", { class: "grid2" },
          h("label", { class: "field" }, h("span", { text: "Total limit (US dollars)" }), total),
          h("label", { class: "field" }, h("span", { text: "Daily limit (US dollars)" }), daily)),
        h("button", { class: "btn primary", onclick: e => saveSettings(e.currentTarget, { budget_total_usd: total.value, budget_daily_usd: daily.value }, "Limits saved") }, "Save limits")),
      h("div", { class: "panel" }, h("h2", { text: "What the AI model sees" }),
        h("label", { class: "check" }, share, h("span", {}, h("b", { text: "Send keyword text to the AI model" }),
          h("span", { class: "muted small", text: "Only the words of each search term, never search volumes or ranks. Off means simpler word-matching and weaker drafts." }))),
        h("label", { class: "check" }, review, h("span", {}, h("b", { text: "Final review of every draft set" }),
          h("span", { class: "muted small", text: "The hard-case model checks the 3 drafts against your product card. Usually 5 to 15 cents." }))),
        h("label", { class: "check" }, second, h("span", {}, h("b", {}, "Second opinion on the top keywords", tip("Second opinion")),
          h("span", { class: "muted small", text: "The writing model re-checks the 30 keywords most likely to reach your title. About 1 to 3 cents per product, once." }))),
        h("button", { class: "btn", onclick: e => saveSettings(e.currentTarget, { share_keyword_text: share.checked, strong_review: review.checked, second_opinion: second.checked }) }, "Save")),
      h("div", { class: "panel" }, h("h2", { text: "Schedule" }),
        st.schedule.available ? h("div", {},
          h("p", { class: "muted", text: "Windows runs the agent every night and 5 minutes after you log on, and catches up on missed runs." }),
          h("div", { class: "actions" }, h("span", {}, "Every night at"), schedTime,
            h("button", { class: "btn primary", onclick: e => busy(e.currentTarget, "Setting up…", async () => {
              try { await post("/api/schedule", { install: true, time: schedTime.value }); toast("Schedule saved"); } catch (err) { toast(err.message, true); } }) }, "Save schedule"),
            h("button", { class: "btn ghost", onclick: e => busy(e.currentTarget, "Removing…", async () => {
              try { await post("/api/schedule", { install: false }); toast("Schedule removed"); } catch (err) { toast(err.message, true); } }) }, "Remove")),
          h("p", { style: "margin-top:10px" }, schedText)) : h("p", { class: "muted", text: st.schedule.text })),
      h("div", { class: "panel" }, h("h2", { text: "Sandbox" }),
        h("p", { class: "muted", text: "The agent's work runs in a separate locked-down process. These limits switch on when it starts and can't be switched off from inside." }),
        h("ul", { class: "promise" },
          h("li", {}, icon("shield"), netLine),
          h("li", {}, icon("shield"), `Files: it can only write inside ${sandboxW.files}.`),
          h("li", {}, icon("shield"), "Programs: it can't start any other program."),
          h("li", {}, icon("shield"), "No logging in to Seller Central and no scraping, ever."))),
      h("div", { class: "panel" }, h("h2", { text: "Appearance" }),
        h("div", { class: "actions" }, h("span", { class: "muted", style: "min-width:80px", text: "Colours" }),
          ["dark", "light"].map(t => h("button", { class: "btn" + (t === theme ? " primary" : ""), "aria-pressed": t === theme ? "true" : "false",
            onclick: () => { setTheme(t); route(); } }, t === "dark" ? "Dark" : "Light"))),
        h("div", { class: "actions" }, h("span", { class: "muted", style: "min-width:80px", text: "Text size" }),
          [["normal", "Normal"], ["large", "Larger"]].map(([z, t]) => h("button", { class: "btn" + ((store.get("textSize") || "normal") === z ? " primary" : ""),
            "aria-pressed": (store.get("textSize") || "normal") === z ? "true" : "false", onclick: () => { setTextSize(z); route(); } }, t)))),
      healthPanel(),
      h("div", { class: "panel" }, h("h2", { text: "Pause" }),
        h("p", { class: "muted", text: "Pausing stops the agent at the next safe point. Everything done so far is kept, and it continues from the same place when you resume." }),
        pauseBox));
    const live = () => {
      schedText.textContent = S.state.schedule.text;
      const sig = JSON.stringify(S.state.key);
      if (sig !== keySig) { keySig = sig; drawKey(); }
      amazon.live();
      const hosts = workerHosts();
      netLine.textContent = hosts.length ? `Internet: only ${hosts.join(", ")}. Every other address is refused.` : "Internet: every address is refused.";
      if (S.state.paused !== pausedNow) drawPause();
    };
    live(); S.live = live;
  }

  // ------------------------------------------------------------------ theme + boot
  function setTheme(t) { document.documentElement.dataset.theme = t; store.set("theme", t); }
  function setTextSize(z) { document.documentElement.dataset.size = z; store.set("textSize", z); }
  setTheme(store.get("theme") || "dark");
  setTextSize(store.get("textSize") || "normal");
  // A file dropped outside the drop zones would make the browser open it and leave the control panel.
  const isFileDrag = e => Boolean(e.dataTransfer) && [...e.dataTransfer.types].includes("Files");
  window.addEventListener("dragover", e => { if (isFileDrag(e)) e.preventDefault(); });
  window.addEventListener("drop", e => { if (isFileDrag(e)) e.preventDefault(); });
  hydrateIcons();
  connect();
})();
