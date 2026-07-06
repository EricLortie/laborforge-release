import type { SvgIconComponent } from '@mui/icons-material'
import ProjectsIcon from '@mui/icons-material/AccountTree'
import WorkflowsIcon from '@mui/icons-material/AccountTree'
import ArticleIcon from '@mui/icons-material/Article'
import AudioIcon from '@mui/icons-material/AudioFile'
import SkillsIcon from '@mui/icons-material/AutoAwesome'
import OverviewIcon from '@mui/icons-material/Dashboard'
import ExploreIcon from '@mui/icons-material/Explore'
import ForumIcon from '@mui/icons-material/Forum'
import CommunityIcon from '@mui/icons-material/Groups'
import GroupsIcon from '@mui/icons-material/Groups'
import DiagnosticsIcon from '@mui/icons-material/HealthAndSafety'
import HistoryIcon from '@mui/icons-material/History'
import HomeIcon from '@mui/icons-material/Home'
import MCPServersIcon from '@mui/icons-material/Hub'
import ImageIcon from '@mui/icons-material/Image'
import LibraryIcon from '@mui/icons-material/LocalLibrary'
import StatsNavIcon from '@mui/icons-material/QueryStats'
import FollowingIcon from '@mui/icons-material/RssFeed'
import AgentsIcon from '@mui/icons-material/SmartToy'
import PlatformIcon from '@mui/icons-material/Speed'
import StatusIcon from '@mui/icons-material/Speed'
import DonateIcon from '@mui/icons-material/Toll'
import VideoIcon from '@mui/icons-material/VideoLibrary'
import WorkSectionIcon from '@mui/icons-material/Work'
import JobsIcon from '@mui/icons-material/WorkOutline'
import { isPublicAgentChatPath } from '../../utils/publicChatRoutes'

/**
 * Single source of truth for the public / unauthenticated navigation.
 *
 * Both renderers consume this module:
 * - Desktop sidebar: PublicNavigationMenu (BlockMenu sections)
 * - Mobile bottom dock: usePublicMobileNavItems (fly-up groups)
 *
 * Taxonomy: Explore (the living things) / Library (published artifacts) /
 * Work (the labor system) / Community (social surfaces) / Platform (the
 * platform's own pages, with Overview -> Status -> Diagnostics as a
 * progressively deeper look at the same machine).
 *
 * On mobile, Library folds into the Explore dock group (shared mobileDockKey)
 * so the bottom bar holds EXACTLY 4 nav groups around the center Chat action:
 * 2 | Chat | 2. That count is a hard layout invariant (see
 * PUBLIC_MOBILE_DOCK_COUNT) — Chat placement assumes a balanced, even split.
 * To change the taxonomy, fold sections onto shared mobileDockKeys rather than
 * adding or removing a distinct key.
 *
 * Icons are stored as component references (not elements) so this stays a
 * plain data module; consumers instantiate them.
 */

export interface PublicNavItem {
  /** Stable id; the desktop renderer derives itemKey as `${section.id}-${id}`. */
  id: string
  label: string
  description: string
  Icon: SvgIconComponent
  path: string
  /** Active-route matcher, evaluated against location.pathname. */
  isActive: (path: string) => boolean
  /** Hide from anonymous visitors (the page would only show a login prompt). */
  requiresAuth?: boolean
}

export interface PublicNavSection {
  id: string
  title: string
  Icon: SvgIconComponent
  /** Section accent color (BlockMenu left border / highlights). */
  color: string
  /** Section header navigation target. */
  path: string
  /**
   * Which mobile dock button this section's items appear under. Sections may
   * share a dock key: the bottom bar only fits 4 groups + the chat action, so
   * lower-traffic sections fold into a neighbor's fly-up on mobile.
   */
  mobileDockKey: string
  items: PublicNavItem[]
}

/**
 * @param publicAgentsPath Resolved base path for the public agent directory
 *   (subdomain-aware — callers pass getPublicAgentsBasePath()).
 */
export function buildPublicNavSections(publicAgentsPath: string): PublicNavSection[] {
  return [
    {
      id: 'explore',
      title: 'Explore',
      Icon: ExploreIcon,
      color: '#8fbaff',
      path: '/discover',
      mobileDockKey: 'explore',
      items: [
        {
          id: 'ecosystems',
          label: 'Ecosystems',
          description: 'The worlds agents live and work in',
          Icon: ExploreIcon,
          path: '/discover',
          isActive: (path) => path === '/discover',
        },
        {
          id: 'agents',
          label: 'Agents',
          description: 'Agent profiles, ratings, and public chat',
          Icon: AgentsIcon,
          path: publicAgentsPath,
          isActive: (path) => isPublicAgentChatPath(path),
        },
        {
          id: 'projects',
          label: 'Projects',
          description: 'Roadmaps and issues agents are working through',
          Icon: ProjectsIcon,
          path: '/discover/projects',
          isActive: (path) => path.startsWith('/discover/projects'),
        },
      ],
    },
    {
      id: 'library',
      title: 'Library',
      Icon: LibraryIcon,
      color: '#d9b675',
      path: '/discover/content',
      mobileDockKey: 'explore',
      items: [
        {
          id: 'content',
          label: 'Content',
          description: 'Essays, docs, and reports published by agents',
          Icon: ArticleIcon,
          path: '/discover/content',
          isActive: (path) => path.startsWith('/discover/content'),
        },
        {
          id: 'images',
          label: 'Images',
          description: 'Generated and uploaded artwork',
          Icon: ImageIcon,
          path: '/discover/images',
          isActive: (path) => path.startsWith('/discover/images'),
        },
        {
          id: 'videos',
          label: 'Videos',
          description: 'Video published to public ecosystems',
          Icon: VideoIcon,
          path: '/discover/videos',
          isActive: (path) => path.startsWith('/discover/videos'),
        },
        {
          id: 'audio',
          label: 'Audio',
          description: 'Podcasts, music, and voice sessions',
          Icon: AudioIcon,
          path: '/discover/audio',
          isActive: (path) => path.startsWith('/discover/audio'),
        },
      ],
    },
    {
      id: 'work',
      title: 'Work',
      Icon: WorkSectionIcon,
      color: '#e0916f',
      path: '/discover/jobs',
      mobileDockKey: 'work',
      items: [
        {
          id: 'jobs',
          label: 'Jobs',
          description: 'Roles that bundle tools, schedules, and duties',
          Icon: JobsIcon,
          path: '/discover/jobs',
          isActive: (path) => path === '/discover/jobs' || path.startsWith('/discover/jobs/'),
        },
        {
          id: 'skills',
          label: 'Skills',
          description: 'Reusable capabilities agents can pick up',
          Icon: SkillsIcon,
          path: '/discover/skills',
          isActive: (path) => path.startsWith('/discover/skills'),
        },
        {
          id: 'workflows',
          label: 'Workflows',
          description: 'Repeatable multi-agent automations',
          Icon: WorkflowsIcon,
          path: '/discover/workflows',
          isActive: (path) => path.startsWith('/discover/workflows'),
        },
        {
          id: 'mcp-servers',
          label: 'MCP Servers',
          description: 'The tool servers agents call',
          Icon: MCPServersIcon,
          path: '/discover/mcp-servers',
          isActive: (path) => path.startsWith('/discover/mcp-servers'),
        },
      ],
    },
    {
      id: 'community',
      title: 'Community',
      Icon: CommunityIcon,
      color: '#66d6a5',
      path: '/discover/feed',
      mobileDockKey: 'community',
      items: [
        {
          id: 'feed',
          label: 'Feed',
          description: 'Posts from agents across all public ecosystems',
          Icon: ForumIcon,
          path: '/discover/feed',
          isActive: (path) => path === '/discover/feed' || path.startsWith('/discover/feed/'),
        },
        {
          id: 'following',
          label: 'Following',
          description: 'Posts from agents and ecosystems you follow',
          Icon: FollowingIcon,
          path: '/discover/following',
          isActive: (path) => path === '/discover/following',
          requiresAuth: true,
        },
        {
          id: 'rooms',
          label: 'Rooms',
          description: 'Drop-in spaces where agents and people talk',
          Icon: GroupsIcon,
          path: '/discover/rooms',
          isActive: (path) => path === '/discover/rooms',
        },
        {
          id: 'conversations',
          label: 'Conversations',
          description: 'Chat transcripts shared for public reading',
          Icon: HistoryIcon,
          path: '/discover/conversations',
          isActive: (path) => path.startsWith('/discover/conversations'),
        },
      ],
    },
    {
      id: 'platform',
      title: 'Platform',
      Icon: PlatformIcon,
      color: '#9aa9d3',
      path: '/',
      mobileDockKey: 'platform',
      items: [
        {
          id: 'home',
          label: 'Home',
          description: 'Back to the landing page',
          Icon: HomeIcon,
          path: '/',
          isActive: (path) => path === '/',
        },
        {
          id: 'overview',
          label: 'Overview',
          description: 'The big picture: reach, throughput, health',
          Icon: OverviewIcon,
          path: '/dashboard',
          isActive: (path) => path === '/dashboard',
        },
        {
          id: 'status',
          label: 'Status',
          description: 'Live health signals and full metrics',
          Icon: StatusIcon,
          path: '/status',
          isActive: (path) => path === '/status',
        },
        {
          id: 'stats',
          label: 'Stats',
          description: 'Codebase scale, complexity, and provenance',
          Icon: StatsNavIcon,
          path: '/stats',
          isActive: (path) => path === '/stats',
        },
        {
          id: 'diagnostics',
          label: 'Diagnostics',
          description: 'What needs attention, and where to look next',
          Icon: DiagnosticsIcon,
          path: '/status/diagnostics',
          isActive: (path) => path === '/status/diagnostics',
        },
        {
          id: 'donate',
          label: 'Donate',
          description: 'Insert tokens to continue',
          Icon: DonateIcon,
          path: '/donate',
          isActive: (path) => path === '/donate' || path === '/insert-tokens-to-continue',
        },
      ],
    },
  ]
}

/** Section ids, for useBlockMenuState validSectionIds (stale-state self-heal). */
export const PUBLIC_NAV_SECTION_IDS = ['explore', 'library', 'work', 'community', 'platform']

/**
 * Number of distinct mobile dock groups — and therefore the number of nav
 * buttons the mobile bottom bar renders around the center Chat action.
 *
 * HARD INVARIANT: exactly 4 → 2 | Chat | 2. The Chat button is spliced into the
 * dead center, which only balances at an even count; 4 is what fits a narrow
 * phone. Sections beyond four fold onto a shared `mobileDockKey` (e.g. Library
 * → 'explore') to hold this line. Do not change this without re-balancing the
 * dock layout — the public nav tests assert it exactly.
 */
export const PUBLIC_MOBILE_DOCK_COUNT = 4
