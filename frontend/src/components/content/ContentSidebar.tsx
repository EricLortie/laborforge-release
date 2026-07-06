import React, { useMemo } from 'react'
import DocumentsIcon from '@mui/icons-material/Article'
import AudioIcon from '@mui/icons-material/AudioFile'
import CategoryIcon from '@mui/icons-material/Category'
import ImageIcon from '@mui/icons-material/Image'
import SummariesIcon from '@mui/icons-material/Summarize'
import VideoIcon from '@mui/icons-material/VideoLibrary'
import { useMediaQuery, useTheme } from '@mui/material'
import { useSidebarOffset } from '../../contexts/SidebarOffsetContext'
import { useBlockMenuState } from '../../hooks/useBlockMenuState'
import { useEcosystem } from '../EcosystemProvider'
import { BlockMenu } from '../layout/BlockMenu'
import type { BlockMenuSectionConfig } from '../layout/BlockMenu'
import { CollapsibleSidebar, useSidebarContext } from '../layout/CollapsibleSidebar'
import { useSession } from '../SessionManager'


type ContentMenuItemConfig = {
  itemKey: string;
  label: string;
  description: string;
  icon: React.ReactNode;
  path: string;
  adminOnly?: boolean;
};

/**
 * Get content menu sections for BlockMenu
 * Organized into logical groupings for content management
 */
export const getContentBlockMenuSections = (
  slug: string,
  userRole: string,
  isSuperuser: boolean
): BlockMenuSectionConfig[] => {
  const sections: BlockMenuSectionConfig[] = [];
  const normalizedRole = userRole || 'member';

  const filterByRole = (items: ContentMenuItemConfig[]) => {
    return items
      .filter((item) => {
        if (item.adminOnly && normalizedRole !== 'admin' && !isSuperuser) return false;
        return true;
      })
      .map(({ adminOnly, ...item }) => item);
  };

  // 1. DOCUMENTS - Text-based content
  sections.push({
    id: 'documents',
    title: 'Documents',
    icon: <DocumentsIcon />,
    color: '#2196F3', // Blue
    items: filterByRole([
      {
        itemKey: 'all-documents',
        label: 'All Documents',
        description: 'Files, articles, and uploads',
        icon: <DocumentsIcon />,
        path: `/ecosystem/${slug}/content/documents`
      },
      {
        itemKey: 'categories',
        label: 'Categories',
        description: 'Organize content by topic',
        icon: <CategoryIcon />,
        path: `/ecosystem/${slug}/content/categories`
      },
    ])
  });

  // 2. MEDIA - Visual and audio content
  sections.push({
    id: 'media',
    title: 'Media',
    icon: <ImageIcon />,
    color: '#4CAF50', // Green
    items: filterByRole([
      {
        itemKey: 'images',
        label: 'Images',
        description: 'Photos, graphics, and generated images',
        icon: <ImageIcon />,
        path: `/ecosystem/${slug}/content/images`
      },
      {
        itemKey: 'videos',
        label: 'Videos',
        description: 'Video content and recordings',
        icon: <VideoIcon />,
        path: `/ecosystem/${slug}/content/videos`
      },
      {
        itemKey: 'audio',
        label: 'Audio',
        description: 'Podcasts, music, and audio files',
        icon: <AudioIcon />,
        path: `/ecosystem/${slug}/content/audio`
      },
    ])
  });

  // 3. GENERATED - AI-generated content
  sections.push({
    id: 'generated',
    title: 'Generated',
    icon: <SummariesIcon />,
    color: '#9C27B0', // Purple
    items: filterByRole([
      {
        itemKey: 'summaries',
        label: 'Summaries',
        description: 'AI-generated summaries and analyses',
        icon: <SummariesIcon />,
        path: `/ecosystem/${slug}/content/summaries`
      },
    ])
  });

  return sections.filter(section => section.items.length > 0);
};

/**
 * Content menu content that adapts to collapsed state
 */
const ContentMenuContent: React.FC<{
  menuSections: BlockMenuSectionConfig[];
  menuState: ReturnType<typeof useBlockMenuState>;
}> = ({ menuSections, menuState }) => {
  const { collapsed } = useSidebarContext();

  return (
    <BlockMenu
      sections={menuSections}
      state={menuState}
      width={320}
      elevated={false}
      collapsed={collapsed}
    />
  );
};

/**
 * Sidebar navigation for content pages
 * Uses BlockMenu with collapsible sections
 */
export default function ContentSidebar() {
  const theme = useTheme();
  const { slug, userRole } = useEcosystem();
  const { user } = useSession();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const isNarrowDesktop = useMediaQuery(theme.breakpoints.down('lg'));
  const { mainSidebarVisibleWidth } = useSidebarOffset();
  const isSuperuser = user?.is_superuser ?? false;

  // Get menu sections configuration
  const menuSections = useMemo(
    () => getContentBlockMenuSections(
      slug,
      userRole || 'member',
      isSuperuser
    ),
    [slug, userRole, isSuperuser]
  );

  // Initialize menu state
  const menuState = useBlockMenuState({
    syncWithUrl: false,
    autoOpenActive: true,
    persist: true,
    storageKey: 'content-menu-state',
  });

  // Don't render sidebar on mobile (bottom nav will be shown instead)
  if (isMobile) {
    return null;
  }

  return (
    <CollapsibleSidebar
      width={320}
      collapsedWidth={72}
      defaultCollapsed={true}
      persistState={true}
      storageKey="content-sidebar-collapsed"
      leftOffset={mainSidebarVisibleWidth}
      forceCollapsed={isNarrowDesktop}
      collapsible={!isNarrowDesktop}
      autoExpandOnInteraction={!isNarrowDesktop}
      hoverPeek={true}
    >
      <ContentMenuContent menuSections={menuSections} menuState={menuState} />
    </CollapsibleSidebar>
  );
}
