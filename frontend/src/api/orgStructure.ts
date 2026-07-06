import type {
  DelegationCreateRequest,
  OrgChart,
  OrgCoverageReport,
  OrgDelegation,
  OrgDelegationWithDetails,
  OrgRole,
  OrgRoleAssignment,
  OrgRoleInstall,
  OrgRoleScope,
  OrgRoleWithAssignments,
  OrgRoutingRule,
  PublicOrgStructureResponse,
  RoleCategory,
  RoutingRequest,
  RoutingResult,
  RoutingRuleCreateRequest,
  RoutingRuleUpdateRequest,
  Team,
  TeamCreateRequest,
  TeamHierarchy,
  TeamMember,
  TeamMembershipCreateRequest,
  TeamMembershipUpdateRequest,
  TeamUpdateRequest,
  TeamWithMembers,
  TemporalLayer,
  WorkChart,
} from '../types/orgStructure'
import { api } from './index'
/**
 * Organizational Structure API Functions
 *
 * API client functions for interacting with the org structure system.
 * Supports both authenticated and public endpoints.
 *
 * @module api/orgStructure
 */

const ecosystemHeaders = (ecosystemId?: number) => (
  ecosystemId ? { headers: { 'X-Ecosystem-ID': ecosystemId.toString() } } : undefined
)



// ============================================================================
// Role Endpoints
// ============================================================================

export interface ListRolesParams {
  scope?: OrgRoleScope
  temporal_layer?: TemporalLayer
  category?: RoleCategory
  is_system?: boolean
  is_active?: boolean
  limit?: number
  skip?: number
}

/**
 * List organizational roles
 *
 * @param params - Filter and pagination parameters
 * @returns List of roles
 */
export async function getOrgRoles(params?: ListRolesParams): Promise<OrgRole[]> {
  const response = await api.get('/api/org/roles', { params })
  return response.data
}

/**
 * Get a single role by slug
 *
 * @param slug - Role slug
 * @returns Role details
 */
export async function getOrgRole(slug: string): Promise<OrgRole> {
  const response = await api.get(`/api/org/roles/${slug}`)
  return response.data
}

/**
 * Get agents assigned to a role
 *
 * @param roleSlug - Role slug
 * @param includeBackups - Whether to include backup agents
 * @returns List of assignments with agent details
 */
export async function getOrgRoleAgents(
  roleSlug: string,
  includeBackups: boolean = true
): Promise<OrgRoleAssignment[]> {
  const response = await api.get(`/api/org/roles/${roleSlug}/agents`, {
    params: { include_backups: includeBackups },
  })
  return response.data
}

// ============================================================================
// Public/Ecosystem Endpoints
// ============================================================================

/**
 * Get roles with assignments for an ecosystem (public view)
 *
 * This fetches roles installed in the ecosystem along with their assignments,
 * suitable for displaying in the public ecosystem page.
 *
 * @param ecosystemSlug - Ecosystem slug
 * @returns Roles with their assignments
 */
export async function getEcosystemOrgRoles(
  ecosystemSlug: string
): Promise<PublicOrgStructureResponse> {
  try {
    const response = await api.get(`/api/public/ecosystems/${ecosystemSlug}/organization`)
    return response.data
  } catch (error: any) {
    if (error.response?.status === 404) {
      return {
        ecosystem_slug: ecosystemSlug,
        ecosystem_id: 0,
        roles: [],
        stats: {
          total_roles: 0,
          filled_count: 0,
          covered_count: 0,
          understaffed_count: 0,
          vacant_count: 0,
          coverage_percentage: 0,
          fill_percentage: 0,
        },
        timestamp: new Date().toISOString(),
      }
    }
    throw error
  }
}

/**
 * Get org coverage report for an ecosystem
 *
 * @param ecosystemSlug - Ecosystem slug
 * @returns Coverage report
 */
export async function getEcosystemOrgCoverage(
  ecosystemSlug: string
): Promise<OrgCoverageReport> {
  const response = await api.get(`/api/public/ecosystems/${ecosystemSlug}/organization/coverage`)
  return response.data
}

/**
 * Get org chart for an ecosystem
 *
 * @param ecosystemSlug - Ecosystem slug
 * @param format - Chart format (tree, flat, graph)
 * @returns Org chart structure
 */
export async function getEcosystemOrgChart(
  ecosystemSlug: string,
  format: 'tree' | 'flat' | 'graph' = 'tree'
): Promise<OrgChart> {
  const response = await api.get('/api/org/chart', {
    params: { ecosystem_slug: ecosystemSlug, format },
  })
  return response.data
}

/**
 * Get work chart for an ecosystem
 *
 * @param ecosystemSlug - Ecosystem slug
 * @param timeWindow - Time window (day, week, month)
 * @returns Work chart data
 */
export async function getEcosystemWorkChart(
  ecosystemSlug: string,
  timeWindow: 'day' | 'week' | 'month' = 'week'
): Promise<WorkChart> {
  const response = await api.get('/api/org/work-chart', {
    params: { ecosystem_slug: ecosystemSlug, time_window: timeWindow },
  })
  return response.data
}

// ============================================================================
// Routing Endpoints
// ============================================================================

/**
 * Get routing rules
 *
 * @param ecosystemSlug - Optional ecosystem slug to filter rules
 * @returns List of routing rules
 */
export async function getOrgRoutingRules(ecosystemSlug?: string): Promise<OrgRoutingRule[]> {
  const response = await api.get('/api/org/routing/rules', {
    params: ecosystemSlug ? { ecosystem_slug: ecosystemSlug } : undefined,
  })
  return response.data
}

/**
 * Route an inquiry to the appropriate agent
 *
 * @param request - Routing request with inquiry details
 * @returns Routing result with target agent and role
 */
export async function routeInquiry(request: RoutingRequest): Promise<RoutingResult> {
  const response = await api.post('/api/org/route', request)
  return response.data
}

// ============================================================================
// Delegation Endpoints
// ============================================================================

/**
 * Create a delegation to a role
 *
 * @param request - Delegation request
 * @returns Created delegation
 */
export async function createDelegation(request: DelegationCreateRequest): Promise<OrgDelegation> {
  const response = await api.post('/api/org/delegate', request)
  return response.data
}

/**
 * Get delegations (sent or received)
 *
 * @param direction - 'from' for delegations I made, 'to' for delegations to me
 * @param status - Filter by status
 * @returns List of delegations
 */
export async function getDelegations(
  direction: 'from' | 'to' = 'from',
  status?: string
): Promise<OrgDelegation[]> {
  const response = await api.get('/api/org/delegations', {
    params: { direction, status },
  })
  return response.data
}

/**
 * Complete a delegation
 *
 * @param delegationId - Delegation ID
 * @param notes - Completion notes
 * @returns Updated delegation
 */
export async function completeDelegation(
  delegationId: number,
  notes?: string
): Promise<OrgDelegation> {
  const response = await api.post(`/api/org/delegations/${delegationId}/complete`, {
    notes,
  })
  return response.data
}

// ============================================================================
// Role Install/Assignment Management (Admin)
// ============================================================================

/**
 * Install a role in an ecosystem
 *
 * @param roleSlug - Role slug
 * @param ecosystemId - Ecosystem ID
 * @param overrides - Optional config overrides
 * @returns Created install
 */
export async function installRole(
  roleSlug: string,
  ecosystemId: number,
  overrides?: Record<string, any>
): Promise<OrgRoleInstall> {
  const response = await api.post('/api/org/installs', {
    role_slug: roleSlug,
    ecosystem_id: ecosystemId,
    config_overrides: overrides,
  })
  return response.data
}

/**
 * Assign an agent to a role
 *
 * @param agentId - Agent ID
 * @param roleInstallId - Role install ID
 * @param assignmentType - Type of assignment
 * @param priority - Priority (higher = preferred)
 * @returns Created assignment
 */
export async function assignAgentToRole(
  agentId: number,
  roleInstallId: number,
  assignmentType: 'primary' | 'backup' | 'delegate' | 'trainee' = 'primary',
  priority: number = 0
): Promise<OrgRoleAssignment> {
  const response = await api.post('/api/org/assignments', {
    agent_id: agentId,
    role_install_id: roleInstallId,
    assignment_type: assignmentType,
    priority,
  })
  return response.data
}

/**
 * Remove an agent's role assignment
 *
 * @param assignmentId - Assignment ID
 */
export async function removeAssignment(assignmentId: number): Promise<void> {
  await api.delete(`/api/org/assignments/${assignmentId}`)
}

// ============================================================================
// React Query Keys
// ============================================================================

// ============================================================================
// Team Endpoints
// ============================================================================

export interface ListTeamsParams {
  team_type?: 'team' | 'department' | 'all'
  parent_team_slug?: string
  include_inactive?: boolean
}

/**
 * List teams in the ecosystem
 */
export async function getTeams(params?: ListTeamsParams): Promise<Team[]> {
  const response = await api.get('/api/org/teams', { params })
  return response.data
}

/**
 * Get team hierarchy tree
 */
export async function getTeamHierarchy(ecosystemId?: number): Promise<TeamHierarchy> {
  const response = await api.get('/api/org/teams/tree', ecosystemHeaders(ecosystemId))
  return response.data
}

/**
 * Get a single team with members
 */
export async function getTeam(teamSlug: string, ecosystemId?: number): Promise<TeamWithMembers> {
  const response = await api.get(`/api/org/teams/${teamSlug}`, ecosystemHeaders(ecosystemId))
  return response.data
}

/**
 * Create a new team
 */
export async function createTeam(data: TeamCreateRequest, ecosystemId?: number): Promise<Team> {
  const response = await api.post('/api/org/teams', data, ecosystemHeaders(ecosystemId))
  return response.data
}

/**
 * Update a team
 */
export async function updateTeam(teamSlug: string, data: TeamUpdateRequest, ecosystemId?: number): Promise<Team> {
  const response = await api.put(`/api/org/teams/${teamSlug}`, data, ecosystemHeaders(ecosystemId))
  return response.data
}

/**
 * Delete a team
 */
export async function deleteTeam(teamSlug: string, ecosystemId?: number): Promise<void> {
  await api.delete(`/api/org/teams/${teamSlug}`, ecosystemHeaders(ecosystemId))
}

/**
 * Get team members
 */
export async function getTeamMembers(teamSlug: string): Promise<TeamMember[]> {
  const response = await api.get(`/api/org/teams/${teamSlug}/members`)
  return response.data
}

/**
 * Add a member to a team
 */
export async function addTeamMember(
  teamSlug: string,
  data: TeamMembershipCreateRequest,
  ecosystemId?: number
): Promise<TeamMember> {
  const response = await api.post(`/api/org/teams/${teamSlug}/members`, data, ecosystemHeaders(ecosystemId))
  return response.data
}

/**
 * Update a team membership
 */
export async function updateTeamMember(
  teamSlug: string,
  memberId: number,
  data: TeamMembershipUpdateRequest,
  ecosystemId?: number
): Promise<TeamMember> {
  const response = await api.put(`/api/org/teams/${teamSlug}/members/${memberId}`, data, ecosystemHeaders(ecosystemId))
  return response.data
}

/**
 * Remove a team member
 */
export async function removeTeamMember(teamSlug: string, memberId: number, ecosystemId?: number): Promise<void> {
  await api.delete(`/api/org/teams/${teamSlug}/members/${memberId}`, ecosystemHeaders(ecosystemId))
}

// ============================================================================
// Routing Rule Management Endpoints
// ============================================================================

/**
 * Create a routing rule
 */
export async function createRoutingRule(data: RoutingRuleCreateRequest): Promise<OrgRoutingRule> {
  const response = await api.post('/api/org/routing/rules', data)
  return response.data
}

/**
 * Update a routing rule
 */
export async function updateRoutingRule(
  ruleSlug: string,
  data: RoutingRuleUpdateRequest
): Promise<OrgRoutingRule> {
  const response = await api.put(`/api/org/routing/rules/${ruleSlug}`, data)
  return response.data
}

/**
 * Delete a routing rule
 */
export async function deleteRoutingRule(ruleSlug: string): Promise<void> {
  await api.delete(`/api/org/routing/rules/${ruleSlug}`)
}

// ============================================================================
// Delegation Management Endpoints
// ============================================================================

export interface ListDelegationsParams {
  direction?: 'from' | 'to' | 'all'
  status?: string
  limit?: number
  skip?: number
}

/**
 * Get all delegations with expanded details
 */
export async function getAllDelegations(
  params?: ListDelegationsParams
): Promise<OrgDelegationWithDetails[]> {
  const response = await api.get('/api/org/delegations', { params })
  return response.data
}

/**
 * Update a delegation status
 */
export async function updateDelegationStatus(
  delegationId: number,
  status: string,
  notes?: string
): Promise<OrgDelegation> {
  const response = await api.put(`/api/org/delegations/${delegationId}`, {
    status,
    notes,
  })
  return response.data
}

/**
 * Cancel a delegation
 */
export async function cancelDelegation(
  delegationId: number,
  reason?: string
): Promise<OrgDelegation> {
  const response = await api.post(`/api/org/delegations/${delegationId}/cancel`, {
    reason,
  })
  return response.data
}

// ============================================================================
// React Query Keys
// ============================================================================

export const orgStructureQueryKeys = {
  all: ['org-structure'] as const,
  roles: () => [...orgStructureQueryKeys.all, 'roles'] as const,
  role: (slug: string) => [...orgStructureQueryKeys.roles(), slug] as const,
  roleAgents: (slug: string) => [...orgStructureQueryKeys.role(slug), 'agents'] as const,
  ecosystemRoles: (ecosystemSlug: string) =>
    [...orgStructureQueryKeys.all, 'ecosystem', ecosystemSlug, 'roles'] as const,
  coverage: (ecosystemSlug: string) =>
    [...orgStructureQueryKeys.all, 'ecosystem', ecosystemSlug, 'coverage'] as const,
  chart: (ecosystemSlug: string) =>
    [...orgStructureQueryKeys.all, 'ecosystem', ecosystemSlug, 'chart'] as const,
  workChart: (ecosystemSlug: string) =>
    [...orgStructureQueryKeys.all, 'ecosystem', ecosystemSlug, 'work-chart'] as const,
  routingRules: (ecosystemSlug?: string) =>
    [...orgStructureQueryKeys.all, 'routing-rules', ecosystemSlug] as const,
  delegations: (direction: 'from' | 'to') =>
    [...orgStructureQueryKeys.all, 'delegations', direction] as const,
  // Team keys
  teams: () => [...orgStructureQueryKeys.all, 'teams'] as const,
  teamHierarchy: (ecosystemId?: number) => [...orgStructureQueryKeys.teams(), 'hierarchy', ecosystemId] as const,
  team: (slug: string, ecosystemId?: number) => [...orgStructureQueryKeys.teams(), slug, ecosystemId] as const,
  teamMembers: (slug: string) => [...orgStructureQueryKeys.team(slug), 'members'] as const,
  // Delegation keys (extended)
  allDelegations: (params?: ListDelegationsParams) =>
    [...orgStructureQueryKeys.all, 'all-delegations', params] as const,
}
