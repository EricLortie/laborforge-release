import React from 'react'
import { Box, type SxProps, type Theme } from '@mui/material'
import { DiscoveryPageHeader, type BreadcrumbItem } from '../common/DiscoveryPageHeader'
import { useOptionalEcosystem } from '../EcosystemProvider'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'



export interface AuthenticatedEditorPageProps {
  title: string
  description?: string
  breadcrumbs?: BreadcrumbItem[]
  actions?: React.ReactNode
  children: React.ReactNode
  sx?: SxProps<Theme>
  /**
   * Opt out of automatic document-title setting. Pages that need a richer
   * or differently-scoped tab title should disable this and call
   * `useDocumentTitle` themselves. Defaults to false — the editor shell
   * sets `<title> · <ecosystem> | LaborForge` per the audit-r2 pattern.
   */
  disableDocumentTitle?: boolean
}

export function AuthenticatedEditorPage({
  title,
  description,
  breadcrumbs,
  actions,
  children,
  sx,
  disableDocumentTitle = false,
}: AuthenticatedEditorPageProps) {
  // Per-route document title. Falls back gracefully when there's no
  // ecosystem context (rare — typically called inside `/ecosystem/:slug/...`
  // routes — but the optional hook keeps the shell safe outside of one).
  // Round-3 audit found every consumer (AgentEditPage, etc.) left the tab
  // at whatever the previous owner set, commonly "LaborForge UI".
  const eco = useOptionalEcosystem()
  useDocumentTitle(disableDocumentTitle ? null : title, { scope: eco?.name })

  return (
    <Box
      sx={{
        p: 3,
        ...sx,
      }}
      data-game-component="authenticated-editor-page"
    >
      <DiscoveryPageHeader
        title={title}
        description={description}
        breadcrumbs={breadcrumbs}
        actions={actions}
        size="md"
        dataAttributes={{
          'agent-section': 'authenticated-editor-header',
        }}
      />
      <Box sx={{ display: 'grid', gap: 3 }}>{children}</Box>
    </Box>
  )
}

export default AuthenticatedEditorPage
