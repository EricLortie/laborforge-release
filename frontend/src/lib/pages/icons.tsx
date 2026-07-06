/**
 * Icon-name registry for page compositions.
 *
 * A composition that ships through the seed / an API is pure JSON, so it can't
 * carry React nodes. Icons are referenced by a stable string name and resolved
 * to a GameTheme-friendly MUI icon here. `IconRef` (see `types.ts`) stays a
 * union of `ReactNode | string`, so a code-authored composition may still pass a
 * node directly — `resolveIcon` handles both.
 *
 * Adding an icon: register the name here. Keep names semantic (what the icon
 * means on the page), not the MUI component name, so seeds/agents reference
 * intent. This is the page-level analogue of the shortcode registry's
 * shape-only catalog.
 */

import React from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome'
import ToolIcon from '@mui/icons-material/Build'
import ChatIcon from '@mui/icons-material/Chat'
import CodeIcon from '@mui/icons-material/Code'
import ContentIcon from '@mui/icons-material/Description'
import ExploreIcon from '@mui/icons-material/Explore'
import ForumIcon from '@mui/icons-material/Forum'
import GroupsIcon from '@mui/icons-material/Groups'
import HealingIcon from '@mui/icons-material/Healing'
import HistoryIcon from '@mui/icons-material/History'
import HubIcon from '@mui/icons-material/Hub'
import LanIcon from '@mui/icons-material/Lan'
import MemoryIcon from '@mui/icons-material/Memory'
import PsychologyIcon from '@mui/icons-material/Psychology'
import PublicIcon from '@mui/icons-material/Public'
import RocketIcon from '@mui/icons-material/Rocket'
import SettingsIcon from '@mui/icons-material/Settings'
import AgentIcon from '@mui/icons-material/SmartToy'
import WorkIcon from '@mui/icons-material/Work'
import type { SvgIconProps } from '@mui/material'

import type { IconRef } from './types'

type IconComponent = React.ComponentType<SvgIconProps>

/** Stable semantic name → MUI icon component. */
export const ICON_REGISTRY: Record<string, IconComponent> = {
  explore: ExploreIcon,
  rocket: RocketIcon,
  chat: ChatIcon,
  agent: AgentIcon,
  hub: HubIcon,
  sparkle: AutoAwesomeIcon,
  workflow: WorkflowIcon,
  groups: GroupsIcon,
  forum: ForumIcon,
  psychology: PsychologyIcon,
  work: WorkIcon,
  tool: ToolIcon,
  content: ContentIcon,
  code: CodeIcon,
  settings: SettingsIcon,
  memory: MemoryIcon,
  public: PublicIcon,
  healing: HealingIcon,
  federation: LanIcon,
  history: HistoryIcon,
}

export const KNOWN_ICON_NAMES: ReadonlySet<string> = new Set(Object.keys(ICON_REGISTRY))

/**
 * Resolve an `IconRef` to a renderable node.
 *
 * - string → looked up in the registry and rendered with `sx` (so the caller
 *   controls contextual sizing). Unknown names render nothing (fail soft).
 * - React node → returned as-is (code-authored compositions; size already baked
 *   into the node, so `sx` is ignored).
 * - undefined → null.
 */
export function resolveIcon(ref: IconRef | undefined, sx?: SvgIconProps['sx']): React.ReactNode {
  if (ref == null) return null
  if (typeof ref === 'string') {
    const Comp = ICON_REGISTRY[ref]
    return Comp ? <Comp sx={sx} /> : null
  }
  return ref
}
