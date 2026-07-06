import React, { useEffect, useMemo, useState } from 'react'
import ArchitectureIcon from '@mui/icons-material/Architecture'
import BackIcon from '@mui/icons-material/ArrowBack'
import ArticleIcon from '@mui/icons-material/Article'
import AssessmentIcon from '@mui/icons-material/Assessment'
import AssignmentIcon from '@mui/icons-material/Assignment'
import BusinessIcon from '@mui/icons-material/Business'
import DateIcon from '@mui/icons-material/CalendarToday'
import CodeIcon from '@mui/icons-material/Code'
import TemplateIcon from '@mui/icons-material/CopyAll'
import DatasetIcon from '@mui/icons-material/Dataset'
import DescriptionIcon from '@mui/icons-material/Description'
import DownloadIcon from '@mui/icons-material/Download'
import FileCopyIcon from '@mui/icons-material/FileCopy'
import FolderIcon from '@mui/icons-material/Folder'
import GavelIcon from '@mui/icons-material/Gavel'
import ImageIcon from '@mui/icons-material/Image'
import MenuBookIcon from '@mui/icons-material/MenuBook'
import NewReleasesIcon from '@mui/icons-material/NewReleases'
import PdfIcon from '@mui/icons-material/PictureAsPdf'
import PolicyIcon from '@mui/icons-material/Policy'
import SchoolIcon from '@mui/icons-material/School'
import ScienceIcon from '@mui/icons-material/Science'
import StorageIcon from '@mui/icons-material/Storage'
import TextIcon from '@mui/icons-material/TextSnippet'
import ComplianceIcon from '@mui/icons-material/VerifiedUser'
import ViewIcon from '@mui/icons-material/Visibility'
import {
  Box,
  Breadcrumbs,
  Container,
  Divider,
  Grid,
  Link,
  Skeleton,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { Link as RouterLink, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { useOptionalEcosystem } from '../components/EcosystemProvider'
import { PublicErrorState, ResponsiveImage } from '../components/common'
import {
  GameButton,
  GameCard,
  GameChip,
  GamePaginationControls,
  GameResultsCount,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../components/game'
import { formatDate } from '../utils/fileUtils'
import { resolveContentTitle } from '../utils/contentTitle'
import { navigateWithIntent } from '../utils/navigationLoading'
import { UNCATEGORIZED_DISCOVER_CONTENT, buildPublicDiscoverContentPath } from '../utils/publicDiscoverLinks'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverHubMeta } from '../utils/seo'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { useWebMCP } from '../webmcp'

// Icon mapping for dynamic categories
const ICON_MAP: Record<string, React.ElementType> = {
    Article: ArticleIcon,
    Description: DescriptionIcon,
    MenuBook: MenuBookIcon,
    Assignment: AssignmentIcon,
    Science: ScienceIcon,
    Assessment: AssessmentIcon,
    School: SchoolIcon,
    Code: CodeIcon,
    Architecture: ArchitectureIcon,
    NewReleases: NewReleasesIcon,
    Policy: PolicyIcon,
    Gavel: GavelIcon,
    Folder: FolderIcon,
    Storage: StorageIcon,
    FileCopy: FileCopyIcon,
    Business: BusinessIcon, // Keep BusinessIcon for case_studies
    VerifiedUser: ComplianceIcon, // Keep ComplianceIcon for compliance
    Dataset: DatasetIcon, // Keep DatasetIcon for datasets
    CopyAll: TemplateIcon // Keep TemplateIcon for templates
};

interface ContentSummary {
    title: string;
    one_liner?: string | null;
    summary: string;
}

interface PublicContent {
    id: number;
    filename: string;
    path: string;
    category: string;
    slug?: string | null;
    uploaded_at: string;
    agent_id?: number;
    file_size?: number;
    file_type?: string;
    mime_type?: string;
    hero_image_url?: string | null;
    summary?: ContentSummary | null;
    author_agent?: {
        id: number
        slug: string
        name: string
        display_name?: string | null
        avatar_url?: string | null
    } | null;
}

interface PublicContentResponse {
    total: number;
    skip: number;
    limit: number;
    results: PublicContent[];
}

interface EcosystemInfo {
    id: number;
    name: string;
    slug: string;
}

interface CategoryInfo {
    id: number;
    name: string;
    slug: string;
    icon_name: string; // e.g., "Description", "Article"
    description?: string;
    default_view_style?: 'file' | 'newsletter' | 'magazine' | null;
}

export function PublicContentPage() {
    const PAGE_SIZE = 12;

    // Get slug from ecosystem context (subdomain routing) or URL params (path routing)
    const ecosystemContext = useOptionalEcosystem()
    const { slug: paramSlug, category } = useParams<{ slug: string; category: string }>();
    const slug = ecosystemContext?.slug ?? paramSlug;
    useWebMCP('discover-content', { ecosystemSlug: slug })
    const navigate = useNavigate();
    const [ecosystem, setEcosystem] = useState<EcosystemInfo | null>(null);
    const [page, setPage] = useState(0);

    // Fetch ecosystem info
    const { data: ecosystemData } = useQuery({
        queryKey: ['public-ecosystem-info', slug],
        queryFn: async () => {
            const response = await api.get(`/api/public/ecosystems/${slug}`);
            return response.data;
        },
        enabled: !!slug,
        onSuccess: (data) => setEcosystem(data)
    });

    // Fetch categories for the ecosystem
    const { data: categoriesData } = useQuery<CategoryInfo[]>({
        queryKey: ['public-ecosystem-categories', slug],
        queryFn: async () => {
            const response = await api.get(`/api/public/ecosystems/${slug}/categories`);
            return response.data;
        },
        enabled: !!slug
    });

    const categoryInfo = categoriesData?.find(cat => cat.slug === category);
    const CategoryIcon = categoryInfo && ICON_MAP[categoryInfo.icon_name] ? ICON_MAP[categoryInfo.icon_name] : ArticleIcon;

    const categoryViewStyle =
        categoryInfo?.default_view_style ||
        (ecosystemData as any)?.content_views?.public?.category_page?.style ||
        'magazine';

    const gridColumns = useMemo(() => {
        if (categoryViewStyle === 'newsletter') return { xs: 12, sm: 12, md: 6 }
        if (categoryViewStyle === 'magazine') return { xs: 12, sm: 6, md: 4 }
        return { xs: 12, sm: 6, md: 4 }
    }, [categoryViewStyle])

    // Fetch content for this category
    const { data: contentResponse, isLoading, error } = useQuery<PublicContentResponse>({
        queryKey: ['public-content', slug, category, page, PAGE_SIZE],
        queryFn: async () => {
            const skip = page * PAGE_SIZE;
            const response = await api.get(`/api/public/ecosystems/${slug}/content`, {
                params: { category, skip, limit: PAGE_SIZE }
            });
            return response.data;
        },
        enabled: !!slug && !!category
    });
    // Hold the navigation overlay until primary data is ready (routeLoadingStore).
    useMarkRouteReady(isLoading);

    const contentList = contentResponse?.results || [];
    const totalResults = contentResponse?.total ?? contentList.length;
    const totalPages = Math.max(1, Math.ceil(totalResults / PAGE_SIZE));

    // Framer stagger on large lists causes noticeable jank on some devices.
    // Keep motion for smaller page sets, render static grid for denser pages.
    const shouldAnimateGrid = contentList.length <= 24;

    // Reset paging when browsing a different ecosystem/category.
    useEffect(() => {
        setPage(0);
    }, [slug, category]);

    // Clamp page if total shrinks (e.g., filters/data changes).
    useEffect(() => {
        if (page > totalPages - 1) {
            setPage(Math.max(0, totalPages - 1));
        }
    }, [page, totalPages]);

    // GamePaginationControls handles scroll-to-top on page change.
    const handlePageChange = (nextPage: number) => {
        setPage(nextPage);
    };

    const pageMeta = useMemo(() => {
        if (!ecosystem) return null
        if (categoryInfo) {
            return generateDiscoverHubMeta({
                path: `/discover/ecosystem/${slug}/content/${category}`,
                title: `${categoryInfo.name} - ${ecosystem.name}`,
                description: `Browse ${categoryInfo.name.toLowerCase()} from ${ecosystem.name} on LaborForge.`,
            })
        }
        if (category) {
            const rawTitle =
                category === UNCATEGORIZED_DISCOVER_CONTENT
                    ? 'Uncategorized'
                    : category.charAt(0).toUpperCase() + category.slice(1)
            return generateDiscoverHubMeta({
                path: `/discover/ecosystem/${slug}/content/${category}`,
                title: `${rawTitle} - ${ecosystem.name}`,
                description: `Browse ${rawTitle.toLowerCase()} for ${ecosystem.name}`,
            })
        }
        return null
    }, [ecosystem, category, categoryInfo, slug])
    usePublicPageSeo(pageMeta)

    const handleBack = () => {
        navigateWithIntent(navigate, `/discover/ecosystem/${slug}`);
    };

    const handleDownload = (item: PublicContent) => {
        // Create a temporary link element to trigger download
        // This assumes a public download endpoint exists
        const link = document.createElement('a');
        link.href = `/api/public/content/${item.id}/download`;
        link.download = item.filename;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
    };

    const categoryTitle = !category
        ? 'Content'
        : category === UNCATEGORIZED_DISCOVER_CONTENT
          ? 'Uncategorized'
          : category.charAt(0).toUpperCase() + category.slice(1);

    if (isLoading) {
        return (
            <Container maxWidth="xl" sx={{ py: { xs: 2, sm: 4 }, px: { xs: 1.5, sm: 3 } }}>
                <Skeleton variant="text" width="30%" height={40} sx={{ mb: 4 }} />
                <Grid container spacing={3}>
                    {[...Array(6)].map((_, i) => (
                        <Grid item xs={12} md={4} key={i}>
                            <Skeleton variant="rectangular" height={200} />
                        </Grid>
                    ))}
                </Grid>
            </Container>
        );
    }

    if (error) {
        return (
            <Container maxWidth="xl" sx={{ py: { xs: 2, sm: 4 }, px: { xs: 1.5, sm: 3 } }}>
                <PublicErrorState
                    error={error}
                    resourceLabel="content"
                    actions={[
                        {
                            key: 'back',
                            label: 'Back to ecosystem',
                            onClick: handleBack,
                            startIcon: <BackIcon />,
                            variant: 'contained',
                        },
                    ]}
                />
            </Container>
        );
    }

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
                        {ecosystem?.name || slug}
                    </Link>
                    <Typography sx={{ color: 'var(--game-primary)' }}>{categoryInfo?.name || categoryTitle}</Typography>
                </Breadcrumbs>
            </Box>

            <GameCard
                variant="default"
                size="lg"
                component={motion.div}
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.4, delay: 0.1 }}
                sx={{ mb: 4, p: 3 }}
                data-agent-section="category-header"
            >
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 2 }}>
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
                </Box>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 1 }}>
                    <CategoryIcon sx={{ fontSize: 40, color: 'var(--game-primary)', filter: 'drop-shadow(0 0 8px var(--game-primary-glow))' }} />
                    <Typography
                        variant="h4"
                        component="h1"
                        sx={{
                            fontWeight: 800,
                            fontFamily: 'var(--game-font-heading)',
                            color: 'var(--game-text-primary)',
                            textShadow: '0 0 20px var(--game-primary-glow)',
                        }}
                    >
                        {categoryInfo?.name || 'Content'}
                    </Typography>
                </Box>
                <Typography
                    variant="body1"
                    sx={{
                        ml: 7,
                        color: 'var(--game-text-secondary)',
                        fontFamily: 'var(--game-font-body)',
                    }}
                >
                    Browse all {categoryInfo?.name?.toLowerCase() || 'content'} published by {ecosystem?.name || 'this ecosystem'}
                </Typography>
                <GameResultsCount
                    shown={contentList.length}
                    total={totalResults}
                    entityName="items"
                    sx={{ ml: 7, mt: 1 }}
                />
            </GameCard>

            {contentList && contentList.length > 0 ? (
                <Grid
                    container
                    spacing={3}
                    component={shouldAnimateGrid ? motion.div : 'div'}
                    {...(shouldAnimateGrid
                        ? {
                            variants: staggerContainerVariants,
                            initial: 'hidden' as const,
                            animate: 'visible' as const,
                        }
                        : {})}
                >
                    {contentList.map((item) => {
                        // Determine if file is viewable
                        const viewableTypes = ['md', 'txt', 'html', 'htm', 'pdf', 'png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'json'];
                        const isViewable = viewableTypes.includes(item.file_type || '');

                        // Get appropriate icon based on file type
                        const getFileIcon = () => {
                            const type = item.file_type || '';
                            if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(type)) return <ImageIcon sx={{ color: 'var(--game-primary)' }} fontSize="large" />;
                            if (type === 'pdf') return <PdfIcon sx={{ color: 'var(--game-error)' }} fontSize="large" />;
                            if (['md', 'txt', 'html', 'htm'].includes(type)) return <TextIcon sx={{ color: 'var(--game-primary)' }} fontSize="large" />;
                            return <CategoryIcon sx={{ color: 'var(--game-primary)' }} fontSize="large" />;
                        };

                        return (
                            <Grid
                                item
                                key={item.id}
                                {...gridColumns}
                                component={shouldAnimateGrid ? motion.div : 'div'}
                                {...(shouldAnimateGrid ? { variants: staggerItemVariants } : {})}
                            >
                                <GameCard
                                    variant="default"
                                    size="md"
                                    sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}
                                    data-agent-id={`content-${item.id}`}
                                    data-agent-section="content-card"
                                >
                                    {item.hero_image_url && (
                                        <ResponsiveImage
                                            src={item.hero_image_url}
                                            alt={resolveContentTitle(item.summary?.title, item.filename)}
                                            defaultSize="small"
                                            srcSetSizes={['small', 'medium', 'large', 'xl']}
                                            sizes="(max-width: 600px) 100vw, (max-width: 1200px) 50vw, 33vw"
                                            boxProps={{
                                                sx: {
                                                    width: '100%',
                                                    aspectRatio: '16 / 9',
                                                    objectFit: 'cover',
                                                    borderBottom: '1px solid var(--game-border-subtle)',
                                                },
                                            }}
                                            onError={(e: any) => {
                                                e.currentTarget.style.display = 'none'
                                            }}
                                        />
                                    )}
                                    <Box sx={{ p: 2, flexGrow: 1 }}>
                                        <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 2, mb: 2 }}>
                                            {getFileIcon()}
                                            <Box sx={{ flex: 1, minWidth: 0 }}>
                                                <Typography
                                                    variant="h6"
                                                    sx={{
                                                        fontWeight: 600,
                                                        overflow: 'hidden',
                                                        textOverflow: 'ellipsis',
                                                        whiteSpace: 'nowrap',
                                                        fontFamily: 'var(--game-font-heading)',
                                                        color: 'var(--game-text-primary)',
                                                    }}
                                                    title={resolveContentTitle(item.summary?.title, item.filename)}
                                                >
                                                    {resolveContentTitle(item.summary?.title, item.filename)}
                                                </Typography>
                                                {item.summary?.title && (
                                                    <Typography variant="caption" sx={{ display: 'block', color: 'var(--game-text-muted)' }}>
                                                        {item.filename}
                                                    </Typography>
                                                )}
                                            </Box>
                                        </Box>

                                        {/* Summary section */}
                                        {item.summary?.one_liner && (
                                            <Typography
                                                variant="body2"
                                                sx={{
                                                    mb: 2,
                                                    fontStyle: 'italic',
                                                    borderLeft: '2px solid var(--game-primary)',
                                                    pl: 1.5,
                                                    color: 'var(--game-text-secondary)',
                                                }}
                                            >
                                                {item.summary.one_liner}
                                            </Typography>
                                        )}

                                        {item.summary?.summary && (
                                            <Typography
                                                variant="body2"
                                                sx={{
                                                    mb: 2,
                                                    display: '-webkit-box',
                                                    WebkitLineClamp: 3,
                                                    WebkitBoxOrient: 'vertical',
                                                    overflow: 'hidden',
                                                    color: 'var(--game-text-secondary)',
                                                }}
                                            >
                                                {item.summary.summary}
                                            </Typography>
                                        )}

                                        {item.author_agent?.slug || item.author_agent?.name ? (
                                            <Typography variant="caption" sx={{ display: 'block', mb: 1, color: 'var(--game-text-muted)' }}>
                                                Authored by{' '}
                                                {item.author_agent?.slug ? (
                                                    <Link
                                                        component={RouterLink}
                                                        to={`/discover/agent/${encodeURIComponent(item.author_agent.slug)}`}
                                                        underline="hover"
                                                        sx={{ fontWeight: 700, color: 'var(--game-primary)' }}
                                                    >
                                                        {item.author_agent.display_name || item.author_agent.name}
                                                    </Link>
                                                ) : (
                                                    (item.author_agent?.display_name || item.author_agent?.name)
                                                )}
                                            </Typography>
                                        ) : null}

                                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mt: 'auto' }}>
                                            <DateIcon fontSize="small" sx={{ color: 'var(--game-text-muted)' }} />
                                            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                                                {formatDate(item.uploaded_at)}
                                            </Typography>
                                            {item.file_type && (
                                                <GameChip
                                                    label={item.file_type.toUpperCase()}
                                                    size="small"
                                                    variant="outlined"
                                                    sx={{
                                                        ml: 'auto',
                                                        borderColor: 'var(--game-border-medium)',
                                                        color: 'var(--game-text-secondary)',
                                                    }}
                                                />
                                            )}
                                        </Box>
                                    </Box>
                                    <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />
                                    <Box sx={{ display: 'flex', justifyContent: 'space-between', p: 1.5 }}>
                                        {isViewable ? (
                                            <GameButton
                                                variant="primary"
                                                size="sm"
                                                startIcon={<ViewIcon />}
                                                component={RouterLink}
                                                to={buildPublicDiscoverContentPath(slug, category, {
                                                    contentSlug: item.slug || undefined,
                                                    contentId: item.slug ? undefined : item.id,
                                                })}
                                                agentId={`view-${item.id}`}
                                                agentAction="view"
                                            >
                                                View
                                            </GameButton>
                                        ) : (
                                            <Box />
                                        )}
                                        <GameButton
                                            variant="ghost"
                                            size="sm"
                                            startIcon={<DownloadIcon />}
                                            onClick={() => handleDownload(item)}
                                            agentId={`download-${item.id}`}
                                            agentAction="download"
                                        >
                                            Download
                                        </GameButton>
                                    </Box>
                                </GameCard>
                            </Grid>
                        );
                    })}
                </Grid>
            ) : (
                <GameCard variant="default" size="lg" sx={{ p: 5, textAlign: 'center' }} data-agent-section="empty-state">
                    <Typography
                        variant="h6"
                        gutterBottom
                        sx={{
                            color: 'var(--game-text-secondary)',
                            fontFamily: 'var(--game-font-heading)',
                        }}
                    >
                        No content found
                    </Typography>
                    <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                        There are no items in the {category} category yet.
                    </Typography>
                </GameCard>
            )}

            <GamePaginationControls
                page={page}
                totalPages={totalPages}
                onPageChange={handlePageChange}
                variant="standard"
                size="sm"
                styledPageInfo
                hideOnSinglePage
                sx={{ mt: 3 }}
                agentId="public-content-pagination"
            />
        </Container>
    );
}
