// ui/picker.js — imperative, GameTheme-styled selection/filter components for
// entity lists that outgrow inline chips.
//
// Two shapes, one shared filter model:
//   · entityPicker — a MODAL for composing a selection out of many items
//     (search + faceted filters + multi-select + confirm). For "pick from many
//     and leave" flows (seed roster, assign-agents, export scope).
//   · filterBar — an INLINE search + facet row placed above a table/list for
//     "review many in place" flows (the Integrations audit). No modal — the
//     caller re-renders its rows through the match function.
//
// These are imperative (create + mount DOM, manage lifecycle) like actionMenu,
// not string-returning like the g-* primitives.

import { el } from "./layout.js";

// --- shared faceted-filter model --------------------------------------------
// facets: [{ label, options: [{ id, label, test(item) }] }]
// An item passes when: the query matches its search text (case-insensitive
// substring) AND, for every facet GROUP that has ≥1 active option, the item
// matches ≥1 active option in that group (AND across groups, OR within).

function makeFilterState() {
  return { query: "", active: new Map() /* groupIndex -> Set<optionId> */ };
}

function itemPasses(item, state, facets, searchText) {
  const q = (state.query || "").trim().toLowerCase();
  if (q) {
    const hay = String(searchText ? searchText(item) : item.label || "").toLowerCase();
    if (!hay.includes(q)) return false;
  }
  for (let gi = 0; gi < facets.length; gi++) {
    const active = state.active.get(gi);
    if (!active || !active.size) continue; // inactive group → no constraint
    const opts = facets[gi].options || [];
    const ok = opts.some((o) => active.has(o.id) && o.test(item));
    if (!ok) return false;
  }
  return true;
}

// renderFacetRow builds the facet-chip UI for `facets` bound to `state`, calling
// onChange() whenever a chip toggles. Reused by both components.
function renderFacetRow(facets, state, onChange) {
  const wrap = el("div", "pk-facets");
  facets.forEach((group, gi) => {
    if (!group.options || !group.options.length) return;
    const g = el("div", "pk-facet-group");
    if (group.label) { const l = el("span", "pk-facet-label"); l.textContent = group.label; g.appendChild(l); }
    for (const opt of group.options) {
      const chip = el("button", "pk-facet-chip");
      chip.type = "button";
      chip.textContent = opt.label;
      const sync = () => {
        const set = state.active.get(gi);
        chip.classList.toggle("on", !!(set && set.has(opt.id)));
      };
      chip.onclick = () => {
        let set = state.active.get(gi);
        if (!set) { set = new Set(); state.active.set(gi, set); }
        if (set.has(opt.id)) set.delete(opt.id); else set.add(opt.id);
        sync();
        onChange();
      };
      sync();
      g.appendChild(chip);
    }
    wrap.appendChild(g);
  });
  return wrap;
}

// --- modal primitive --------------------------------------------------------

// modal({ title, subtitle, body, footer, onClose, size }) → { close }
// body/footer are DOM nodes. Dismiss on Escape, backdrop click, the × button,
// or close(). GameTheme dialog treatment via .g-modal-* classes.
export function modal({ title = "", subtitle = "", body = null, footer = null, onClose = null, size = "md" } = {}) {
  const backdrop = el("div", "g-modal-backdrop");
  const dlg = el("div", "g-modal g-modal-" + size);
  dlg.setAttribute("role", "dialog");
  dlg.setAttribute("aria-modal", "true");

  const head = el("div", "g-modal-head");
  const titles = el("div", "g-modal-titles");
  if (title) { const h = el("h2"); h.textContent = title; titles.appendChild(h); }
  if (subtitle) { const s = el("p", "g-modal-sub"); s.textContent = subtitle; titles.appendChild(s); }
  head.appendChild(titles);
  const x = el("button", "g-modal-x"); x.type = "button"; x.innerHTML = "&times;"; x.title = "Close";
  head.appendChild(x);
  dlg.appendChild(head);

  const bodyWrap = el("div", "g-modal-body");
  if (body) bodyWrap.appendChild(body);
  dlg.appendChild(bodyWrap);

  if (footer) { const f = el("div", "g-modal-foot"); f.appendChild(footer); dlg.appendChild(f); }

  backdrop.appendChild(dlg);

  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    document.removeEventListener("keydown", onKey, true);
    backdrop.remove();
    if (onClose) onClose();
  };
  const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  x.onclick = close;
  backdrop.addEventListener("mousedown", (e) => { if (e.target === backdrop) close(); });
  document.addEventListener("keydown", onKey, true);

  document.body.appendChild(backdrop);
  return { close, el: dlg, bodyEl: bodyWrap };
}

// --- entityPicker (modal multi-select) --------------------------------------
// entityPicker({ title, subtitle, items, selected, facets, searchText,
//   itemTitle, itemMeta, itemDescription, itemTags, confirmLabel, onConfirm })
//   items: [{ id, label, ... }]
//   selected: Set|Array of ids currently selected
//   facets: shared facet-group model (optional)
//   searchText(item) -> string to search (default: label)
//   itemTitle(item)       -> bold primary line (default: label)
//   itemMeta(item)        -> secondary line under the title (optional)
//   itemDescription(item) -> clamped blurb line (optional)
//   itemTags(item)        -> array of chip strings or {text, kind} descriptors;
//                            kind drives the chip class (e.g. "model" vs "tag")
//   onConfirm(Set<id>) — called with the final selection on Confirm
const RENDER_CAP = 400; // soft cap; beyond this, prompt to refine the search
const TAG_CAP = 6;      // chips shown per row before collapsing to "+N"

export function entityPicker(opts = {}) {
  const items = opts.items || [];
  const facets = opts.facets || [];
  const searchText = opts.searchText || ((i) => i.label || i.id);
  // Row detail callbacks (all optional): title is the bold primary line, meta a
  // secondary line, description a clamped blurb, tags an array of chip strings or
  // {text, kind} descriptors. All rendered via textContent — safe for backend data.
  const itemTitle = opts.itemTitle || ((i) => i.label || i.id);
  const itemMeta = opts.itemMeta || (() => "");
  const itemDescription = opts.itemDescription || (() => "");
  const itemTags = opts.itemTags || (() => []);
  const selected = new Set(opts.selected instanceof Set ? opts.selected : (opts.selected || []));
  const state = makeFilterState();

  const list = el("div", "pk-list");
  const countEl = el("span", "pk-count");

  const filtered = () => items.filter((it) => itemPasses(it, state, facets, searchText));

  const repaint = () => {
    const shown = filtered();
    list.replaceChildren();
    const cap = shown.slice(0, RENDER_CAP);
    for (const it of cap) {
      const row = el("label", "pk-row");
      const cb = el("input"); cb.type = "checkbox"; cb.checked = selected.has(it.id);
      cb.onchange = () => {
        if (cb.checked) selected.add(it.id); else selected.delete(it.id);
        updateCount();
      };
      row.appendChild(cb);
      const txt = el("div", "pk-row-text");
      const lab = el("div", "pk-row-label"); lab.textContent = itemTitle(it); txt.appendChild(lab);
      const m = itemMeta(it);
      if (m) { const meta = el("div", "pk-row-meta"); meta.textContent = m; txt.appendChild(meta); }
      const d = itemDescription(it);
      if (d) { const desc = el("div", "pk-row-desc"); desc.textContent = d; txt.appendChild(desc); }
      const tags = itemTags(it) || [];
      if (tags.length) {
        const tw = el("div", "pk-row-tags");
        tags.slice(0, TAG_CAP).forEach((t) => {
          const o = (typeof t === "string") ? { text: t, kind: "tag" } : (t || {});
          if (!o.text) return;
          const c = el("span", "pk-tag pk-tag-" + (o.kind || "tag"));
          c.textContent = o.text;
          tw.appendChild(c);
        });
        if (tags.length > TAG_CAP) {
          const more = el("span", "pk-tag pk-tag-more");
          more.textContent = "+" + (tags.length - TAG_CAP);
          tw.appendChild(more);
        }
        txt.appendChild(tw);
      }
      row.appendChild(txt);
      list.appendChild(row);
    }
    if (shown.length > RENDER_CAP) {
      const more = el("div", "pk-more");
      more.textContent = `Showing ${RENDER_CAP} of ${shown.length} — refine the search to see the rest.`;
      list.appendChild(more);
    }
    if (!shown.length) {
      const none = el("div", "pk-empty"); none.textContent = "No matches."; list.appendChild(none);
    }
    updateCount(shown);
  };

  function updateCount(shown) {
    const total = items.length;
    countEl.textContent = `${selected.size} of ${total} selected` +
      (state.query || anyFacetActive() ? ` · ${(shown || filtered()).length} shown` : "");
  }
  function anyFacetActive() {
    for (const s of state.active.values()) if (s.size) return true;
    return false;
  }

  // Body: search + facets + select-all row + list
  const bodyEl = el("div", "pk-body");
  const search = el("input", "pk-search");
  search.type = "text"; search.placeholder = opts.searchPlaceholder || "Search…";
  search.autocomplete = "off"; search.spellcheck = false;
  search.oninput = () => { state.query = search.value; repaint(); };
  bodyEl.appendChild(search);

  if (facets.length) bodyEl.appendChild(renderFacetRow(facets, state, repaint));

  const bulk = el("div", "pk-bulk");
  const selAll = el("button", "g-btn g-btn-ghost pk-bulk-btn"); selAll.type = "button"; selAll.textContent = "Select all shown";
  selAll.onclick = () => { for (const it of filtered()) selected.add(it.id); repaint(); };
  const selNone = el("button", "g-btn g-btn-ghost pk-bulk-btn"); selNone.type = "button"; selNone.textContent = "Clear shown";
  selNone.onclick = () => { for (const it of filtered()) selected.delete(it.id); repaint(); };
  bulk.appendChild(selAll); bulk.appendChild(selNone); bulk.appendChild(countEl);
  bodyEl.appendChild(bulk);

  bodyEl.appendChild(list);

  // Footer: cancel + confirm
  const foot = el("div", "pk-foot-actions");
  const cancel = el("button", "g-btn g-btn-secondary"); cancel.type = "button"; cancel.textContent = "Cancel";
  const confirm = el("button", "g-btn g-btn-primary"); confirm.type = "button"; confirm.textContent = opts.confirmLabel || "Apply";
  foot.appendChild(cancel); foot.appendChild(confirm);

  const m = modal({ title: opts.title || "Select", subtitle: opts.subtitle || "", body: bodyEl, footer: foot, size: opts.size || "lg" });
  cancel.onclick = m.close;
  confirm.onclick = () => { m.close(); if (opts.onConfirm) opts.onConfirm(selected); };

  repaint();
  setTimeout(() => search.focus(), 0);
  return m;
}

// --- filterBar (inline) -----------------------------------------------------
// filterBar({ placeholder, facets, searchText, onChange }) → HTMLElement
// onChange(matchFn) fires on every change; matchFn(item) => bool applies the
// current query + facets. The caller filters its own rows through matchFn and
// re-renders. Keeps the filter logic here, rendering with the caller.
export function filterBar(opts = {}) {
  const facets = opts.facets || [];
  const searchText = opts.searchText || ((i) => i.label || i.id);
  const state = makeFilterState();

  const bar = el("div", "g-filterbar");
  const search = el("input", "g-filterbar-search");
  search.type = "text"; search.placeholder = opts.placeholder || "Filter…";
  search.autocomplete = "off"; search.spellcheck = false;
  bar.appendChild(search);

  const fire = () => { if (opts.onChange) opts.onChange((item) => itemPasses(item, state, facets, searchText)); };
  search.oninput = () => { state.query = search.value; fire(); };
  if (facets.length) bar.appendChild(renderFacetRow(facets, state, fire));

  return bar;
}
