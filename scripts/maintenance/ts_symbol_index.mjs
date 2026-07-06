/**
 * TypeScript/TSX Symbol Index Export (no source code).
 *
 * Uses the TypeScript compiler API to extract:
 * - Per-file import module specifiers (for dependency / cycle analysis)
 * - Exported functions/classes/consts/interfaces/types/enums
 * - Default exports (functions, classes, anonymous default)
 * - Internal top-level React-style symbols in .tsx (PascalCase function/class, not exported)
 *
 * Run inside the frontend container (recommended):
 *   node scripts/maintenance/ts_symbol_index.mjs --root /app --out /app/exports/symbol_index/typescript.json
 *
 * Options:
 *   --no-internal   Skip internal PascalCase top-level declarations in .tsx
 */

import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

function loadTypescript() {
  const roots = [
    process.cwd(),
    path.join(process.cwd(), "frontend"),
    path.join(__dirname, "..", "..", "frontend"),
    path.join(__dirname, "..", ".."),
  ];
  for (const root of roots) {
    const pkg = path.join(root, "node_modules", "typescript", "package.json");
    if (fs.existsSync(pkg)) {
      try {
        return createRequire(pkg)("typescript");
      } catch (_) {
        /* continue */
      }
    }
  }
  console.error(
    "[ERROR] Could not load `typescript` from node_modules. Run from repo root with frontend installed, or use the frontend Docker container."
  );
  process.exit(2);
}

const ts = loadTypescript();

const SK = () => ts.SyntaxKind;

function readText(p) {
  return fs.readFileSync(p, { encoding: "utf8" });
}

function rel(root, p) {
  return path.relative(root, p).split(path.sep).join("/");
}

function isTsFile(p) {
  return p.endsWith(".ts") || p.endsWith(".tsx");
}

function walk(dir, out) {
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  for (const ent of entries) {
    if (ent.name === "node_modules" || ent.name === "dist" || ent.name === ".vite") continue;
    const full = path.join(dir, ent.name);
    if (ent.isDirectory()) walk(full, out);
    else if (ent.isFile() && isTsFile(full)) out.push(full);
  }
}

function hasExportModifier(node) {
  const mods = node.modifiers || [];
  return mods.some((m) => m.kind === SK().ExportKeyword);
}

function hasDefaultModifier(node) {
  const mods = node.modifiers || [];
  return mods.some((m) => m.kind === SK().DefaultKeyword);
}

function getName(node) {
  if (node.name && typeof node.name.text === "string") return node.name.text;
  return null;
}

function isPascalCase(s) {
  return typeof s === "string" && s.length > 0 && s[0] === s[0].toUpperCase() && s[0] !== s[0].toLowerCase();
}

/** Import declarations anywhere in file (typically top-level). */
function extractImports(sf) {
  const imports = [];

  function visit(node) {
    if (ts.isImportDeclaration(node)) {
      const spec = node.moduleSpecifier?.text;
      if (!spec) {
        ts.forEachChild(node, visit);
        return;
      }
      const line = sf.getLineAndCharacterOfPosition(node.getStart()).line + 1;
      const names = [];
      const cl = node.importClause;
      if (cl) {
        if (cl.name) names.push(`default:${cl.name.text}`);
        if (cl.namedBindings) {
          if (ts.isNamespaceImport(cl.namedBindings)) {
            names.push(`*:${cl.namedBindings.name.text}`);
          } else if (ts.isNamedImports(cl.namedBindings)) {
            for (const el of cl.namedBindings.elements) {
              const n = el.propertyName ? `${el.propertyName.text} as ${el.name.text}` : el.name.text;
              names.push(n);
            }
          }
        }
      }
      imports.push({ module: spec, names, line });
    }
    ts.forEachChild(node, visit);
  }

  visit(sf);
  imports.sort((a, b) => a.line - b.line || a.module.localeCompare(b.module));
  return imports;
}

function extractExports(sf) {
  const exports = [];

  function add(kind, name, extra = {}) {
    if (!name && kind !== "default_anonymous") return;
    exports.push({ kind, name: name || "default", ...extra });
  }

  sf.forEachChild((node) => {
    const SyntaxKind = SK();

    if (ts.isFunctionDeclaration(node)) {
      if (hasExportModifier(node)) {
        add("function", getName(node), {
          async: Boolean(node.modifiers?.some((m) => m.kind === SyntaxKind.AsyncKeyword)),
        });
        return;
      }
      if (hasDefaultModifier(node)) {
        add("default_function", getName(node) || "default");
        return;
      }
      return;
    }

    if (ts.isClassDeclaration(node)) {
      if (hasExportModifier(node)) {
        add("class", getName(node));
        return;
      }
      if (hasDefaultModifier(node)) {
        add("default_class", getName(node) || "default");
        return;
      }
      return;
    }

    if (ts.isInterfaceDeclaration(node) && hasExportModifier(node)) {
      add("interface", getName(node));
      return;
    }
    if (ts.isTypeAliasDeclaration(node) && hasExportModifier(node)) {
      add("type", getName(node));
      return;
    }
    if (ts.isEnumDeclaration(node) && hasExportModifier(node)) {
      add("enum", getName(node));
      return;
    }

    if (ts.isVariableStatement(node) && hasExportModifier(node)) {
      for (const decl of node.declarationList.declarations) {
        if (ts.isIdentifier(decl.name)) {
          add("const", decl.name.text);
        }
      }
      return;
    }

    // export default <expr>
    if (ts.isExportAssignment(node) && node.isExportEquals === false) {
      if (ts.isIdentifier(node.expression)) {
        add("default_export", node.expression.text);
      } else if (ts.isFunctionExpression(node.expression) || ts.isArrowFunction(node.expression)) {
        add("default_anonymous", "default", { form: "function_expression" });
      } else {
        add("default_anonymous", "default", { form: "expression" });
      }
    }
  });

  exports.sort((a, b) => String(a.name).localeCompare(String(b.name)));
  return exports;
}

/** Non-exported PascalCase top-level function/class in TSX (typical React components). */
function extractInternalTsx(sf, filePath) {
  if (!filePath.endsWith(".tsx")) return [];

  const internal = [];

  sf.forEachChild((node) => {
    if (ts.isFunctionDeclaration(node) && getName(node) && isPascalCase(getName(node))) {
      if (!hasExportModifier(node) && !hasDefaultModifier(node)) {
        internal.push({
          kind: "internal_function",
          name: getName(node),
          line: sf.getLineAndCharacterOfPosition(node.getStart()).line + 1,
        });
      }
      return;
    }
    if (ts.isClassDeclaration(node) && getName(node) && isPascalCase(getName(node))) {
      if (!hasExportModifier(node) && !hasDefaultModifier(node)) {
        internal.push({
          kind: "internal_class",
          name: getName(node),
          line: sf.getLineAndCharacterOfPosition(node.getStart()).line + 1,
        });
      }
    }
  });

  internal.sort((a, b) => a.name.localeCompare(b.name));
  return internal;
}

function main() {
  const argv = process.argv.slice(2);
  const getArg = (k, def) => {
    const idx = argv.indexOf(k);
    if (idx === -1) return def;
    return argv[idx + 1] ?? def;
  };

  const noInternal = argv.includes("--no-internal");
  const root = path.resolve(getArg("--root", process.cwd()));
  const outPath = path.resolve(getArg("--out", ""));
  if (!outPath) {
    console.error("[ERROR] --out is required");
    process.exit(2);
  }

  const candidates = [path.join(root, "frontend", "src"), path.join(root, "src")];
  const targets = candidates.filter((p) => fs.existsSync(p));
  if (targets.length === 0) {
    console.error(`[ERROR] No TypeScript source roots found under root=${root}. Tried: ${candidates.join(", ")}`);
    process.exit(2);
  }

  const files = [];
  for (const t of targets) walk(t, files);

  const results = [];
  const errors = [];
  let exportCount = 0;
  let importCount = 0;

  for (const f of files.sort((a, b) => a.localeCompare(b))) {
    const txt = readText(f);
    try {
      const sf = ts.createSourceFile(f, txt, ts.ScriptTarget.Latest, true, f.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
      const imports = extractImports(sf);
      const exports = extractExports(sf);
      const internal = noInternal ? [] : extractInternalTsx(sf, f);
      importCount += imports.length;
      exportCount += exports.length + internal.length;
      results.push({
        file: rel(root, f),
        imports,
        exports,
        internal_symbols: internal,
      });
    } catch (e) {
      errors.push({ file: rel(root, f), error: String(e) });
    }
  }

  const payload = {
    kind: "typescript_symbol_index",
    version: "2.0",
    root,
    summary: {
      files_indexed: results.length,
      import_declarations: importCount,
      export_and_internal_symbols: exportCount,
      parse_errors: errors.length,
      include_internal_tsx: !noInternal,
    },
    files: results,
    errors,
  };

  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.writeFileSync(outPath, JSON.stringify(payload, null, 2), { encoding: "utf8" });

  console.log(
    `[OK] TS: ${results.length} files, ${importCount} imports, ${exportCount} export/internal symbols, ${errors.length} errors`
  );

  if (errors.length > 0) process.exit(1);
  process.exit(0);
}

main();
