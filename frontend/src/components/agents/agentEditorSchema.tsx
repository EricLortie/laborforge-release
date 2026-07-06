import React from 'react'
import BuildIcon from '@mui/icons-material/Build'
import HubIcon from '@mui/icons-material/Hub'
import PaletteIcon from '@mui/icons-material/Palette'
import PersonIcon from '@mui/icons-material/Person'
import PsychologyIcon from '@mui/icons-material/Psychology'
import SecurityIcon from '@mui/icons-material/Security'
import WorkIcon from '@mui/icons-material/Work'

import type { EditorContext, EditorSchema } from '../authenticated'
import type { GameFieldDefinition } from '../game/GameField'
import type { AgentFormValues } from '../../utils/agents'
import type { AgentRead } from '../../types'

import { AccessPolicyTab } from './tabs/AccessPolicyTab'
import IntegrationsTab from './tabs/IntegrationsTab'
import JobsTab from './tabs/JobsTab'
import ModelsTab from './tabs/ModelsTab'
import ToolsTab from './tabs/ToolsTab'
import UserExperienceTab from './tabs/UserExperienceTab'

/**
 * The agent editor as data — the first consumer of the schema-driven
 * authenticated editor framework (see
 * docs/architecture/AUTHENTICATED_EDITOR_FRAMEWORK.md).
 *
 * - Identity is declarative (GameFieldDefinition → GameForm), so it's GameTheme
 *   and agent-navigable for free.
 * - The rich sub-editors (Models/Jobs/Tools/UX/Integrations/Access Policy) plug
 *   in unchanged via the section `render` escape hatch, to be GameTheme-migrated
 *   individually later.
 * - Reflex Instincts hide everything but Identity via `visibleWhen` — that's the
 *   instinct-aware view as configuration, and hidden sections are never
 *   validated, so an Instinct (no model, no tools) saves cleanly.
 */

type Ctx = EditorContext<AgentRead>

const isInstinct = (ctx: Ctx): boolean => ctx.variant === 'instinct'
const isStandard = (ctx: Ctx): boolean => !isInstinct(ctx)
const isEditingStandard = (ctx: Ctx): boolean => ctx.mode === 'edit' && isStandard(ctx)

const identityFields: GameFieldDefinition[] = [
  {
    name: 'name',
    label: 'Name',
    fieldType: 'text',
    required: true,
    description: 'Display name — also drives @mention and slug.',
  },
  {
    name: 'email',
    label: 'Email',
    fieldType: 'text',
    description: "Agent's email for correspondence (optional).",
  },
  {
    name: 'persona',
    label: 'Persona',
    fieldType: 'textarea',
    description: 'Identity in 1–3 sentences.',
  },
  {
    name: 'system_prompt',
    label: 'Instructions',
    fieldType: 'textarea',
    description:
      'Role, approach, output, constraints. For an Instinct this is the output contract.',
  },
]

export function buildAgentEditorSchema(): EditorSchema<AgentFormValues, AgentRead> {
  return {
    sections: [
      {
        id: 'identity',
        label: 'Identity',
        icon: <PersonIcon />,
        description: 'Who this agent is.',
        fields: identityFields,
      },
      {
        id: 'models',
        label: 'Models',
        icon: <PsychologyIcon />,
        description: 'Provider and model selection.',
        visibleWhen: isStandard,
        render: ({ values, setValues, errors }) => (
          <ModelsTab
            formData={values}
            onChange={setValues}
            hasError={Boolean(errors.model || errors.provider)}
          />
        ),
      },
      {
        id: 'jobs',
        label: 'Jobs',
        icon: <WorkIcon />,
        description: 'Job stack — the work this agent holds.',
        visibleWhen: isStandard,
        render: ({ values, setValues }) => (
          <JobsTab formData={values} onChange={setValues} />
        ),
      },
      {
        id: 'tools',
        label: 'Tools',
        icon: <BuildIcon />,
        description: 'Direct tool grants and limits.',
        visibleWhen: isStandard,
        render: ({ values, setValues, errors }) => (
          <ToolsTab
            formData={values}
            onChange={setValues}
            hasError={Boolean(errors.tools)}
          />
        ),
      },
      {
        id: 'ux',
        label: 'User Experience',
        icon: <PaletteIcon />,
        description: 'Voice, avatar, and presentation.',
        visibleWhen: isStandard,
        render: ({ values, setValues }) => (
          <UserExperienceTab formData={values} onChange={setValues} />
        ),
      },
      {
        id: 'integrations',
        label: 'Integrations',
        icon: <HubIcon />,
        description: 'External account bindings.',
        visibleWhen: isEditingStandard,
        render: ({ ctx, values }) =>
          ctx.entity ? (
            <IntegrationsTab
              agentId={ctx.entity.id}
              agentName={values.name || ctx.entity.name}
            />
          ) : null,
      },
      {
        id: 'access',
        label: 'Access Policy',
        icon: <SecurityIcon />,
        description: 'Who can discover, view, and interact with this agent.',
        visibleWhen: isEditingStandard,
        render: ({ ctx, values }) =>
          ctx.entity ? (
            <AccessPolicyTab
              agentId={ctx.entity.id}
              agentName={values.name || ctx.entity.name}
            />
          ) : null,
      },
    ],
  }
}

export default buildAgentEditorSchema
