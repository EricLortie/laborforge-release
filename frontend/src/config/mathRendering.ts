/**
 * Master switch for chat math / LaTeX rendering (KaTeX).
 *
 * Gates BOTH the delimiter pre-processor (the `latex-normalizer` in
 * `ContentPostProcessor.ts`) and the `remark-math` / `rehype-katex` plugins in
 * `MarkdownRenderer.tsx`. Flip to `false` to disable math instantly — no code
 * revert — if a dependency-skew crash or a delimiter regression shows up.
 *
 * See docs/architecture/CHAT_MATH_RENDERING.md.
 */
export const MATH_RENDERING_ENABLED = true
