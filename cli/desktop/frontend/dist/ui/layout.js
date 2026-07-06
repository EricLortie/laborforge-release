// ui/layout.js — the Console's original element-based layout helpers, moved
// VERBATIM from the pre-refactor main.js. Views compose these for structure
// (cards, flows, action rows) and the g-* string components
// (ui/components.js) for data display. Do not restyle here — the CSS layer
// (tokens + aliases) carries the theme.

export function el(tag, cls) { const e = document.createElement(tag); if (cls) e.className = cls; return e; }
export function textEl(t) { const p = el("p"); p.textContent = t; return p; }

export function sectionTitle(title, subtitle) {
  const head = el("div", "panel-head section-title");
  const h = el("h2"); h.textContent = title; head.appendChild(h);
  if (subtitle) { const s = el("span"); s.textContent = subtitle; head.appendChild(s); }
  return head;
}

export function sectionCard(title, subtitle, body) {
  const c = el("div", "card section-card");
  c.appendChild(sectionTitle(title, subtitle));
  if (body) c.appendChild(body);
  return c;
}

export function viewFlow(items) {
  const flow = el("div", "view-flow");
  const list = Array.isArray(items) ? items : arguments;
  for (const item of list) if (item) flow.appendChild(item);
  return flow;
}

export function actionRow(...items) {
  const row = el("div", "action-row");
  for (const item of items) if (item) row.appendChild(item);
  return row;
}

// intro: an orienting paragraph for the top of a tab (first-time-user copy).
// TRUSTED-HTML input — call sites pass literal copy, never data.
export function intro(html) { const p = el("p", "intro"); p.innerHTML = html; return p; }
// sectionHint: a one-line explainer placed inside a card body. Trusted HTML.
export function sectionHint(html) { const p = el("p", "hint section-hint"); p.innerHTML = html; return p; }

export function button(label, primary, onClick) {
  const b = el("button", primary ? "primary" : "secondary");
  b.textContent = label;
  b.onclick = onClick;
  return b;
}

// planEl renders bootstrap plan steps. Step fields come from the Go backend's
// static plan definitions (not remote data) — interpolated as trusted copy,
// matching the pre-refactor behavior.
export function planEl(steps) {
  const ol = el("ol");
  for (const s of steps) {
    const li = el("li");
    const tags = [s.needs_elevation && "needs admin", s.may_reboot && "may restart"].filter(Boolean).join(", ");
    li.innerHTML = `<b>${s.title}</b> — ${s.detail}` + (tags ? ` <em>(${tags})</em>` : "");
    ol.appendChild(li);
  }
  return ol;
}

export async function safe(fn, fallback) { try { return await fn(); } catch (_) { return fallback; } }

// actionMenu — a button that opens a grouped popover of actions. Sections are
// built FRESH on every open (buildSections is a function), so menus stay
// current with live state without any re-render plumbing. Dismisses on
// outside-click, Escape, or item activation.
//
//   actionMenu("Actions", () => [
//     { title: "Fix", items: [{ label, hint, sev, onClick }] },
//     { title: "Routine", items: [...] },
//   ])
export function actionMenu(label, buildSections) {
  const wrap = el("div", "menu-wrap");
  const btn = el("button", "secondary menu-btn");
  btn.type = "button";
  btn.innerHTML = `${label} <span class="menu-caret">▾</span>`;
  wrap.appendChild(btn);

  let pop = null;
  let offDoc = null;
  const close = () => {
    if (pop) { pop.remove(); pop = null; }
    if (offDoc) { document.removeEventListener("mousedown", offDoc, true); document.removeEventListener("keydown", onKey, true); offDoc = null; }
    btn.classList.remove("open");
  };
  const onKey = (e) => { if (e.key === "Escape") close(); };

  btn.onclick = () => {
    if (pop) { close(); return; }
    const sections = (buildSections() || []).filter((s) => s && s.items && s.items.length);
    pop = el("div", "menu-pop");
    if (!sections.length) {
      const none = el("div", "menu-empty"); none.textContent = "Nothing to do right now.";
      pop.appendChild(none);
    }
    for (const s of sections) {
      if (s.title) { const h = el("div", "menu-title"); h.textContent = s.title; pop.appendChild(h); }
      for (const it of s.items) {
        const item = el("button", "menu-item" + (it.sev ? " " + it.sev : ""));
        item.type = "button";
        const l = el("span", "menu-item-label"); l.textContent = it.label; item.appendChild(l);
        if (it.hint) { const h = el("span", "menu-item-hint"); h.textContent = it.hint; item.appendChild(h); }
        if (it.disabled) item.disabled = true;
        item.onclick = () => { close(); it.onClick && it.onClick(); };
        pop.appendChild(item);
      }
    }
    wrap.appendChild(pop);
    btn.classList.add("open");
    offDoc = (e) => { if (!wrap.contains(e.target)) close(); };
    document.addEventListener("mousedown", offDoc, true);
    document.addEventListener("keydown", onKey, true);
  };
  return wrap;
}
