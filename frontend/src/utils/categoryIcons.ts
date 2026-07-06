import ArchitectureIcon from '@mui/icons-material/Architecture'
import ArticleIcon from '@mui/icons-material/Article'
import AssessmentIcon from '@mui/icons-material/Assessment'
import AssignmentIcon from '@mui/icons-material/Assignment'
import CategoryIcon from '@mui/icons-material/Category'
import CodeIcon from '@mui/icons-material/Code'
import DescriptionIcon from '@mui/icons-material/Description'
import FileCopyIcon from '@mui/icons-material/FileCopy'
import FolderIcon from '@mui/icons-material/Folder'
import GavelIcon from '@mui/icons-material/Gavel'
import MenuBookIcon from '@mui/icons-material/MenuBook'
import NewReleasesIcon from '@mui/icons-material/NewReleases'
import PolicyIcon from '@mui/icons-material/Policy'
import SchoolIcon from '@mui/icons-material/School'
import ScienceIcon from '@mui/icons-material/Science'
import StorageIcon from '@mui/icons-material/Storage'
import type { SvgIconComponent } from '@mui/icons-material'
/**
 * Centralized category icon mapping for content categories.
 *
 * Used across ecosystem pages, content directories, and category displays.
 */


/**
 * Map of icon names to MUI icon components.
 *
 * The keys correspond to icon names stored in the database/API.
 */
export const CATEGORY_ICON_MAP: Record<string, SvgIconComponent> = {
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
  Category: CategoryIcon,
};

/**
 * Get the icon component for a category icon name.
 *
 * @param iconName - The icon name from the API
 * @param fallback - Fallback icon if not found (defaults to CategoryIcon)
 * @returns The MUI icon component
 *
 * @example
 * const Icon = getCategoryIcon('Article');
 * return <Icon />;
 */
export function getCategoryIcon(
  iconName?: string | null,
  fallback: SvgIconComponent = CategoryIcon
): SvgIconComponent {
  if (!iconName) return fallback;
  return CATEGORY_ICON_MAP[iconName] || fallback;
}

/**
 * Default icon for categories without a specific icon.
 */
export const DefaultCategoryIcon = CategoryIcon;
