/**
 * TypeScript module graph + cycle detection from typescript_symbol_index v2 JSON.
 *
 * Resolves relative and @/ imports to indexed files under frontend/src (or src).
 *
 *   node scripts/maintenance/ts_codebase_analysis.mjs --in typescript.json --out ts_analysis.json
 *
 * Optional: --top-externals — include `top_external_modules` (npm package import histogram).
 * Default omits that field; internal graph and cycles are always first-party only.
 */

import fs from "node:fs";
import path from "node:path";

function readJson(p) {
  return JSON.parse(fs.readFileSync(p, { encoding: "utf8" }));
}

/** Normalize to posix-style relative path */
function toRel(rootAbs, absFile) {
  return path.relative(rootAbs, absFile).split(path.sep).join("/");
}

function tryResolve(fromFileRel, spec, rootAbs, fileSet) {
  const fromDir = path.dirname(path.join(rootAbs, fromFileRel));

  let candidateAbs;
  if (spec.startsWith("@/")) {
    const rest = spec.slice(2);
    const roots = [
      path.join(rootAbs, "frontend", "src", rest),
      path.join(rootAbs, "src", rest),
    ];
    candidateAbs = roots.find((r) => fs.existsSync(r) || fs.existsSync(r + ".ts") || fs.existsSync(r + ".tsx")) || roots[0];
  } else if (spec.startsWith(".") && (spec.startsWith("./") || spec.startsWith("../"))) {
    candidateAbs = path.resolve(fromDir, spec);
  } else {
    return null;
  }

  const suffixes = ["", ".ts", ".tsx", "/index.ts", "/index.tsx"];
  for (const suf of suffixes) {
    const p = candidateAbs.endsWith(suf) ? candidateAbs : candidateAbs + suf;
    if (fs.existsSync(p) && fs.statSync(p).isFile()) {
      const rel = toRel(rootAbs, p);
      if (fileSet.has(rel)) return rel;
    }
  }
  const asDir = candidateAbs;
  if (fs.existsSync(asDir) && fs.statSync(asDir).isDirectory()) {
    for (const suf of ["/index.ts", "/index.tsx"]) {
      const p = asDir + suf;
      if (fs.existsSync(p)) {
        const rel = toRel(rootAbs, p);
        if (fileSet.has(rel)) return rel;
      }
    }
  }
  return null;
}

/** Tarjan SCC */
function tarjanSCC(adj) {
  let index = 0;
  const stack = [];
  const onStack = new Set();
  const indices = new Map();
  const lowlink = new Map();
  const sccs = [];

  function strongConnect(v) {
    indices.set(v, index);
    lowlink.set(v, index);
    index += 1;
    stack.push(v);
    onStack.add(v);

    for (const w of adj.get(v) || []) {
      if (!indices.has(w)) {
        strongConnect(w);
        lowlink.set(v, Math.min(lowlink.get(v), lowlink.get(w)));
      } else if (onStack.has(w)) {
        lowlink.set(v, Math.min(lowlink.get(v), indices.get(w)));
      }
    }

    if (lowlink.get(v) === indices.get(v)) {
      const comp = [];
      let w;
      do {
        w = stack.pop();
        onStack.delete(w);
        comp.push(w);
      } while (w !== v);
      sccs.push(comp);
    }
  }

  for (const v of adj.keys()) {
    if (!indices.has(v)) strongConnect(v);
  }
  return sccs;
}

function main() {
  const argv = process.argv.slice(2);
  const getArg = (k, def) => {
    const i = argv.indexOf(k);
    return i === -1 ? def : argv[i + 1] ?? def;
  };
  const inPath = path.resolve(getArg("--in", ""));
  const outPath = path.resolve(getArg("--out", ""));
  if (!inPath || !outPath) {
    console.error("[ERROR] --in and --out required");
    process.exit(2);
  }

  const includeTopExternals = argv.includes("--top-externals");

  const data = readJson(inPath);
  const rootAbs = path.resolve(data.root || process.cwd());
  const files = data.files || [];
  const fileSet = new Set(files.map((f) => f.file));

  const adj = new Map();
  for (const f of files) {
    if (!adj.has(f.file)) adj.set(f.file, new Set());
  }

  const externalImports = new Map();

  for (const f of files) {
    for (const imp of f.imports || []) {
      const spec = imp.module;
      if (!spec) continue;
      if (spec.startsWith(".") || spec.startsWith("@/")) {
        const resolved = tryResolve(f.file, spec, rootAbs, fileSet);
        if (resolved) {
          adj.get(f.file).add(resolved);
        }
      } else if (includeTopExternals) {
        externalImports.set(spec, (externalImports.get(spec) || 0) + 1);
      }
    }
  }

  const sccs = tarjanSCC(adj);
  const circular = sccs.filter((c) => c.length > 1 || (c.length === 1 && adj.get(c[0])?.has(c[0])));

  const incoming = new Map();
  for (const f of fileSet) incoming.set(f, 0);
  for (const [from, tos] of adj) {
    for (const to of tos) {
      incoming.set(to, (incoming.get(to) || 0) + 1);
    }
  }

  const hubs = [...incoming.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 30)
    .map(([file, count]) => ({ file, incoming_edge_count: count }));

  const topExternals = includeTopExternals
    ? [...externalImports.entries()]
        .sort((a, b) => b[1] - a[1])
        .slice(0, 40)
        .map(([module, count]) => ({ module, import_count: count }))
    : [];

  const edgeCount = [...adj.values()].reduce((s, st) => s + st.size, 0);

  const out = {
    kind: "typescript_codebase_analysis",
    version: "1.1",
    source_index: path.basename(inPath),
    summary: {
      files: fileSet.size,
      internal_dependency_edges: edgeCount,
      strongly_connected_components: sccs.length,
      suspected_circular_groups: circular.length,
      top_externals_included: includeTopExternals,
    },
    dependency_graph: {
      format: "adjacency_from_file_to_set_of_targets",
      note: "Only . / @/ imports resolved to indexed TS/TSX files",
    },
    circular_dependency_groups: circular.map((c) => ({ files: c.sort() })),
    most_incoming: hubs,
  };
  if (includeTopExternals) {
    out.top_external_modules = topExternals;
  }

  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.writeFileSync(outPath, JSON.stringify(out, null, 2), { encoding: "utf8" });
  console.log(
    `[OK] TS analysis: ${fileSet.size} files, ${edgeCount} edges, ${circular.length} circular groups`
  );
}

main();
