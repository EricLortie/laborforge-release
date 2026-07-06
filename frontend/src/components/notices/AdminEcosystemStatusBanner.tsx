import React from 'react'
import RefreshIcon from '@mui/icons-material/Refresh'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  AlertTitle,
  Box,
  Button,
  Stack,
  useTheme
} from '@mui/material'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { useSession } from '../SessionManager'
/**
 * AdminEcosystemStatusBanner Component
 *
 * Displays a warning banner to superusers when the admin ecosystem is inactive.
 * This typically happens when degradation thresholds are crossed during startup
 * or when there are system-wide issues.
 *
 * The banner provides context about the issue and action buttons to re-enable
 * the admin ecosystem.
 */



// Admin ecosystem ID constant
const ADMIN_ECOSYSTEM_ID = 1

interface EcosystemStatus {
  id: number
  name: string
  slug: string
  is_active: boolean
}

interface EcosystemListResponse {
  results?: EcosystemStatus[]
}

/**
 * Banner that shows when the admin ecosystem is inactive.
 * Only visible to superusers.
 */
export const AdminEcosystemStatusBanner: React.FC = () => {
  const theme = useTheme()
  const { user, isAuthenticated } = useSession()
  const queryClient = useQueryClient()

  // Only fetch for authenticated superusers
  const shouldFetch = isAuthenticated && user?.is_superuser

  const { data: ecosystemStatus, isLoading, refetch } = useQuery<EcosystemStatus | null>({
    queryKey: ['admin-ecosystem-status'],
    queryFn: async () => {
      try {
        // Use the ecosystems list endpoint which returns is_active for superusers
        const response = await api.get<EcosystemStatus[] | EcosystemListResponse>('/api/ecosystems', {
          headers: {
            'X-Ecosystem-ID': ADMIN_ECOSYSTEM_ID.toString()
          }
        })
        const ecosystems = Array.isArray(response.data)
          ? response.data
          : (response.data?.results || [])
        // Find the admin ecosystem
        const adminEco = ecosystems.find(e => e.id === ADMIN_ECOSYSTEM_ID || e.slug === 'admin')
        return adminEco || null
      } catch (error) {
        console.error('Failed to fetch admin ecosystem status:', error)
        return null
      }
    },
    enabled: shouldFetch,
    refetchInterval: 30000, // Check every 30 seconds
    staleTime: 10000,
  })

  // Don't render if:
  // - Not a superuser
  // - Still loading
  // - No ecosystem data
  // - Admin ecosystem is active
  if (!shouldFetch || isLoading || !ecosystemStatus || ecosystemStatus.is_active !== false) {
    return null
  }

  const handleReEnable = async () => {
    try {
      // Call the API to re-enable the admin ecosystem
      await api.patch(`/api/ecosystems/${ADMIN_ECOSYSTEM_ID}`, {
        is_active: true
      }, {
        headers: {
          'X-Ecosystem-ID': ADMIN_ECOSYSTEM_ID.toString()
        }
      })
      // Refetch the status
      await refetch()
      // Invalidate ecosystem queries
      queryClient.invalidateQueries({ queryKey: ['ecosystems'] })
    } catch (error) {
      console.error('Failed to re-enable admin ecosystem:', error)
    }
  }

  const handleRefresh = () => {
    refetch()
  }

  return (
    <Box
      sx={{
        position: 'sticky',
        top: 0,
        zIndex: theme.zIndex.drawer - 1,
        width: '100%',
      }}
    >
      <Alert
        severity="error"
        icon={<WarningIcon />}
        sx={{
          borderRadius: 0,
          bgcolor: 'error.dark',
          color: 'error.contrastText',
          '& .MuiAlert-icon': {
            color: 'error.contrastText'
          },
          '& .MuiAlert-message': {
            width: '100%',
            py: 1
          }
        }}
      >
        <AlertTitle sx={{ fontWeight: 700, mb: 0.5 }}>
          Admin Ecosystem Inactive
        </AlertTitle>
        <Box>
          The admin ecosystem has been disabled, likely due to degradation threshold violations
          during system startup. This may cause administrative features to be unavailable.
          If this occurred after a reset/seed operation, the system may need time to stabilize.
        </Box>
        <Stack direction="row" spacing={1} sx={{ mt: 1.5 }}>
          <Button
            variant="contained"
            size="small"
            onClick={handleReEnable}
            sx={{
              bgcolor: 'common.white',
              color: 'error.dark',
              '&:hover': {
                bgcolor: 'grey.100'
              }
            }}
          >
            Re-enable Admin Ecosystem
          </Button>
          <Button
            variant="outlined"
            size="small"
            color="inherit"
            startIcon={<RefreshIcon />}
            onClick={handleRefresh}
          >
            Refresh Status
          </Button>
        </Stack>
      </Alert>
    </Box>
  )
}

export default AdminEcosystemStatusBanner
