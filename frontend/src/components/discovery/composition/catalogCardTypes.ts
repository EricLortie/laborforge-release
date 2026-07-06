/**
 * Shared composition outputs for discovery catalogue cards.
 * Entity-specific composers extend or embed these shapes.
 */

import type { EntityFlags } from '../../common'
import type { StatItem } from '../shared'
import type { DiscoveryStatusTone } from '../shell'
import type { DiscoveryCardComposeContext } from './types'

export type CatalogCardNavigation =
  | { mode: 'link'; to: string; ariaLabel: string }
  | { mode: 'click' }

export type CatalogCardActionKind =
  | 'primary'
  | 'secondary'
  | 'chat'
  | 'follow'
  | 'explore'
  | 'read'
  | 'view'

export interface CatalogCardAction {
  kind: CatalogCardActionKind
  label: string
  /** Passed to GameButton agentId when set */
  agentId?: string
  agentAction?: string
  disabled?: boolean
}

export interface CatalogCardSection {
  key: string
  visible: boolean
  /** When true and `visible` is false, grid mode shows a muted placeholder panel */
  placeholderInGrid?: boolean
  emptyLabel?: string
}

export interface CatalogCardCompositionBase {
  navigation: CatalogCardNavigation
  cardFlags: EntityFlags
  sections: CatalogCardSection[]
  statusLine?: { text: string; tone: DiscoveryStatusTone } | null
  signalLine?: string | null
  headerStats?: StatItem[]
  bodyStats?: StatItem[]
  showEngagementFooter?: boolean
  actions?: CatalogCardAction[]
}

export interface CatalogCardComposeContext extends DiscoveryCardComposeContext {
  premium?: boolean
}
