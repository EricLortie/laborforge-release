#!/usr/bin/env node

const fs = require('fs');
const path = require('path');

/**
 * Fixes duplicate imports in TypeScript/TSX files
 * Consolidates multiple import statements from the same module into one
 */

function fixDuplicateImports(filePath) {
  const content = fs.readFileSync(filePath, 'utf8');
  const lines = content.split('\n');

  // Track imports by source
  const importsBySource = new Map();
  const importLineIndices = [];
  const nonImportLines = [];

  let inMultiLineImport = false;
  let currentMultiLineImport = '';
  let multiLineStartIndex = -1;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmedLine = line.trim();

    // Check if we're starting or continuing a multi-line import
    if (trimmedLine.startsWith('import ') || inMultiLineImport) {
      if (!inMultiLineImport) {
        // Starting a new import
        currentMultiLineImport = line;
        multiLineStartIndex = i;

        if (!line.includes(';') && !line.includes(' from ') && line.includes('{')) {
          // Multi-line import starting
          inMultiLineImport = true;
        } else {
          // Single line import, process immediately
          processImportLine(currentMultiLineImport, importsBySource);
          importLineIndices.push(i);
          currentMultiLineImport = '';
        }
      } else {
        // Continuing multi-line import
        currentMultiLineImport += '\n' + line;

        if (line.includes(' from ') || line.trim().endsWith(';')) {
          // End of multi-line import
          inMultiLineImport = false;
          processImportLine(currentMultiLineImport, importsBySource);
          // Mark all lines of this import
          for (let j = multiLineStartIndex; j <= i; j++) {
            importLineIndices.push(j);
          }
          currentMultiLineImport = '';
        }
      }
    } else if (!importLineIndices.includes(i)) {
      // Not an import line (or continuation)
      nonImportLines.push({ index: i, line });
    }
  }

  // Build the new file content
  const newLines = [];
  const sortedSources = Array.from(importsBySource.keys()).sort((a, b) => {
    // Sort: React first, then npm packages, then relative imports
    const aIsReact = a === 'react';
    const bIsReact = b === 'react';
    const aIsRelative = a.startsWith('.');
    const bIsRelative = b.startsWith('.');

    if (aIsReact) return -1;
    if (bIsReact) return 1;
    if (!aIsRelative && bIsRelative) return -1;
    if (aIsRelative && !bIsRelative) return 1;
    return a.localeCompare(b);
  });

  // Add consolidated imports
  for (const source of sortedSources) {
    const importData = importsBySource.get(source);
    const importStatement = buildImportStatement(importData, source);
    newLines.push(importStatement);
  }

  // Find where imports ended in original file
  const lastImportIndex = importLineIndices.length > 0 ? Math.max(...importLineIndices) : -1;

  // Add the rest of the file
  let addedBlankLine = false;
  for (const { index, line } of nonImportLines) {
    if (index > lastImportIndex && !addedBlankLine && line.trim() !== '') {
      newLines.push(''); // Add blank line after imports
      addedBlankLine = true;
    }
    newLines.push(line);
  }

  const newContent = newLines.join('\n');

  // Only write if content changed
  if (newContent !== content) {
    fs.writeFileSync(filePath, newContent, 'utf8');
    return true;
  }

  return false;
}

function processImportLine(importLine, importsBySource) {
  const normalized = importLine.replace(/\n/g, ' ').replace(/\s+/g, ' ').trim();

  // Extract source
  const fromMatch = normalized.match(/from\s+['"]([^'"]+)['"]/);
  if (!fromMatch) {
    // Side effect import: import 'module'
    const sideEffectMatch = normalized.match(/^import\s+['"]([^'"]+)['"]/);
    if (sideEffectMatch) {
      const source = sideEffectMatch[1];
      if (!importsBySource.has(source)) {
        importsBySource.set(source, { sideEffect: true });
      }
    }
    return;
  }

  const source = fromMatch[1];

  if (!importsBySource.has(source)) {
    importsBySource.set(source, {
      default: null,
      namespace: null,
      named: new Set(),
      typeNamed: new Set(),
      sideEffect: false
    });
  }

  const data = importsBySource.get(source);

  // Check for type import
  const isTypeImport = normalized.match(/^import\s+type\s+/);

  // Extract default import
  const defaultMatch = normalized.match(/^import\s+(?:type\s+)?(\w+)\s*,?/);
  if (defaultMatch && !normalized.includes('{')) {
    data.default = defaultMatch[1];
  } else if (defaultMatch && normalized.includes('{')) {
    const defaultName = normalized.match(/^import\s+(?:type\s+)?(\w+)\s*,/);
    if (defaultName) {
      data.default = defaultName[1];
    }
  }

  // Extract namespace import
  const namespaceMatch = normalized.match(/\*\s+as\s+(\w+)/);
  if (namespaceMatch) {
    data.namespace = namespaceMatch[1];
  }

  // Extract named imports
  const namedMatch = normalized.match(/\{([^}]+)\}/);
  if (namedMatch) {
    const names = namedMatch[1]
      .split(',')
      .map(n => n.trim())
      .filter(n => n.length > 0)
      .map(n => {
        // Handle "as" aliases
        if (n.includes(' as ')) {
          return n;
        }
        return n;
      });

    const targetSet = isTypeImport ? data.typeNamed : data.named;
    names.forEach(n => targetSet.add(n));
  }
}

function buildImportStatement(data, source) {
  if (data.sideEffect) {
    return `import '${source}'`;
  }

  const parts = [];

  if (data.default) {
    parts.push(data.default);
  }

  if (data.namespace) {
    parts.push(`* as ${data.namespace}`);
  }

  const allNamed = Array.from(data.named);
  const allTypeNamed = Array.from(data.typeNamed);

  if (allNamed.length > 0) {
    const namedStr = allNamed.sort().join(', ');
    if (allNamed.length > 4 || namedStr.length > 80) {
      // Multi-line format
      const namedLines = allNamed.map((n, i) => {
        const prefix = i === 0 ? '  ' : '  ';
        const suffix = i === allNamed.length - 1 ? '' : ',';
        return `${prefix}${n}${suffix}`;
      });
      parts.push('{\n' + namedLines.join('\n') + '\n}');
    } else {
      parts.push(`{ ${namedStr} }`);
    }
  }

  let statement = '';

  if (allTypeNamed.length > 0 && allNamed.length === 0 && !data.default && !data.namespace) {
    // Pure type import
    const typeNamedStr = allTypeNamed.sort().join(', ');
    statement = `import type { ${typeNamedStr} } from '${source}'`;
  } else {
    statement = `import ${parts.join(', ')} from '${source}'`;

    // Add separate type import if needed
    if (allTypeNamed.length > 0) {
      const typeNamedStr = allTypeNamed.sort().join(', ');
      statement += `\nimport type { ${typeNamedStr} } from '${source}'`;
    }
  }

  return statement;
}

function findAllFiles(dir, fileList = []) {
  const files = fs.readdirSync(dir);

  files.forEach(file => {
    const filePath = path.join(dir, file);
    const stat = fs.statSync(filePath);

    if (stat.isDirectory()) {
      // Skip node_modules, dist, build, etc.
      if (!['node_modules', 'dist', 'build', '.git', 'coverage'].includes(file)) {
        findAllFiles(filePath, fileList);
      }
    } else if (file.endsWith('.ts') || file.endsWith('.tsx')) {
      fileList.push(filePath);
    }
  });

  return fileList;
}

// Main execution
const srcDir = path.join(__dirname, 'src');
console.log('🔍 Scanning for TypeScript files...');

const allFiles = findAllFiles(srcDir);
console.log(`📁 Found ${allFiles.length} TypeScript/TSX files`);

let fixedCount = 0;
let errorCount = 0;

console.log('🔧 Fixing duplicate imports...\n');

for (const file of allFiles) {
  try {
    const wasFixed = fixDuplicateImports(file);
    if (wasFixed) {
      fixedCount++;
      const relativePath = path.relative(srcDir, file);
      console.log(`✅ Fixed: ${relativePath}`);
    }
  } catch (error) {
    errorCount++;
    const relativePath = path.relative(srcDir, file);
    console.error(`❌ Error in ${relativePath}:`, error.message);
  }
}

console.log('\n' + '='.repeat(60));
console.log(`✨ Complete!`);
console.log(`   Fixed: ${fixedCount} files`);
console.log(`   Errors: ${errorCount} files`);
console.log(`   Total: ${allFiles.length} files scanned`);
console.log('='.repeat(60));

process.exit(errorCount > 0 ? 1 : 0);
