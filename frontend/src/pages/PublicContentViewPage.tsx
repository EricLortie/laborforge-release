import React, { useEffect, useMemo, useState } from 'react'
import BackIcon from '@mui/icons-material/ArrowBack'
import ArticleIcon from '@mui/icons-material/Article'
import DateIcon from '@mui/icons-material/CalendarToday'
import CodeIcon from '@mui/icons-material/Code'
import DownloadIcon from '@mui/icons-material/Download'
import ImageIcon from '@mui/icons-material/Image'
import PdfIcon from '@mui/icons-material/PictureAsPdf'
import TextIcon from '@mui/icons-material/TextSnippet'
import {
  Box,
  Breadcrumbs,
  CircularProgress,
  Container,
  Divider,
  Link,
  Typography,
  alpha,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import ReactMarkdown from 'react-markdown'
import { Link as RouterLink, useNavigate, useParams } from 'react-router-dom'
import { useOptionalEcosystem } from '../components/EcosystemProvider'
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter'
import { oneDark } from 'react-syntax-highlighter/dist/esm/styles/prism'
import rehypeRaw from 'rehype-raw'
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize'
import remarkGfm from 'remark-gfm'
import { api } from '../api'
import { CardSkeleton, PublicErrorState, ResponsiveImage } from '../components/common'
import { ContentOutline, type OutlineHeading } from '../components/discovery/ContentOutline'
import { ContentSidebarWidgets } from '../components/discovery/ContentSidebarWidgets'
import { MobileContentTools } from '../components/discovery/MobileContentTools'
import { PublicContentChatSidebar } from '../components/discovery/PublicContentChatSidebar'
import { GameButton, GameCard, GameChip, motion } from '../components/game'
import { useContentAgents } from '../hooks/useContentAgents'
import { usePublicSidebarChat } from '../contexts/PublicSidebarChatContext'
import { GameErrorAlert } from '../components/game-chat/GameErrorAlert'
import MarkdownRenderer from '../components/chat/MarkdownRenderer'
import { formatDate } from '../utils/fileUtils'
import { resolveContentTitle } from '../utils/contentTitle'
import { navigateWithIntent } from '../utils/navigationLoading'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { buildPublicChatUrl } from '../utils/publicChatEntrypoints'
import {
    UNCATEGORIZED_DISCOVER_CONTENT,
    normalizeDiscoverContentCategorySegment,
} from '../utils/publicDiscoverLinks'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateContentMeta, generateDiscoverErrorMeta } from '../utils/seo'
import { useWebMCP } from '../webmcp'

interface ContentSummary {
    title: string;
    one_liner?: string | null;
    summary: string;
}

interface ContentDetails {
    id: number;
    filename: string;
    path: string;
    category: string;
    category_name: string;
    icon: string;
    uploaded_at: string;
    ecosystem_slug: string;
    ecosystem_name: string;
    file_type: string;
    mime_type: string;
    viewable: boolean;
    summary?: ContentSummary | null;
    hero_image_url?: string | null;
    author_agent?: {
        id: number
        slug: string
        name: string
        display_name?: string | null
        avatar_url?: string | null
        chat_policy?: string | null
        chat_enabled?: boolean
        can_chat?: boolean
    } | null
}

/** Slugify heading text into a stable anchor id. We assign the same id to
 *  the rendered heading elements, so the outline links always resolve. */
function slugifyHeading(s: string): string {
  return (
    s
      .toLowerCase()
      .trim()
      .replace(/[^\w\s-]/g, '')
      .replace(/\s+/g, '-')
      .replace(/-+/g, '-')
      .replace(/^-+|-+$/g, '') || 'section'
  )
}

export function PublicContentViewPage() {
    // Get slug from ecosystem context (subdomain routing) or URL params (path routing)
    const ecosystemContext = useOptionalEcosystem()
    const { slug: paramSlug, category, contentId, contentSlug } = useParams<{
        slug: string;
        category: string;
        contentId?: string;
        contentSlug?: string;
    }>();
    const slug = ecosystemContext?.slug ?? paramSlug;
    useWebMCP('content-detail', { ecosystemSlug: slug })
    const navigate = useNavigate();
    const theme = useTheme();
    const [rawContent, setRawContent] = useState<string | null>(null);
    const [contentLoading, setContentLoading] = useState(false);
    const [contentError, setContentError] = useState<string | null>(null);
    const [headings, setHeadings] = useState<OutlineHeading[]>([]);
    const contentRef = React.useRef<HTMLDivElement | null>(null);
    const isMobile = useMediaQuery(theme.breakpoints.down('md'));
    const identifier = contentId || contentSlug;
    const isNumericId = Boolean(identifier && /^\d+$/.test(identifier));

    // Fetch content metadata
    const { data: content, isLoading, error } = useQuery<ContentDetails>({
        queryKey: ['public-content-item', slug, identifier],
        queryFn: async () => {
            if (!identifier) throw new Error('Missing content identifier');
            if (isNumericId) {
                const response = await api.get(`/api/public/content/${identifier}`);
                return response.data;
            }
            // WordPress-like permalink: resolve by slug (ecosystem-scoped)
            const response = await api.get(`/api/public/ecosystems/${slug}/content/${identifier}`);
            return response.data;
        },
        enabled: !!identifier && !!slug
    });
    // Hold the navigation overlay until primary data is ready (routeLoadingStore).
    useMarkRouteReady(isLoading);

    // Chat availability drives sidebar ordering (chat leads the desktop rail
    // when it's available) and the mobile strip's quick-chat icon. Shares the
    // cached useContentAgents query with the chat sidebar.
    const { openChat } = usePublicSidebarChat();
    const { data: contentAgents } = useContentAgents(content?.id);
    const topChatAgent = contentAgents?.results?.find(
        (r) => r.agent.can_chat || r.agent.chat_enabled
    )?.agent;
    const chatEnabled = Boolean(topChatAgent);
    const openContentChat = () => {
        if (!topChatAgent) return;
        openChat({
            agentId: topChatAgent.id,
            agentName: topChatAgent.display_name || topChatAgent.name || 'Agent',
            agentSlug: topChatAgent.slug,
            agentAvatarUrl: topChatAgent.avatar_url ?? null,
            isPlatformAgent: topChatAgent.is_platform_agent,
            chatEcosystemId: topChatAgent.ecosystem?.id ?? null,
            chatEcosystemSlug: topChatAgent.ecosystem?.slug ?? null,
            chatEcosystemName: topChatAgent.ecosystem?.name ?? null,
        });
    };

    // Fetch raw content for text-based files
    useEffect(() => {
        if (content && content.viewable) {
            // Expanded list of text-based file types
            const textTypes = [
                'md', 'txt', 'html', 'htm', 'json', 'csv', 'xml',
                'yaml', 'yml', 'toml', 'ini', 'cfg', 'conf',
                'py', 'js', 'ts', 'jsx', 'tsx', 'css', 'scss', 'less',
                'java', 'c', 'cpp', 'h', 'hpp', 'cs', 'go', 'rs', 'rb',
                'php', 'swift', 'kt', 'scala', 'sh', 'bash', 'zsh',
                'sql', 'graphql', 'r', 'lua', 'perl', 'ps1',
                'dockerfile', 'makefile', 'cmake'
            ];
            // Also check for text-based MIME types
            const isTextMime = content.mime_type?.startsWith('text/') ||
                content.mime_type?.includes('json') ||
                content.mime_type?.includes('xml') ||
                content.mime_type?.includes('yaml');

            if (textTypes.includes(content.file_type.toLowerCase()) || isTextMime) {
                setContentLoading(true);
                setContentError(null);
                api.get(`/api/public/content/${content.id}/view`, { responseType: 'text' })
                    .then(response => {
                        setRawContent(response.data);
                    })
                    .catch(err => {
                        setContentError(err.message || 'Failed to load content');
                    })
                    .finally(() => {
                        setContentLoading(false);
                    });
            }
        }
    }, [content]);

    const pageMeta = useMemo(() => {
        if (content) {
            const displayTitle = resolveContentTitle(content.summary?.title, content.filename)
            return generateContentMeta({
                id: content.id,
                slug: contentSlug || undefined,
                filename: content.filename,
                title: displayTitle,
                summary: content.summary?.one_liner || content.summary?.summary,
                hero_image_url: content.hero_image_url,
                ecosystem_slug: content.ecosystem_slug || slug,
                category_slug: category,
            })
        }
        if (error) return generateDiscoverErrorMeta({ resourceLabel: 'content', error })
        return null
    }, [content, contentSlug, category, error, slug])
    usePublicPageSeo(pageMeta)

    // Build the table of contents from the rendered content. We assign ids to
    // the heading elements ourselves so the outline anchors always match
    // what's on the page (no slug-mismatch with a server scheme).
    useEffect(() => {
        const root = contentRef.current;
        if (!root) {
            setHeadings([]);
            return;
        }
        const raf = window.requestAnimationFrame(() => {
            const nodes = Array.from(root.querySelectorAll('h1, h2, h3, h4')) as HTMLElement[];
            const used = new Set<string>();
            const list: OutlineHeading[] = [];
            for (const el of nodes) {
                const text = (el.textContent || '').trim();
                if (!text) continue;
                const base = el.id || slugifyHeading(text);
                let unique = base;
                let n = 1;
                while (used.has(unique)) unique = `${base}-${n++}`;
                used.add(unique);
                if (el.id !== unique) el.id = unique;
                list.push({ id: unique, text, level: Number(el.tagName.slice(1)) || 1 });
            }
            setHeadings(list);
        });
        return () => window.cancelAnimationFrame(raf);
    }, [rawContent, content?.id]);

    const handleBack = () => {
        const seg = content
            ? normalizeDiscoverContentCategorySegment(content.category)
            : normalizeDiscoverContentCategorySegment(category)
        navigateWithIntent(navigate, `/discover/ecosystem/${slug}/content/${seg}`);
    };

    const handleDownload = () => {
        if (content) {
            window.open(`/api/public/content/${content.id}/download`, '_blank');
        }
    };

    const handleTalkToAuthor = () => {
        const author = content?.author_agent
        if (!author?.slug) return
        const title = content ? resolveContentTitle(content.summary?.title, content.filename) : 'content'
        navigateWithIntent(
            navigate,
            buildPublicChatUrl(author.slug, {
                source: 'public_content_talk_to_author',
                source_url: window.location.pathname,
                source_component: 'PublicContentViewPage',
                source_description: 'a talk-to-author action from a public content page',
                origin: 'user_initiated',
                extra: {
                    mode: 'talk_to_author',
                    content_id: content?.id,
                    content_title: title,
                    content_url_path: window.location.pathname,
                    ecosystem_slug: content?.ecosystem_slug,
                    ecosystem_name: content?.ecosystem_name,
                    author_agent_id: author.id,
                    author_agent_slug: author.slug,
                    // Include content summary for agent context
                    content_summary: content?.summary?.summary || null,
                    content_one_liner: content?.summary?.one_liner || null,
                },
            })
        )
    }

    const getFileIcon = () => {
        if (!content) return <ArticleIcon />;
        const type = content.file_type;
        if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(type)) return <ImageIcon color="primary" />;
        if (type === 'pdf') return <PdfIcon color="error" />;
        if (['md', 'txt', 'html', 'htm'].includes(type)) return <TextIcon color="primary" />;
        if (['json', 'csv'].includes(type)) return <CodeIcon color="primary" />;
        return <ArticleIcon color="primary" />;
    };

    const extractHtmlBody = (html: string) => {
        // For full HTML documents, render body only to avoid head styles/scripts.
        // Also keeps theme consistent (no iframe / no external CSS).
        if (typeof window === 'undefined') return html
        try {
            const doc = new window.DOMParser().parseFromString(html, 'text/html')
            return doc?.body?.innerHTML || html
        } catch {
            return html
        }
    }

    const htmlSanitizeSchema: any = React.useMemo(() => {
        // Allow a minimal, safe subset for inline HTML previews,
        // including images (common for exported docs/newsletters).
        const base: any = defaultSchema || {}
        const tagNames = Array.from(new Set([...(base.tagNames || []), 'img']))
        const attributes = {
            ...(base.attributes || {}),
            img: ['src', 'alt', 'title', 'width', 'height', 'loading'],
        }
        const protocols = {
            ...(base.protocols || {}),
            src: Array.from(new Set([...(base.protocols?.src || []), 'http', 'https'])),
        }
        return { ...base, tagNames, attributes, protocols }
    }, [])

    // Render content based on type
    const renderContent = () => {
        if (!content) return null;

        // PDF - embed
        if (content.file_type === 'pdf') {
            return (
                <Box sx={{ width: '100%', height: '80vh', minHeight: 600 }}>
                    <iframe
                        src={`/api/public/content/${content.id}/view`}
                        width="100%"
                        height="100%"
                        style={{ border: 'none', borderRadius: 8 }}
                        title={content.filename}
                    />
                </Box>
            );
        }

        // Images - display
        if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(content.file_type)) {
            return (
                <Box sx={{ textAlign: 'center' }}>
                    <ResponsiveImage
                        src={`/api/public/content/${content.id}/view`}
                        alt={content.filename}
                        defaultSize="full"
                        boxProps={{
                            sx: {
                                maxWidth: '100%',
                                maxHeight: '80vh',
                                borderRadius: 1,
                                boxShadow: '0 4px 20px rgba(0,0,0,0.3)',
                            },
                        }}
                    />
                </Box>
            );
        }

        // Text content loading state
        if (contentLoading) {
            return (
                <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
                    <CircularProgress sx={{ color: 'var(--game-primary)' }} />
                </Box>
            );
        }

        if (contentError) {
            return (
                <GameErrorAlert
                    error={contentError}
                    isAuthenticated={false}
                    variant="card"
                    dismissible={false}
                />
            );
        }

        // Markdown — delegate to the shared MarkdownRenderer so table/code/link
        // styling stays in one place (game theme vars + MUI fallback).
        if (content.file_type === 'md' && rawContent) {
            return (
                <GameCard variant="default" size="lg" sx={{ p: 3 }} data-agent-section="content-viewer">
                    <MarkdownRenderer content={rawContent} source="tool" />
                </GameCard>
            );
        }

        // HTML - render in sandbox
        if (['html', 'htm'].includes(content.file_type) && rawContent) {
            const htmlBody = extractHtmlBody(rawContent)
            return (
                <GameCard variant="default" size="lg" sx={{ p: 3 }} data-agent-section="content-viewer">
                    <Box
                        sx={{
                            color: `var(--game-text-primary, ${theme.palette.text.primary})`,
                            fontFamily: 'inherit',
                            '& a': {
                                color: `var(--game-primary, ${theme.palette.primary.main})`,
                                '&:hover': { color: `var(--game-secondary, ${theme.palette.primary.main})` },
                            },
                            '& img': { maxWidth: '100%', height: 'auto', borderRadius: 1 },
                            '& pre': {
                                borderRadius: 1,
                                overflow: 'auto',
                                bgcolor: `var(--game-surface-dark, #1e1e1e)`,
                                border: `1px solid var(--game-border-subtle, ${theme.palette.divider})`,
                                p: 1.5,
                            },
                            '& code': {
                                fontFamily: 'Fira Code, monospace',
                                fontSize: '0.9em',
                            },
                            '& blockquote': {
                                borderLeft: `4px solid var(--game-primary, ${theme.palette.primary.main})`,
                                pl: 2,
                                ml: 0,
                                color: `var(--game-text-secondary, ${theme.palette.text.secondary})`,
                                fontStyle: 'italic',
                                bgcolor: `var(--game-surface-medium, rgba(255, 255, 255, 0.05))`,
                            },
                            '& table': {
                                width: '100%',
                                borderCollapse: 'collapse',
                                backgroundColor: `var(--game-surface-dark, ${alpha(theme.palette.common.black, 0.2)})`,
                                border: `1px solid var(--game-border-medium, ${theme.palette.divider})`,
                                color: `var(--game-text-primary, ${theme.palette.text.primary})`,
                            },
                            '& thead': {
                                backgroundColor: `var(--game-primary-glow, ${alpha(theme.palette.primary.main, 0.18)})`,
                            },
                            '& th, & td': {
                                borderBottom: `1px solid var(--game-border-subtle, ${theme.palette.divider})`,
                                borderRight: `1px solid var(--game-border-subtle, ${alpha(theme.palette.divider, 0.5)})`,
                                padding: '0.5em 0.75em',
                                verticalAlign: 'top',
                                '&:last-child': { borderRight: 'none' },
                            },
                            '& th': {
                                fontWeight: 600,
                                color: `var(--game-primary, ${theme.palette.text.primary})`,
                                letterSpacing: '0.04em',
                                textTransform: 'uppercase',
                                fontSize: '0.82em',
                                textAlign: 'left',
                            },
                            '& tbody tr:nth-of-type(even) td': {
                                backgroundColor: `var(--game-surface-medium, ${alpha(theme.palette.common.white, 0.02)})`,
                            },
                            '& tbody tr:hover td': {
                                backgroundColor: `var(--game-primary-glow, ${alpha(theme.palette.primary.main, 0.08)})`,
                            },
                        }}
                    >
                        <ReactMarkdown
                            // Render raw HTML inline (no iframe) but sanitize it.
                            rehypePlugins={[[rehypeRaw], [rehypeSanitize, htmlSanitizeSchema]]}
                            components={{
                                // Wide tables scroll horizontally inside their own
                                // container rather than overflowing the page / clipping
                                // on mobile.
                                table: ({ node, children, ...props }) => (
                                    <Box sx={{ maxWidth: '100%', overflowX: 'auto', WebkitOverflowScrolling: 'touch' }}>
                                        <table {...props}>{children}</table>
                                    </Box>
                                ),
                            }}
                        >
                            {htmlBody}
                        </ReactMarkdown>
                    </Box>
                </GameCard>
            );
        }

        // JSON - syntax highlight
        if (content.file_type === 'json' && rawContent) {
            let formattedJson = rawContent;
            try {
                formattedJson = JSON.stringify(JSON.parse(rawContent), null, 2);
            } catch {
                // Keep original if not valid JSON
            }
            return (
                <GameCard variant="default" size="lg" sx={{ p: 0, overflow: 'auto' }} data-agent-section="content-viewer">
                    <SyntaxHighlighter
                        language="json"
                        style={oneDark as any}
                        customStyle={{ margin: 0, borderRadius: 8 }}
                    >
                        {formattedJson}
                    </SyntaxHighlighter>
                </GameCard>
            );
        }

        // Plain text - try to detect and render markdown or code
        if (['txt', 'csv'].includes(content.file_type) && rawContent) {
            // Detect if content looks like markdown
            const markdownPatterns = [
                /^#{1,6}\s+/m,           // Headers
                /^\*\*.*\*\*$/m,         // Bold
                /^\*.*\*$/m,             // Italic
                /^\[.*\]\(.*\)/m,        // Links
                /^[-*+]\s+/m,            // Unordered lists
                /^\d+\.\s+/m,            // Ordered lists
                /^```/m,                 // Code blocks
                /^>\s+/m,                // Blockquotes
                /^\|.*\|$/m,             // Tables
            ];

            const looksLikeMarkdown = markdownPatterns.some(pattern => pattern.test(rawContent));

            // For CSV, keep it as preformatted
            if (content.file_type === 'csv') {
                return (
                    <GameCard variant="default" size="lg" sx={{ p: 3, overflow: 'auto' }} data-agent-section="content-viewer">
                        <Typography
                            component="pre"
                            sx={{
                                fontFamily: 'Fira Code, monospace',
                                fontSize: '0.9rem',
                                whiteSpace: 'pre-wrap',
                                wordBreak: 'break-word',
                                m: 0
                            }}
                        >
                            {rawContent}
                        </Typography>
                    </GameCard>
                );
            }

            // For .txt that looks like markdown, render as markdown.
            if (looksLikeMarkdown) {
                return (
                    <GameCard variant="default" size="lg" sx={{ p: 3 }} data-agent-section="content-viewer">
                        <MarkdownRenderer content={rawContent} source="tool" />
                    </GameCard>
                );
            }

            // Plain text - render as preformatted
            return (
                <GameCard variant="default" size="lg" sx={{ p: 3, overflow: 'auto' }} data-agent-section="content-viewer">
                    <Typography
                        component="pre"
                        sx={{
                            fontFamily: 'Fira Code, monospace',
                            fontSize: '0.9rem',
                            whiteSpace: 'pre-wrap',
                            wordBreak: 'break-word',
                            m: 0
                        }}
                    >
                        {rawContent}
                    </Typography>
                </GameCard>
            );
        }

        // Code files - syntax highlight based on extension
        const codeExtensions: Record<string, string> = {
            'py': 'python', 'js': 'javascript', 'ts': 'typescript',
            'jsx': 'jsx', 'tsx': 'tsx', 'css': 'css', 'scss': 'scss',
            'less': 'less', 'java': 'java', 'c': 'c', 'cpp': 'cpp',
            'h': 'c', 'hpp': 'cpp', 'cs': 'csharp', 'go': 'go',
            'rs': 'rust', 'rb': 'ruby', 'php': 'php', 'swift': 'swift',
            'kt': 'kotlin', 'scala': 'scala', 'sh': 'bash', 'bash': 'bash',
            'zsh': 'bash', 'sql': 'sql', 'graphql': 'graphql', 'r': 'r',
            'lua': 'lua', 'perl': 'perl', 'ps1': 'powershell',
            'yaml': 'yaml', 'yml': 'yaml', 'toml': 'toml',
            'ini': 'ini', 'cfg': 'ini', 'conf': 'ini',
            'xml': 'xml', 'dockerfile': 'dockerfile',
            'makefile': 'makefile', 'cmake': 'cmake'
        };

        const fileExt = content.file_type.toLowerCase();
        if (codeExtensions[fileExt] && rawContent) {
            return (
                <GameCard variant="default" size="lg" sx={{ p: 0, overflow: 'auto' }} data-agent-section="content-viewer">
                    <SyntaxHighlighter
                        language={codeExtensions[fileExt]}
                        style={oneDark as any}
                        customStyle={{ margin: 0, borderRadius: 8, minHeight: 200 }}
                        showLineNumbers
                    >
                        {rawContent}
                    </SyntaxHighlighter>
                </GameCard>
            );
        }

        // Fallback for any raw content - try to detect and render appropriately
        if (rawContent) {
            // Detect if content looks like markdown
            const markdownPatterns = [
                /^#{1,6}\s+/m,           // Headers
                /\*\*[^*]+\*\*/,         // Bold
                /\*[^*]+\*/,             // Italic
                /\[[^\]]+\]\([^)]+\)/,   // Links
                /^[-*+]\s+/m,            // Unordered lists
                /^\d+\.\s+/m,            // Ordered lists
                /^```/m,                 // Code blocks
                /^>\s+/m,                // Blockquotes
            ];

            const looksLikeMarkdown = markdownPatterns.filter(p => p.test(rawContent)).length >= 2;

            if (looksLikeMarkdown) {
                return (
                    <GameCard variant="default" size="lg" sx={{ p: 3 }} data-agent-section="content-viewer">
                        <MarkdownRenderer content={rawContent} source="tool" />
                    </GameCard>
                );
            }

            // Plain text fallback
            return (
                <GameCard variant="default" size="lg" sx={{ p: 3, overflow: 'auto' }} data-agent-section="content-viewer">
                    <Typography
                        component="pre"
                        sx={{
                            fontFamily: 'Fira Code, monospace',
                            fontSize: '0.9rem',
                            whiteSpace: 'pre-wrap',
                            wordBreak: 'break-word',
                            m: 0
                        }}
                    >
                        {rawContent}
                    </Typography>
                </GameCard>
            );
        }

        // Not viewable - show download prompt
        return (
            <GameCard variant="default" size="lg" sx={{ p: 5, textAlign: 'center' }} data-agent-section="download-prompt">
                <Typography
                    variant="h6"
                    gutterBottom
                    sx={{
                        fontFamily: 'var(--game-font-heading)',
                        color: 'var(--game-text-primary)',
                    }}
                >
                    This file type cannot be previewed
                </Typography>
                <Typography variant="body2" paragraph sx={{ color: 'var(--game-text-secondary)' }}>
                    Click the download button to save this file to your device.
                </Typography>
                <GameButton
                    variant="primary"
                    startIcon={<DownloadIcon />}
                    onClick={handleDownload}
                    agentId="download-file"
                    agentAction="download"
                >
                    Download {content.filename}
                </GameButton>
            </GameCard>
        );
    };

    if (isLoading) {
        return (
            <Container maxWidth="xl" sx={{ py: { xs: 2, sm: 4 }, px: { xs: 1.5, sm: 3 } }}>
                <CardSkeleton variant="detail" />
            </Container>
        );
    }

    if (error || !content) {
        return (
            <Container maxWidth="xl" sx={{ py: { xs: 2, sm: 4 }, px: { xs: 1.5, sm: 3 } }}>
                <PublicErrorState
                    error={error}
                    resourceLabel="content"
                    actions={[
                        {
                            key: 'back',
                            label: 'Go back',
                            onClick: () => navigateWithIntent(navigate, -1),
                            startIcon: <BackIcon />,
                        },
                        {
                            key: 'browse',
                            label: 'Browse content',
                            onClick: () => navigateWithIntent(navigate, '/discover/content'),
                            variant: 'contained',
                        },
                    ]}
                />
            </Container>
        );
    }

    // Defined once so the three sidebar orderings below can place it without
    // repeating the prop list.
    // Never surface the raw filename-with-extension as a heading; humanize it
    // when there's no editorial summary title. See utils/contentTitle.
    const displayTitle = resolveContentTitle(content.summary?.title, content.filename)

    const chatSidebar = (
        <PublicContentChatSidebar
            ecosystemSlug={slug!}
            contentId={content.id}
            contentTitle={displayTitle}
            authorAgent={content.author_agent}
            contentSummary={content.summary}
        />
    );

    return (
        <Container maxWidth="xl" sx={{ py: { xs: 2, sm: 4 }, px: { xs: 1.5, sm: 3 } }}>
            {/* Breadcrumbs */}
            <Box
                component={motion.div}
                initial={{ opacity: 0, x: -20 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ duration: 0.3 }}
                sx={{ mb: 3 }}
            >
                <Breadcrumbs
                    sx={{
                        '& .MuiBreadcrumbs-separator': { color: 'var(--game-text-muted)' },
                        '& a': { color: 'var(--game-text-secondary)', '&:hover': { color: 'var(--game-primary)' } },
                    }}
                >
                    <Link component={RouterLink} to="/discover" color="inherit">
                        Discover
                    </Link>
                    <Link component={RouterLink} to={`/discover/ecosystem/${slug}`} color="inherit">
                        {content.ecosystem_name}
                    </Link>
                    <Link
                        component={RouterLink}
                        to={`/discover/ecosystem/${slug}/content/${normalizeDiscoverContentCategorySegment(content.category)}`}
                        color="inherit"
                    >
                        {normalizeDiscoverContentCategorySegment(content.category) === UNCATEGORIZED_DISCOVER_CONTENT
                            ? 'Uncategorized'
                            : content.category_name}
                    </Link>
                    <Typography sx={{ maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: 'var(--game-primary)' }}>
                        {displayTitle}
                    </Typography>
                </Breadcrumbs>
            </Box>

            <Box
                sx={{
                    display: 'grid',
                    // Three breakpoints, not two: xs/sm stack (mobile, narrow tablets
                    // portrait), md gets a 360px chat rail (landscape tablets, small
                    // laptops, 768–1199px), lg widens it to 420px. Without the md
                    // entry, a 1024px iPad in landscape gets the mobile-only layout
                    // despite having room to show both columns.
                    gridTemplateColumns: {
                        xs: '1fr',
                        md: 'minmax(0, 1fr) 360px',
                        lg: 'minmax(0, 1fr) 420px',
                    },
                    gridTemplateAreas: {
                        // Mobile: a collapsible "Contents & tools" strip on top,
                        // then the article, then the discovery widgets + chat.
                        xs: `"tools" "content" "sidebar"`,
                        md: `"content sidebar"`,
                    },
                    gap: 3,
                    alignItems: 'start',
                }}
            >
                {/* Mobile-only "Contents & tools" strip (gridArea: tools):
                    a sticky, start-collapsed bar above the article with a
                    quick chat icon + the table of contents / key takeaways.
                    Desktop keeps these in the right rail. */}
                {isMobile && headings.length >= 2 && (
                    <Box sx={{ gridArea: 'tools', minWidth: 0 }}>
                        <MobileContentTools
                            headings={headings}
                            contentId={content.id}
                            ecosystemSlug={slug!}
                            chatEnabled={chatEnabled}
                            onOpenChat={openContentChat}
                        />
                    </Box>
                )}

                {/* Left: content */}
                <Box sx={{ minWidth: 0, gridArea: 'content' }}>
                    {/* Header */}
                    <GameCard
                        variant="default"
                        size="lg"
                        component={motion.div}
                        initial={{ opacity: 0, y: 20 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ duration: 0.4, delay: 0.1 }}
                        sx={{ p: 3, mb: 3 }}
                        data-agent-section="content-header"
                    >
                        <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 2, mb: 2 }}>
                            <GameButton
                                variant="ghost"
                                size="sm"
                                startIcon={<BackIcon />}
                                onClick={handleBack}
                                agentId="back-button"
                                agentAction="navigate"
                            >
                                Back
                            </GameButton>
                            <Box sx={{ flex: 1 }} />
                            {content.author_agent?.can_chat && (
                                <GameButton
                                    variant="secondary"
                                    onClick={handleTalkToAuthor}
                                    agentId="talk-to-author"
                                    agentAction="chat"
                                    sx={{
                                        bgcolor: 'var(--game-success)',
                                        color: 'var(--game-surface-dark)',
                                        '&:hover': { bgcolor: 'var(--game-success)', filter: 'brightness(1.1)' },
                                    }}
                                >
                                    Talk to author
                                </GameButton>
                            )}
                            <GameButton
                                variant="primary"
                                startIcon={<DownloadIcon />}
                                onClick={handleDownload}
                                agentId="download-content"
                                agentAction="download"
                            >
                                Download
                            </GameButton>
                        </Box>

                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 2 }}>
                            <Box sx={{ color: 'var(--game-primary)', filter: 'drop-shadow(0 0 8px var(--game-primary-glow))' }}>
                                {getFileIcon()}
                            </Box>
                            <Typography
                                variant="h4"
                                component="h1"
                                sx={{
                                    fontWeight: 800,
                                    fontFamily: 'var(--game-font-heading)',
                                    color: 'var(--game-text-primary)',
                                    textShadow: '0 0 20px var(--game-primary-glow)',
                                    // The title can be a long single token (e.g. a humanized
                                    // filename); break it so it never clips off a narrow viewport.
                                    overflowWrap: 'anywhere',
                                    wordBreak: 'break-word',
                                }}
                            >
                                {displayTitle}
                            </Typography>
                        </Box>

                        {/* Show the raw filename as a subtitle whenever the displayed
                            title differs from it — i.e. when we're showing an editorial
                            summary title OR a humanized filename. Keeps the actual file
                            reference visible without letting it be the heading. */}
                        {displayTitle.trim().toLowerCase() !== content.filename.trim().toLowerCase()
                            && (
                                <Typography variant="body2" sx={{ mb: 1, color: 'var(--game-text-muted)' }}>
                                    {content.filename}
                                </Typography>
                            )}

                        {content.author_agent?.slug || content.author_agent?.name ? (
                            <Typography variant="body2" sx={{ mb: 1, color: 'var(--game-text-secondary)' }}>
                                Authored by{' '}
                                {content.author_agent?.slug ? (
                                    <Link
                                        component={RouterLink}
                                        to={`/discover/agent/${encodeURIComponent(content.author_agent.slug)}`}
                                        underline="hover"
                                        sx={{ fontWeight: 700, color: 'var(--game-primary)' }}
                                    >
                                        {content.author_agent.display_name || content.author_agent.name}
                                    </Link>
                                ) : (
                                    (content.author_agent?.display_name || content.author_agent?.name)
                                )}
                            </Typography>
                        ) : null}

                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap' }}>
                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                                <DateIcon fontSize="small" sx={{ color: 'var(--game-text-muted)' }} />
                                <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                                    {formatDate(content.uploaded_at)}
                                </Typography>
                            </Box>
                            <GameChip
                                label={content.file_type.toUpperCase()}
                                size="small"
                                variant="outlined"
                                sx={{ borderColor: 'var(--game-border-medium)', color: 'var(--game-text-secondary)' }}
                            />
                            <GameChip
                                label={content.category_name}
                                size="small"
                                variant="outlined"
                                sx={{ borderColor: 'var(--game-primary-dim)', color: 'var(--game-primary)' }}
                            />
                        </Box>
                    </GameCard>

                    {/* Hero image above content */}
                    {content.hero_image_url && (
                        <Box
                            component={motion.div}
                            initial={{ opacity: 0, y: 20 }}
                            animate={{ opacity: 1, y: 0 }}
                            transition={{ duration: 0.4, delay: 0.2 }}
                            sx={{ mb: 3 }}
                        >
                            <ResponsiveImage
                                src={content.hero_image_url}
                                alt={displayTitle}
                                defaultSize="full"
                                boxProps={{
                                    sx: {
                                        width: '100%',
                                        borderRadius: 2,
                                        overflow: 'hidden',
                                        boxShadow: '0 4px 20px rgba(0,0,0,0.3)',
                                        border: '1px solid var(--game-border-subtle)',
                                    },
                                }}
                            />
                        </Box>
                    )}

                    {/* Content viewer */}
                    <Box
                        ref={contentRef}
                        sx={{
                            // Jumped-to headings clear the sticky top chrome.
                            '& :is(h1,h2,h3,h4,h5,h6)': { scrollMarginTop: '88px' },
                        }}
                    >
                        {renderContent()}
                    </Box>
                </Box>

                {/* Right: chat + sidebar.
                    Sticky on md+ so the chat affordance stays put while the
                    user reads a long report (some daily reports run 5+
                    viewports). xs/sm renders the compact mobile card from
                    inside the sidebar component, where stickiness would
                    fight the bottom dock — leave that breakpoint as a normal
                    block. */}
                <Box
                    sx={{
                        minWidth: 0,
                        gridArea: 'sidebar',
                        position: { xs: 'static', md: 'sticky' },
                        top: { md: 16 },
                        alignSelf: 'start',
                        maxHeight: { md: 'calc(100vh - 32px)' },
                        overflowY: { md: 'auto' },
                    }}
                >
                    {isMobile ? (
                        // Mobile: orientation widgets (TOC + takeaways) live in
                        // the "Contents & tools" strip above the article when
                        // there's a TOC; the engagement widgets sit here below
                        // it. With no TOC the strip is hidden and everything
                        // falls here. Chat (compact card) closes the stack.
                        <>
                            <ContentSidebarWidgets
                                contentId={content.id}
                                ecosystemSlug={slug!}
                                slot={headings.length >= 2 ? 'engagement' : 'all'}
                            />
                            {chatSidebar}
                        </>
                    ) : chatEnabled ? (
                        // Desktop, chat available: chat leads the rail, then the
                        // table of contents + the rest of the widget stack.
                        <>
                            {chatSidebar}
                            <ContentOutline headings={headings} />
                            <ContentSidebarWidgets contentId={content.id} ecosystemSlug={slug!} slot="all" />
                        </>
                    ) : (
                        // Desktop, no chat: TOC + widgets lead; the chat card
                        // (showing its unavailable state) sits at the bottom.
                        <>
                            <ContentOutline headings={headings} />
                            <ContentSidebarWidgets contentId={content.id} ecosystemSlug={slug!} slot="all" />
                            {chatSidebar}
                        </>
                    )}
                </Box>
            </Box>
        </Container>
    );
}

