/**
 * Release stage — the platform's product-maturity label, surfaced in the UI as
 * a "Beta" tag over the LaborForge wordmark and small badges where appropriate.
 *
 * This is the SINGLE place the platform flips when LaborForge leaves beta: set
 * RELEASE_STAGE to 'ga' (or '') and every badge disappears. Kept in lockstep
 * with the Console's Go const `appservice.ReleaseStage`. See docs/RELEASE_STAGE.md.
 */

export type ReleaseStage = 'beta' | 'ga'

export const RELEASE_STAGE: ReleaseStage = 'beta'

/** True while the platform is pre-GA — gates every Beta visual. */
export const IS_BETA = RELEASE_STAGE === 'beta'

/** The human label shown on tags/badges. */
export const RELEASE_LABEL = 'Beta'
