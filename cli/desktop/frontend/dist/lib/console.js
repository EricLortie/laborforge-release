// lib/console.js — the session transcript for streamed operations.
//
// The #console element is destroyed and recreated by every view render, so
// the transcript lives HERE, not in the DOM: streamed lines (reset/bootstrap/
// smoke) append to this buffer even while another tab is open, and
// outputCard replays it whenever a console element (re)appears. No line is
// ever lost to a re-render. (Moved verbatim from the pre-refactor main.js.)

import { shared, hooks } from "./state.js";
import { el, sectionTitle } from "../ui/layout.js";

let consoleBuf = "";
const CONSOLE_BUF_CAP = 4000; // lines kept in the session transcript

export function consoleWrite(text, reset) {
  consoleBuf = reset ? text : (consoleBuf ? consoleBuf + "\n" : "") + text;
  const lines = consoleBuf.split("\n");
  if (lines.length > CONSOLE_BUF_CAP) consoleBuf = lines.slice(lines.length - CONSOLE_BUF_CAP).join("\n");
  const c = document.getElementById("console");
  if (c) { c.textContent = consoleBuf; c.scrollTop = c.scrollHeight; }
}

// showConsole resets the transcript and makes sure a console-bearing view is
// visible (jumps to Logs if the current tab has no console element).
export function showConsole(text) {
  if (!["logs", "lifecycle", "disk", "update", "reset", "setup", "health", "backup", "welcome"].includes(shared.currentView)) {
    hooks.navigate("logs");
  }
  consoleWrite(text.replace(/\n+$/, ""), true);
}

export function appendConsole(text) { consoleWrite(text, false); }

// outputCard builds a console-bearing card and replays the session
// transcript into the fresh element.
export function outputCard(subtitle) {
  const wrap = el("div", "card section-card output-card");
  wrap.appendChild(sectionTitle("Output", subtitle || "Command output and streamed progress"));
  const pre = el("pre", "console output-console"); pre.id = "console";
  pre.textContent = consoleBuf; // replay the session transcript into the fresh element
  wrap.appendChild(pre);
  return wrap;
}

// action — the fire-a-backend-command helper shared by simple views: shows
// the label, runs the call, prints output or error, then refreshes status.
export async function action(label, fn) {
  showConsole(label + "…\n");
  try { const out = await fn(); appendConsole((out && out.trim()) || "(done)"); }
  catch (e) { appendConsole("Error: " + e); }
  setTimeout(() => hooks.refresh(), 1000);
}
