import React, { useEffect, useState } from 'react'
import CheckIcon from '@mui/icons-material/Check'
import CloseIcon from '@mui/icons-material/Close'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import ZoomInIcon from '@mui/icons-material/ZoomIn'
import {
  Backdrop,
  Box,
  IconButton,
  Link,
  Modal,
  Tooltip,
  Typography,
  useTheme
} from '@mui/material'
import ReactMarkdown from 'react-markdown'
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter'
import { gameSyntaxTheme } from '../game/GameSyntaxTheme'
import rehypeKatex from 'rehype-katex'
import rehypeRaw from 'rehype-raw'
import rehypeSanitize from 'rehype-sanitize'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import 'katex/dist/katex.min.css'
import type { PluggableList } from 'unified'
import { getMarkdownNormalizationConfig, type MarkdownNormalizationConfig } from '../../config/markdownNormalization'
import { MATH_RENDERING_ENABLED } from '../../config/mathRendering'
import { ResponsiveImage } from '../common/ResponsiveImage'
import { processContent } from './ContentPostProcessor'
import { hasShortcodes, parse as parseShortcodes } from '../../lib/markdown/shortcodes'
import { renderShortcodeTree } from '../../lib/markdown/renderShortcodes'
// REMOVED remarkBreaks - it converts \n to <br> but we need \n\n for <p> tags
// import remarkBreaks from 'remark-breaks';

/**
 * Fenced code block with an always-visible copy-to-clipboard button (top-right),
 * matching the affordance in ChatGPT / Claude / LibreChat. Kept always-visible
 * (not hover-only) so it's reachable on touch devices.
 */
const CodeBlock: React.FC<{ language: string; value: string }> = ({ language, value }) => {
  const [copied, setCopied] = useState(false)
  const handleCopy = () => {
    if (!navigator.clipboard) return
    navigator.clipboard
      .writeText(value)
      .then(() => {
        setCopied(true)
        window.setTimeout(() => setCopied(false), 1500)
      })
      .catch(() => {
        /* clipboard unavailable — no-op */
      })
  }
  return (
    <Box sx={{ my: 0.375, position: 'relative' }}>
      <Tooltip title={copied ? 'Copied!' : 'Copy code'} placement="left">
        <IconButton
          size="small"
          onClick={handleCopy}
          aria-label="Copy code"
          sx={{
            position: 'absolute',
            top: 6,
            right: 6,
            zIndex: 1,
            color: copied ? 'var(--game-success, #00c853)' : 'var(--game-text-muted)',
            background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.7))',
            '&:hover': {
              color: 'var(--game-primary)',
              background: 'var(--game-surface-medium, rgba(10, 25, 41, 0.95))',
            },
          }}
        >
          {copied ? (
            <CheckIcon sx={{ fontSize: '0.95rem' }} />
          ) : (
            <ContentCopyIcon sx={{ fontSize: '0.95rem' }} />
          )}
        </IconButton>
      </Tooltip>
      <SyntaxHighlighter
        style={gameSyntaxTheme}
        language={language || 'text'}
        PreTag="div"
        customStyle={{
          margin: 0,
          borderRadius: 'var(--game-radius-md)',
          fontSize: '0.875rem',
          padding: '0.75em',
          backgroundColor: 'var(--game-surface-dark)',
        }}
      >
        {value}
      </SyntaxHighlighter>
    </Box>
  )
}


/**
 * Clickable image component with modal preview.
 * Shows images at a reasonable preview size in chat, 
 * click to view full size in modal.
 */
interface ClickableImageProps {
  src?: string;
  alt?: string;
  title?: string;
}

const ClickableImage: React.FC<ClickableImageProps> = ({ src, alt, title }) => {
  const [modalOpen, setModalOpen] = useState(false);
  const theme = useTheme();

  if (!src) return null;

  return (
    <>
      {/* Preview image - clickable */}
      <Box
        onClick={() => setModalOpen(true)}
        sx={{
          display: 'inline-block',
          position: 'relative',
          cursor: 'pointer',
          maxWidth: '400px',  // Reasonable preview size
          marginTop: '0.5em',
          marginBottom: '0.5em',
          borderRadius: theme.shape.borderRadius,
          overflow: 'hidden',
          border: `1px solid ${theme.palette.divider}`,
          transition: 'transform 0.2s, box-shadow 0.2s',
          '&:hover': {
            transform: 'scale(1.02)',
            boxShadow: theme.shadows[4],
            '& .zoom-indicator': {
              opacity: 1,
            }
          }
        }}
      >
        <ResponsiveImage
          src={src}
          alt={alt || 'Generated image'}
          defaultSize="medium"
          srcSetSizes={['small', 'medium', 'large', 'xl']}
          sizes="400px"
          boxProps={{
            title: title || 'Click to view full size',
            sx: {
              display: 'block',
              width: '100%',
              height: 'auto',
            },
          }}
          onError={(e: any) => {
            e.currentTarget.style.display = 'none'
          }}
        />
        {/* Zoom indicator overlay */}
        <Box
          className="zoom-indicator"
          sx={{
            position: 'absolute',
            bottom: 8,
            right: 8,
            bgcolor: 'rgba(0, 0, 0, 0.6)',
            color: 'white',
            borderRadius: 1,
            px: 1,
            py: 0.5,
            display: 'flex',
            alignItems: 'center',
            gap: 0.5,
            fontSize: '0.75rem',
            opacity: 0,
            transition: 'opacity 0.2s',
          }}
        >
          <ZoomInIcon sx={{ fontSize: 16 }} />
          Click to expand
        </Box>
      </Box>

      {/* Full-size modal */}
      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        closeAfterTransition
        slots={{ backdrop: Backdrop }}
        slotProps={{
          backdrop: {
            sx: { backgroundColor: 'rgba(0, 0, 0, 0.9)' }
          }
        }}
      >
        <Box
          sx={{
            position: 'absolute',
            top: '50%',
            left: '50%',
            transform: 'translate(-50%, -50%)',
            maxWidth: '95vw',
            maxHeight: '95vh',
            outline: 'none',
          }}
        >
          {/* Close button */}
          <IconButton
            onClick={() => setModalOpen(false)}
            sx={{
              position: 'absolute',
              top: -48,
              right: 0,
              color: 'white',
              bgcolor: 'rgba(255, 255, 255, 0.1)',
              '&:hover': {
                bgcolor: 'rgba(255, 255, 255, 0.2)',
              }
            }}
          >
            <CloseIcon />
          </IconButton>
          
          {/* Full-size image */}
          <ResponsiveImage
            src={src}
            alt={alt || 'Generated image'}
            defaultSize="full"
            srcSetSizes={['medium', 'large', 'xl']}
            sizes="95vw"
            boxProps={{
              onClick: () => setModalOpen(false),
              sx: {
                maxWidth: '95vw',
                maxHeight: '90vh',
                objectFit: 'contain',
                borderRadius: 1,
                cursor: 'pointer',
              },
            }}
            onError={(e: any) => {
              e.currentTarget.style.display = 'none'
            }}
          />
          
          {/* Alt text caption */}
          {alt && (
            <Typography
              variant="caption"
              sx={{
                display: 'block',
                textAlign: 'center',
                color: 'rgba(255, 255, 255, 0.7)',
                mt: 1,
                maxWidth: '80vw',
                mx: 'auto',
              }}
            >
              {alt}
            </Typography>
          )}
        </Box>
      </Modal>
    </>
  );
};

interface MarkdownRendererProps {
  content: string;
  source?: 'llm' | 'tool' | 'user';  // Optional: for context-aware processing
  normalizationConfig?: MarkdownNormalizationConfig;  // Optional: for paragraph normalization
}

// Error boundary component for ReactMarkdown
interface MarkdownErrorBoundaryProps {
  children: React.ReactNode;
  fallback: React.ReactNode;
  content?: string;
}

class MarkdownErrorBoundary extends React.Component<
  MarkdownErrorBoundaryProps,
  { hasError: boolean }
> {
  constructor(props: MarkdownErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    console.error('❌ Markdown rendering error:', error);
    console.error('❌ Error name:', error.name);
    console.error('❌ Error message:', error.message);
    console.error('❌ Error stack:', error.stack);
    console.error('❌ Error info:', errorInfo);
    // Log a snippet of the content that caused the error for debugging
    if (this.props.content) {
      console.error('❌ Content length:', this.props.content.length);
      console.error('❌ Content snippet (first 1000 chars):', this.props.content.substring(0, 1000));
      console.error('❌ Content snippet (last 500 chars):', this.props.content.substring(Math.max(0, this.props.content.length - 500)));
    }
  }

  render() {
    if (this.state.hasError) {
      return this.props.fallback;
    }
    return this.props.children;
  }
}

/**
 * NOTE: All preprocessing functions have been migrated to ContentPostProcessor.ts
 * 
 * The following functions are now handled by the unified content post-processing pipeline:
 * - Line ending normalization → ContentPostProcessor (line-ending-normalizer)
 * - Malformed markdown fixing → ContentPostProcessor (malformed-markdown-fixer)
 * - Paragraph boundary normalization → ContentPostProcessor (paragraph-boundary-normalizer)
 * - Table conversion → ContentPostProcessor (table-converter)
 * - Code block isolation → ContentPostProcessor (code-block-isolator)
 * - Scratchpad handling → ContentPostProcessor (scratchpad-handler)
 * 
 * See: frontend/src/components/chat/ContentPostProcessor.ts
 */

/**
 * Markdown renderer with proper styling for LLM-generated content.
 */
const MarkdownRenderer: React.FC<MarkdownRendererProps> = ({ 
  content, 
  source = 'llm',
  normalizationConfig 
}) => {
  const theme = useTheme();

  if (!content || typeof content !== 'string') {
    return null;
  }

  // Unified content post-processing pipeline
  // This replaces the old preprocessMarkdown + parseMarkdownTables approach
  const processedContent = processContent(content, {
    contentType: 'markdown',
    source: source,
    normalizationConfig: normalizationConfig
  });
  
  // Debug transformation log was removed — it fires once per rendered message
  // (so 11+ times per transcript) and dominated the dev console.

  return (
    <Box 
      sx={{ 
        // Global text styling - improved font rendering
        fontFamily: theme.typography.body1.fontFamily,
        fontSize: theme.typography.body1.fontSize,
        lineHeight: 1.5,
        color: 'inherit',
        // Better font rendering in dark mode
        WebkitFontSmoothing: 'antialiased',
        MozOsxFontSmoothing: 'grayscale',
        
        // Reset browser defaults for specific elements - more aggressive
        '& *': {
          boxSizing: 'border-box'
        },
        '& p, & ul, & ol, & li, & h1, & h2, & h3, & h4, & h5, & h6, & blockquote, & pre, & table, & thead, & tbody, & tr, & th, & td, & hr': { 
          margin: 0,
          marginBlock: 0,
          marginBlockStart: 0,
          marginBlockEnd: 0,
          marginInline: 0,
          padding: 0,
          paddingBlock: 0,
          paddingInline: 0
        },
        
        // Paragraphs - tighter spacing to avoid double-spacing appearance
        '& p': { 
          marginBottom: '0.5em',  // Reduced from 0.875em
          lineHeight: 1.5,        // Slightly tighter line height
          '&:last-child': { marginBottom: 0 },
          '&:first-of-type': { marginTop: 0 }
        },
        
        // Lists - tighter spacing
        '& ul, & ol': { 
          paddingLeft: '1.25em',
          marginTop: '0.5em',     // Reduced from 0.75em
          marginBottom: '0.5em',  // Reduced from 1em
          '& li': {
            lineHeight: 1.5,      // Reduced from 1.6
            marginBottom: '0.15em',  // Reduced from 0.2em
            '&:last-child': { marginBottom: 0 },
            '& p': {
              marginBottom: '0.2em',
              '&:last-child': { marginBottom: 0 }
            }
          }
        },
        
        // Nested lists - minimal spacing
        '& li > ul, & li > ol': {
          marginTop: '0.2em',
          marginBottom: '0.2em',
          paddingLeft: '1em'
        },
        
        // Headings - comfortable spacing
        '& h1, & h2, & h3, & h4, & h5, & h6': {
          fontWeight: 600,
          lineHeight: 1.3,
          marginTop: '1em',
          marginBottom: '0.625em',  // More space after headings
          color: 'inherit',
          '&:first-of-type': { marginTop: 0 }
        },
        '& h1': { fontSize: '1.5em', marginTop: '0.5em' },
        '& h2': { fontSize: '1.35em', marginTop: '0.5em' },
        '& h3': { fontSize: '1.2em' },
        '& h4': { fontSize: '1.1em' },
        '& h5': { fontSize: '1em' },
        '& h6': { fontSize: '0.95em' },
        
        // Inline elements
        '& strong': { 
          fontWeight: 600,
          color: 'inherit'
        },
        '& em': { 
          fontStyle: 'italic',
          color: 'inherit'
        },
        
        // Inline code — game theme tokens.
        '& code': {
          fontFamily: 'var(--game-font-body), monospace',
          fontSize: '0.875em',
          padding: '0.15em 0.3em',
          borderRadius: 'var(--game-radius-sm)',
          backgroundColor: 'var(--game-surface-medium)',
          color: 'var(--game-primary)',
          border: '1px solid var(--game-border-subtle)',
        },

        // Code blocks — game theme tokens.
        '& pre': {
          marginTop: '0.875em',
          marginBottom: '1em',
          overflow: 'auto',
          borderRadius: 'var(--game-radius-md)',
          backgroundColor: 'var(--game-surface-dark)',
          border: '1px solid var(--game-border-subtle)',
          padding: theme.spacing(1.5),
          fontFamily: 'var(--game-font-body), monospace',
          whiteSpace: 'pre-wrap',
          color: 'var(--game-text-primary)',
          '& code': {
            padding: 0,
            backgroundColor: 'transparent',
            color: 'inherit',
            border: 'none',
            fontSize: '0.875em',
          },
        },

        // Blockquotes — accent border uses game primary.
        '& blockquote': {
          paddingLeft: theme.spacing(2),
          paddingTop: theme.spacing(1),
          paddingBottom: theme.spacing(1),
          paddingRight: 0,
          marginTop: theme.spacing(1.5),
          marginBottom: theme.spacing(1.5),
          borderLeft: '4px solid var(--game-primary)',
          backgroundColor: 'var(--game-surface-medium)',
          fontStyle: 'italic',
          color: 'var(--game-text-secondary)',
        },

        '& hr': {
          marginTop: '1.25em',
          marginBottom: '1.25em',
          border: 'none',
          borderTop: '1px solid var(--game-border-subtle)',
          height: 0,
        },

        // Links — game primary; <a> renderer below overrides.
        '& a': {
          color: 'var(--game-primary)',
          textDecoration: 'underline',
          fontWeight: 500,
          '&:hover': {
            color: 'var(--game-secondary)',
            textDecoration: 'underline',
          },
        },

        // Tables — game theme tokens. Covers both md-table class
        // (ContentPostProcessor output) and plain <table>.
        '& table.md-table, & table': {
          width: '100%',
          borderCollapse: 'collapse',
          fontSize: '0.9em',
          marginTop: '1em',
          marginBottom: '1.25em',
          border: '1px solid var(--game-border-medium)',
          backgroundColor: 'var(--game-surface-dark)',
          color: 'var(--game-text-primary)',
          '& thead': {
            backgroundColor: 'var(--game-primary-glow)',
          },
          '& th': {
            fontWeight: 600,
            padding: '0.5em 0.75em',
            textAlign: 'left',
            borderBottom: '1px solid var(--game-border-medium)',
            borderRight: '1px solid var(--game-border-subtle)',
            color: 'var(--game-primary)',
            letterSpacing: '0.04em',
            textTransform: 'uppercase',
            fontSize: '0.82em',
            backgroundColor: 'transparent',
            '&:last-child': { borderRight: 'none' },
          },
          '& td': {
            padding: '0.5em 0.75em',
            borderBottom: '1px solid var(--game-border-subtle)',
            borderRight: '1px solid var(--game-border-subtle)',
            color: 'var(--game-text-primary)',
            backgroundColor: 'transparent',
            '&:last-child': { borderRight: 'none' },
          },
          '& tbody tr:nth-of-type(even) td': {
            backgroundColor: 'var(--game-surface-transparent)',
          },
          '& tbody tr:last-child td': { borderBottom: 'none' },
          '& tbody tr:hover td': {
            backgroundColor: 'var(--game-primary-glow)',
          },
        },
        
        // Task lists (from remark-gfm)
        '& input[type="checkbox"]': {
          marginRight: '0.5em',
          cursor: 'pointer'
        },
        
        // Strikethrough (from remark-gfm)
        '& del': {
          textDecoration: 'line-through',
          opacity: 0.7
        }
      }}
    >
      {hasShortcodes(processedContent) ? (
        renderShortcodeTree(parseShortcodes(processedContent), {
          renderMarkdown: (text, key) => (
            <PureMarkdownContent key={key} content={text} themeFontSize={theme.typography.body1.fontSize} />
          ),
        })
      ) : (
        <PureMarkdownContent content={processedContent} themeFontSize={theme.typography.body1.fontSize} />
      )}
    </Box>
  );
};

// Inner block factored out so the shortcode renderer can reuse it for
// every plain-text segment between `[card]…[/card]` nodes.
interface PureMarkdownContentProps {
  content: string
  themeFontSize: string | number | undefined
}

const PureMarkdownContent: React.FC<PureMarkdownContentProps> = ({
  content,
  themeFontSize,
}) => (
  <MarkdownErrorBoundary
    content={content}
    fallback={
      <Box>
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-danger)',
            mb: 1,
            fontStyle: 'italic',
          }}
        >
          Markdown rendering encountered an error. Showing fallback:
        </Typography>
        <Box
          sx={{
            color: 'var(--game-text-primary)',
            whiteSpace: 'pre-wrap',
            wordBreak: 'break-word',
            fontFamily: 'var(--game-font-body)',
            fontSize: themeFontSize,
            lineHeight: 1.6,
            p: 1.5,
            bgcolor: 'var(--game-surface-medium)',
            borderRadius: 0,
            border: '1px solid',
            borderColor: 'var(--game-border-subtle)',
            margin: 0,
            overflowWrap: 'break-word',
          }}
        >
          {content}
        </Box>
      </Box>
    }
  >
    <ReactMarkdown
      remarkPlugins={
        // remarkGfm stays OFF — it crashes on inline code in tables ("inTable"
        // undefined); tables are pre-converted to HTML by ContentPostProcessor.
        // remarkMath parses $…$ / $$…$$ (delimiters already normalized to those
        // by the latex-normalizer; currency $ pre-escaped). Cast: remark-math's
        // Plugin signature vs unified's loose Pluggable is known typing friction.
        (MATH_RENDERING_ENABLED ? [remarkMath] : []) as PluggableList
      }
      rehypePlugins={[
        rehypeRaw,
        [
          rehypeSanitize,
          {
            attributes: {
              '*': ['className', 'style'],
              a: ['href', 'target', 'rel'],
              img: ['src', 'alt', 'title'],
              code: ['className'],
              pre: ['className'],
            },
            clobberPrefix: '',
            stripComments: true,
          },
        ],
        // rehype-katex runs AFTER sanitize: it expands the sanitize-preserved
        // `math`/`math-inline`/`math-display` spans from remark-math into KaTeX
        // markup. KaTeX output is generated by a trusted lib, so it doesn't need
        // re-sanitizing. throwOnError:false → incomplete LaTeX (mid-stream)
        // renders as source instead of throwing.
        ...(MATH_RENDERING_ENABLED
          ? [[rehypeKatex, { throwOnError: false, output: 'html' }]]
          : []),
      ] as PluggableList}
      skipHtml={false}
      components={{
        code: ({ node, inline, className, children, ...props }) => {
          const match = /language-(\w+)/.exec(className || '')
          const language = match ? match[1] : ''
          return !inline ? (
            <CodeBlock language={language} value={String(children).replace(/\n$/, '')} />
          ) : (
            <code {...props}>{children}</code>
          )
        },
        a: ({ href, children }) => (
          <Link
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            sx={{
              color: 'var(--game-primary)',
              fontWeight: 500,
              '&:hover': {
                color: 'var(--game-secondary)',
              },
            }}
          >
            {children}
          </Link>
        ),
        img: ({ src, alt, title }) => <ClickableImage src={src} alt={alt} title={title} />,
        // Wrap tables in a horizontal-scroll container so a table wider than
        // the column (common on mobile / narrow sidebars) scrolls instead of
        // overflowing the page or clipping. Tables that fit still wrap and
        // fill the width normally — the wrapper only scrolls when the table's
        // min-content exceeds the container.
        table: ({ node, children, ...props }) => (
          <Box
            className="md-table-scroll"
            sx={{ maxWidth: '100%', overflowX: 'auto', WebkitOverflowScrolling: 'touch' }}
          >
            <table {...props}>{children}</table>
          </Box>
        ),
      }}
    >
      {content}
    </ReactMarkdown>
  </MarkdownErrorBoundary>
)

export default MarkdownRenderer;

