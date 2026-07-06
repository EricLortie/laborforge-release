// views/disk.js — the Disk tab: Docker disk usage report plus reclaim actions
// (prune cache/dangling images, compact the WSL2 virtual disk on Windows).
// Migrated verbatim from the pre-refactor main.js:
//   · viewDisk  — lines 3262-3287 (usage card, Prune → loadDisk chain, Compact)
//   · loadDisk  — lines 3624-3634 (#disk-df df text; #disk-vhdx WSL2 vhdx size
//     + C: drive free, textContent, shown only when d.windows && d.vhdx_path)
// Dropped (dead pre-refactor): none.

import { getApp } from "../lib/app.js";
import { action, outputCard } from "../lib/console.js";
import { el, sectionCard, sectionHint, viewFlow, actionRow, intro, button } from "../ui/layout.js";
import { skeleton, emptyState } from "../ui/components.js";

function viewDisk(v) {
  const usage = el("div", "card-body");
  const pre = el("pre"); pre.id = "disk-df"; pre.innerHTML = skeleton({ lines: 4 });
  const note = el("p", "hint"); note.id = "disk-vhdx";
  usage.appendChild(pre); usage.appendChild(note);

  const reclaimBody = el("div", "card-body");
  reclaimBody.appendChild(sectionHint(
    "<b>Prune</b> removes unused build cache and dangling images — always safe. " +
    "<b>Compact</b> shrinks Docker's Windows virtual disk back to its real size; it needs " +
    "administrator rights and the stack stopped, and can take a few minutes."));
  reclaimBody.appendChild(actionRow(
    button("Prune cache + dangling images", false, () => action("Pruning Docker", () => getApp().DiskPrune()).then(loadDisk)),
    button("Compact WSL2 disk", false, () => action("Compacting disk", () => getApp().DiskCompact()))));

  v.appendChild(viewFlow([
    intro(
      "How much disk LaborForge is using. Docker steadily accumulates images and build cache, " +
      "and on Windows its virtual disk grows but never shrinks on its own — so this tab lets " +
      "you reclaim that space when free space gets tight."),
    sectionCard("Disk usage", "Docker images, build cache, and WSL2 virtual disk", usage),
    sectionCard("Reclaim space", "Prune unused layers or compact the Windows virtual disk", reclaimBody),
    outputCard("Disk operation output"),
  ]));
  loadDisk();
}

async function loadDisk() {
  const app = getApp();
  if (!app) return;
  try {
    const d = await app.Disk();
    const pre = document.getElementById("disk-df");
    if (pre) {
      if (d.docker_df) pre.textContent = d.docker_df;
      else pre.innerHTML = emptyState("No disk usage data reported");
    }
    const note = document.getElementById("disk-vhdx");
    if (note && d.windows && d.vhdx_path) note.textContent = `WSL2 disk: ${d.vhdx_size_gb.toFixed(1)} GB  |  C: free: ${d.drive_free_gb.toFixed(1)} GB`;
  } catch (_) {}
}

export default {
  id: "disk",
  title: "Disk",
  render: viewDisk,
};
