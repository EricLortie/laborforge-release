// lib/dom.js — escaping + DOM plumbing. The Console renders via innerHTML
// template composition; the safety contract is that every DATA interpolation
// goes through esc() (components do this internally) and anything deliberately
// unescaped is wrapped in raw() so it greps.

// esc escapes untrusted text before injecting into innerHTML. Attribute-safe
// for double- AND single-quoted attributes. Tolerates null/undefined/numbers.
// (Lifted from the pre-refactor escHtml, strengthened with &#39;.)
export function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// raw marks a string as intentionally-trusted HTML. It is a passthrough —
// its whole value is that `raw(` is greppable at every escape bypass.
export const raw = (html) => String(html ?? "");

export const qs = (sel, root = document) => root.querySelector(sel);
export const qsa = (sel, root = document) => Array.from(root.querySelectorAll(sel));

// delegate wires ONE listener on a view container for all descendants
// matching `selector` (components emit data-action). Survives innerHTML
// repaints — no per-element rebinding after each render.
export function delegate(root, selector, type, handler) {
  const fn = (e) => {
    const target = e.target.closest(selector);
    if (target && root.contains(target)) handler(e, target);
  };
  root.addEventListener(type, fn);
  return () => root.removeEventListener(type, fn);
}
