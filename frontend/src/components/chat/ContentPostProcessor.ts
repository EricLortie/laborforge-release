import { getMarkdownNormalizationConfig, type MarkdownNormalizationConfig } from '../../config/markdownNormalization'
import { MATH_RENDERING_ENABLED } from '../../config/mathRendering'
/**
 * Unified Content Post-Processing Pipeline
 * 
 * Transforms raw content (markdown, JSON, HTML, etc.) into safe, renderable HTML.
 * Plugin-based architecture for extensibility.
 * 
 * This is a pipeline invariant: content MUST be properly processed before rendering.
 */



export interface ContentPostProcessor {
  name: string;
  priority: number;  // Lower = runs first
  process(content: string, context?: ProcessingContext): string;
}

export interface ProcessingContext {
  contentType: 'markdown' | 'json' | 'html' | 'plain';
  hasCodeBlocks: boolean;
  hasTables: boolean;
  hasLists: boolean;
  source: 'llm' | 'tool' | 'user';
  normalizationConfig?: MarkdownNormalizationConfig;  // Optional: for paragraph normalization
}

/**
 * Base processor registry
 */
class ContentPostProcessorRegistry {
  private processors: ContentPostProcessor[] = [];
  
  register(processor: ContentPostProcessor): void {
    this.processors.push(processor);
    // Sort by priority (lower = first)
    this.processors.sort((a, b) => a.priority - b.priority);
  }
  
  process(content: string, context: ProcessingContext): string {
    let processed = content;
    
    for (const processor of this.processors) {
      try {
        processed = processor.process(processed, context);
      } catch (error) {
        console.error(`[ContentPostProcessor] ${processor.name} failed:`, error);
        // Continue with next processor (error isolation)
      }
    }
    
    return processed;
  }
}

// Global registry
const registry = new ContentPostProcessorRegistry();

/**
 * Helper function: Normalize paragraph boundaries using deterministic rules
 * (Extracted from MarkdownRenderer for reuse)
 */
function normalizeParagraphBoundaries(
  content: string,
  config?: MarkdownNormalizationConfig
): string {
  // Default to 'balanced' style — matches the documented default in
  // markdownNormalization.ts (defaultMarkdownNormalizationConfig.style)
  // and respects standard markdown semantics: single \n is a soft break
  // within a paragraph, double \n is a paragraph break.
  //
  // The previous 'blocky' default was actively harmful during streaming:
  // when the SSE token stream produces an accumulated string with
  // internal newlines (which happens for several providers), the
  // requireCapitalization=false rule inserted a paragraph break between
  // every adjacent non-empty line — turning every word into its own
  // <p>. Reproduced 2026-06-03 with Tarot of the Times on openrouter.
  //
  // Callers that genuinely need aggressive break behavior (e.g. for
  // agent-authored long-form content with lazy newlines) can still
  // opt in explicitly via the normalizationConfig prop; no call site
  // currently does.
  const normalizationConfig = config || getMarkdownNormalizationConfig('balanced');
  
  if (!content || typeof content !== 'string') {
    return '';
  }

  const lines = content.split('\n');
  const normalized: string[] = [];
  let inCodeBlock = false;
  let inList = false;
  let inTable = false;
  let inMath = false;  // inside a multi-line $$ … $$ display-math block

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmed = line.trim();
    const nextLine = lines[i + 1];
    const nextTrimmed = nextLine?.trim() || '';
    
    // Track context
    if (trimmed.startsWith('```')) {
      inCodeBlock = !inCodeBlock;
      normalized.push(line);
      continue;
    }
    
    if (inCodeBlock) {
      normalized.push(line);
      continue;
    }

    // Display-math fence ($$) tracking — an odd count of $$ on a line flips
    // in/out of a multi-line $$ … $$ block. Mirrors inCodeBlock so paragraph
    // breaks are never injected inside display math.
    const mathFences = (line.match(/\$\$/g) || []).length;
    if (mathFences % 2 === 1) {
      inMath = !inMath;
    }

    // Detect lists
    const isListLine = trimmed.match(/^([-*+]\s|\d+\.\s)/);
    if (isListLine) {
      inList = true;
    } else if (trimmed === '' || !trimmed.match(/^([-*+]\s|\d+\.\s)/)) {
      // Not a list line and not empty - we're out of list context
      if (i > 0 && lines[i - 1]?.trim() && !lines[i - 1]?.trim().match(/^([-*+]\s|\d+\.\s)/)) {
        inList = false;
      }
    }
    
    // Detect tables
    if (trimmed.includes('|') && trimmed.match(/^[\|\s:-]+$/) === null) {
      inTable = true;
    } else if (trimmed === '' || !trimmed.includes('|')) {
      inTable = false;
    }
    
    // Add current line
    normalized.push(line);
    
    // DETERMINISTIC RULES: Convert single newline to double for paragraph breaks
    if (nextLine !== undefined && trimmed && nextTrimmed) {
      // Rule 1: Blank line = already a paragraph break, skip
      if (trimmed === '') {
        continue;
      }
      
      // Rule 2: Inside list/table/code/math = preserve single newline
      if (inList || inTable || inCodeBlock || inMath) {
        continue;
      }
      
      // Rule 3: Single newline after punctuation = paragraph break (configurable)
      let endsWithPunctuation = false;
      if (normalizationConfig.punctuationBreaks.enabled) {
        const punctuationPattern = normalizationConfig.punctuationBreaks.punctuation
          .map(p => p.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))  // Escape regex special chars
          .join('|');
        endsWithPunctuation = trimmed.match(new RegExp(`[${punctuationPattern}]$`)) !== null;
        if (endsWithPunctuation) {
          normalized.push('');  // Add paragraph break
          continue;
        }
      }
      
      // Rule 4: Single newline before markdown syntax = paragraph break
      const nextIsMarkdownSyntax = nextTrimmed.match(/^(#{1,6}\s|[-*+]\s|\d+\.\s|```|[\|\s:-]+$)/);
      if (nextIsMarkdownSyntax) {
        normalized.push('');  // Add paragraph break
        continue;
      }
      
      // Rule 5: Single newline between regular text lines = paragraph break (configurable)
      // CRITICAL FIX: Be more aggressive - break on ANY line with content, not just lowercase letters
      if (normalizationConfig.sentenceBoundary.enabled && !endsWithPunctuation && !nextIsMarkdownSyntax) {
        // Check if current line has actual content (not just whitespace)
        const hasContent = trimmed.length > 0;
        // Check if next line starts with capital (sentence boundary indicator)
        const nextStartsWithCapital = nextTrimmed.match(/^[A-Z]/);
        
        // With requireCapitalization=false (blocky style), break on any content
        // With requireCapitalization=true (balanced style), require capital letter start
        const shouldBreak = normalizationConfig.sentenceBoundary.requireCapitalization
          ? (hasContent && nextStartsWithCapital)
          : hasContent;  // More aggressive: break on ANY line with content
        
        if (shouldBreak) {
          normalized.push('');  // Add paragraph break
        }
      }
    }
  }
  
  return normalized.join('\n');
}

/**
 * Helper function: Parse markdown tables and convert to HTML
 * (Extracted from MarkdownRenderer for reuse)
 */
function parseMarkdownTables(content: string): string {
  if (!content || typeof content !== 'string') {
    return '';
  }

  const lines = content.split('\n');
  const result: string[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i].trim();
    
    // Check if this line starts a table (contains pipes)
    if (line.includes('|') && i + 1 < lines.length) {
      const nextLine = lines[i + 1].trim();
      
      // Check if next line is a separator (contains dashes and pipes)
      if (nextLine.match(/^[\|\s:-]+$/)) {
        // This is a table!
        const tableLines: string[] = [line];
        let j = i + 1;
        
        // Collect all table lines
        while (j < lines.length && lines[j].trim().includes('|')) {
          tableLines.push(lines[j].trim());
          j++;
        }
        
        // Convert to HTML table
        const htmlTable = convertTableToHTML(tableLines);
        result.push(htmlTable);
        
        i = j;
        continue;
      }
    }
    
    result.push(lines[i]);
    i++;
  }
  
  return result.join('\n');
}

/**
 * Helper function: Convert markdown table lines to HTML
 */
function convertTableToHTML(lines: string[]): string {
  if (lines.length < 3) return lines.join('\n'); // Not a valid table
  
  const parseRow = (line: string): string[] => {
    const cells = line.split('|')
      .map(cell => cell.trim())
      .filter((cell, idx, arr) => {
        if (idx === 0 && cell === '') return false;
        if (idx === arr.length - 1 && cell === '') return false;
        return true;
      });
    
    // Fix code blocks inside cells: convert ```code``` to `code`
    return cells.map(cell => {
      return cell.replace(/```([^`\n]+)```/g, '`$1`')
                 .replace(/```/g, '`');
    });
  };
  
  const headerCells = parseRow(lines[0]);
  const bodyRows = lines.slice(2).map(parseRow); // Skip header and separator
  
  let html = '<table class="md-table">\n';

  // Header
  html += '  <thead>\n    <tr>\n';
  headerCells.forEach(cell => {
    html += `      <th>${renderCellMarkdown(cell)}</th>\n`;
  });
  html += '    </tr>\n  </thead>\n';

  // Body
  html += '  <tbody>\n';
  bodyRows.forEach(row => {
    html += '    <tr>\n';
    row.forEach(cell => {
      html += `      <td>${renderCellMarkdown(cell)}</td>\n`;
    });
    html += '    </tr>\n';
  });
  html += '  </tbody>\n';
  html += '</table>\n';

  return html;
}

/**
 * Helper function: Escape HTML special characters
 */
function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')  // Must escape & first
    .replace(/</g, '&lt;')    // Escape < to prevent breaking table HTML
    .replace(/>/g, '&gt;');    // Escape > to prevent breaking table HTML
}

/**
 * Render markdown table cell content as HTML.
 *
 * Why this exists: this file pre-converts pipe-tables to raw HTML because
 * remarkGfm has a latent inTable-state-undefined crash with inline code
 * (`MarkdownRenderer.tsx:550-554`). The cost of skipping remarkGfm is that
 * the rest of the markdown pipeline never sees the cell content, so
 * `**bold**`, `*italic*`, `` `code` ``, and `[link](url)` survived into the
 * DOM as literals. This helper reproduces just the inline subset needed
 * inside table cells.
 *
 * Order matters: HTML-escape first (so authored `<` / `>` / `&` in cells
 * can't fabricate elements), THEN match markdown patterns and re-emit
 * narrow tag set. The escape sequences `&amp;` / `&lt;` / `&gt;` don't
 * contain any markdown delimiter characters, so they survive the pattern
 * passes intact.
 *
 * Allowed inline tags here must also be in rehype-sanitize's allowlist
 * downstream (`MarkdownRenderer.tsx:556-571`). `strong`, `em`, `code`, `a`
 * are all permitted; `a[href]` is explicitly granted.
 */
function renderCellMarkdown(rawCell: string): string {
  let s = escapeHtml(rawCell);
  // Inline code first — its contents must be left untouched (no further
  // markdown inside backticks).
  s = s.replace(/`([^`]+)`/g, (_m, inner) => `<code>${inner}</code>`);
  // Bold before italic so `**x**` doesn't match as two `*x*`.
  s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/__([^_]+)__/g, '<strong>$1</strong>');
  s = s.replace(/\*([^*]+)\*/g, '<em>$1</em>');
  s = s.replace(/_([^_]+)_/g, '<em>$1</em>');
  // Links — href value is plain text (already escaped); rehype-sanitize
  // strips dangerous protocols downstream, so no extra guard needed here.
  s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2">$1</a>');
  return s;
}

/**
 * Helper function: Isolate code blocks (prevent remark-gfm inTable errors)
 */
function isolateCodeBlocks(content: string): string {
  const codeBlockLines = content.split('\n');
  const finalLines: string[] = [];
  let inCodeBlockFinal = false;
  
  for (let i = 0; i < codeBlockLines.length; i++) {
    const line = codeBlockLines[i];
    const trimmed = line.trim();
    
    if (trimmed.startsWith('```')) {
      if (!inCodeBlockFinal) {
        // Starting code block - add spacing before if needed
        if (i > 0 && finalLines.length > 0 && finalLines[finalLines.length - 1].trim() !== '') {
          finalLines.push('');
        }
        inCodeBlockFinal = true;
      } else {
        // Ending code block - add spacing after if needed
        inCodeBlockFinal = false;
        finalLines.push(line);
        if (i + 1 < codeBlockLines.length) {
          const nextLine = codeBlockLines[i + 1]?.trim() || '';
          if (nextLine && !nextLine.match(/^[\|\s:-]+$/)) {
            finalLines.push('');
          }
        }
        continue;
      }
    }
    
    finalLines.push(line);
  }
  
  return finalLines.join('\n');
}

/**
 * Run `transform` over `content` with fenced + inline code stashed out, so math
 * / currency rewriting never touches `$`, `[math]`, or backslashes that live
 * inside code.
 */
function withCodeProtected(content: string, transform: (s: string) => string): string {
  const stash: string[] = [];
  const stashToken = (m: string): string => {
    stash.push(m);
    return ` LFCODE${stash.length - 1} `;
  };
  let s = content.replace(/```[\s\S]*?```/g, stashToken); // fenced blocks
  s = s.replace(/`[^`\n]+`/g, stashToken); // inline code spans
  s = transform(s);
  return s.replace(/ LFCODE(\d+) /g, (_m, i) => stash[Number(i)]);
}

/**
 * Wrap bare `\begin{env} … \end{env}` LaTeX environments (aligned equations,
 * matrices, cases, …) that LLMs sometimes emit WITHOUT a $$ wrapper. Existing
 * $$…$$ / $…$ regions are protected first so an environment already inside math
 * is never double-wrapped.
 */
function wrapBareLatexEnvironments(input: string): string {
  if (!input.includes('\\begin{')) return input;
  let s = input;
  const stash: string[] = [];
  const protectRegion = (re: RegExp): void => {
    s = s.replace(re, (m) => {
      stash.push(m);
      return ` MATHRGN${stash.length - 1} `;
    });
  };
  protectRegion(/\$\$[\s\S]*?\$\$/g); // display math already present
  protectRegion(/\$[^$\n]+?\$/g); // inline math already present
  s = s.replace(
    /\\begin\{([a-zA-Z]+\*?)\}[\s\S]*?\\end\{\1\}/g,
    (m) => `\n$$\n${m}\n$$\n`
  );
  return s.replace(/ MATHRGN(\d+) /g, (_m, i) => stash[Number(i)]);
}

/**
 * Normalize the math LaTeX our content + agents emit into the `$` / `$$`
 * delimiters remark-math understands, and guard currency. Gated on
 * MATH_RENDERING_ENABLED — when off this is a no-op so `[math]` and `$5` render
 * as their literal selves (the pre-math behaviour).
 *
 * Forms handled (all normalized to $ / $$):
 *   - [math] … [/math]  — the format existing content uses (Hipster Energy
 *     "Vibron" article): block (own lines) → $$, inline (same line) → $.
 *   - \[ … \] → $$, \( … \) → $  — bracket delimiters LLMs emit.
 *   - math / latex / katex fenced code blocks → $$.
 *   - bare \begin{env} … \end{env} (align/matrix/cases/…) → $$.
 *   - $$…$$ / $…$ pass through (remark-math native).
 *
 * Currency guard: a `$` immediately followed by a digit ("$5") is escaped to
 * `\$` so prices never parse as math. Runs BEFORE the conversions so it only
 * touches author `$`, not the `$` the conversions introduce.
 */
function normalizeMathDelimiters(content: string): string {
  if (
    !MATH_RENDERING_ENABLED ||
    (!content.includes('$') &&
      !content.includes('[math]') &&
      !content.includes('\\[') &&
      !content.includes('\\(') &&
      !content.includes('\\begin{') &&
      !/```(?:math|latex|katex)/i.test(content))
  ) {
    return content;
  }
  // Math code-fences first — BEFORE generic code protection stashes them.
  const pre = content.replace(
    /```(?:math|latex|katex)[ \t]*\n([\s\S]*?)```/gi,
    (_m, inner) => `\n$$\n${String(inner).replace(/\n+$/, '')}\n$$\n`
  );
  return withCodeProtected(pre, (s) => {
    let out = s;
    // Currency guard first (before conversions add clean `$`).
    out = out.replace(/(?<!\$)\$(?=\d)/g, '\\$');
    // [math] … [/math] block (delimiters on their own lines) → display.
    out = out.replace(
      /\[math\][ \t]*\n([\s\S]*?)\n[ \t]*\[\/math\]/g,
      (_m, inner) => `\n$$\n${inner}\n$$\n`
    );
    // [math] … [/math] inline (same line) → inline.
    out = out.replace(/\[math\]([^\n]*?)\[\/math\]/g, (_m, inner) => `$${inner}$`);
    // \[ … \] → $$ … $$ (display)
    out = out.replace(/\\\[([\s\S]*?)\\\]/g, (_m, inner) => `$$${inner}$$`);
    // \( … \) → $ … $ (inline)
    out = out.replace(/\\\(([\s\S]*?)\\\)/g, (_m, inner) => `$${inner}$`);
    // bare \begin{env} … \end{env} → wrap in $$ (existing math protected).
    out = wrapBareLatexEnvironments(out);
    // Multi-line display math: put the $$ delimiters on their own lines so
    // remark-math parses it as a block. It does NOT reliably parse a multi-line
    // $$…$$ whose content sits on the delimiter lines (e.g. an agent-emitted
    // $$\begin{align} … \end{align}$$). Single-line $$…$$ is left as-is.
    out = out.replace(/\$\$([\s\S]*?)\$\$/g, (m, inner) => {
      const text = String(inner);
      if (!text.includes('\n')) return m;
      return `\n$$\n${text.replace(/^\n+/, '').replace(/\n+$/, '')}\n$$\n`;
    });
    return out;
  });
}

/**
 * Built-in processors
 */

// 1. Line ending normalization (priority 0 - runs first)
registry.register({
  name: 'line-ending-normalizer',
  priority: 0,
  process: (content: string) => {
    return content.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  }
});

// 1.5 LaTeX delimiter normalizer (priority 5 - after line endings, before the
// paragraph normalizer so the $$ blocks it produces are protected downstream).
registry.register({
  name: 'latex-normalizer',
  priority: 5,
  process: (content: string) => normalizeMathDelimiters(content)
});

// 1.7 Header depth clamp (priority 8): CommonMark caps ATX headings at 6 `#`.
// Some content goes deeper — the Hipster Energy "Vibron" article uses 7 (`#######`)
// — which would otherwise render as a literal "####### …" line. Clamp 7+ to 6 so
// it renders as a heading. Code is protected so a 7-hash line inside a fenced
// block (e.g. a shell comment) is left untouched.
registry.register({
  name: 'header-depth-clamp',
  priority: 8,
  process: (content: string) =>
    withCodeProtected(content, (s) => s.replace(/^(#{7,})([ \t])/gm, '######$2'))
});

// 2. Malformed markdown fixer (priority 10)
registry.register({
  name: 'malformed-markdown-fixer',
  priority: 10,
  process: (content: string) => {
    // Fix text running into markdown syntax (from streaming edge cases)
    let fixed = content;
    fixed = fixed.replace(/([a-zA-Z0-9.!?:,])(#{1,6}\s)/g, '$1\n\n$2');
    fixed = fixed.replace(/([a-zA-Z0-9.!?:,])(\|[^\n]*\|)/g, '$1\n\n$2');
    fixed = fixed.replace(/([a-zA-Z0-9.!?:,])(```)/g, '$1\n\n$2');
    return fixed;
  }
});

// 3. Paragraph boundary normalizer (priority 20)
registry.register({
  name: 'paragraph-boundary-normalizer',
  priority: 20,
  process: (content: string, context?: ProcessingContext) => {
    // Use the deterministic rules with config from context
    const config = context?.normalizationConfig;
    return normalizeParagraphBoundaries(content, config);
  }
});

// 4. Table converter (priority 30 - before code block isolation)
registry.register({
  name: 'table-converter',
  priority: 30,
  process: (content: string) => {
    // Convert markdown tables to HTML (prevents remark-gfm inTable errors)
    return parseMarkdownTables(content);
  }
});

// 5. Code block isolator (priority 40)
registry.register({
  name: 'code-block-isolator',
  priority: 40,
  process: (content: string) => {
    // Ensure code blocks have spacing around them
    return isolateCodeBlocks(content);
  }
});

// 6. Scratchpad content handler (priority 50)
registry.register({
  name: 'scratchpad-handler',
  priority: 50,
  process: (content: string, context?: ProcessingContext) => {
    // Detect scratchpad markers (if agent uses structured output)
    if (content.includes('```json') || content.includes('```yaml')) {
      // Ensure JSON/YAML blocks are properly formatted
      // This will be handled by code block isolator, but we can add special handling here
      // For now, pass through (code block isolator handles it)
    }
    
    // Detect tool output that might be structured
    if (context?.source === 'tool' && content.trim().startsWith('{')) {
      // Tool returned JSON - format it nicely
      try {
        const parsed = JSON.parse(content);
        return '```json\n' + JSON.stringify(parsed, null, 2) + '\n```';
      } catch {
        // Not valid JSON, pass through
      }
    }
    
    return content;
  }
});

/**
 * Public API
 */
export function processContent(
  content: string,
  context: Partial<ProcessingContext> = {}
): string {
  if (!content || typeof content !== 'string') {
    return '';
  }
  
  const fullContext: ProcessingContext = {
    contentType: context.contentType || 'markdown',
    hasCodeBlocks: context.hasCodeBlocks ?? content.includes('```'),
    hasTables: context.hasTables ?? content.includes('|'),
    hasLists: context.hasLists ?? /^[-*+]\s|\d+\.\s/.test(content),
    source: context.source || 'llm',
    normalizationConfig: context.normalizationConfig
  };
  
  return registry.process(content, fullContext);
}

/**
 * Register custom processor (for future extensibility)
 */
export function registerProcessor(processor: ContentPostProcessor): void {
  registry.register(processor);
}

