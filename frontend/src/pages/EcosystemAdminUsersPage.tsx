import React, { useEffect, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { getEcosystemUsers } from '../api'
import { useEcosystem } from '../components/EcosystemProvider'

// TEMP minimal rebuild — bisecting the blank-render. Will be replaced with the
// full SchemaList version once we confirm the component mounts.
export default function EcosystemAdminUsersPage() {
  const { id: ecosystemId, name } = useEcosystem()
  const [count, setCount] = useState<number | null>(null)

  useEffect(() => {
    getEcosystemUsers(ecosystemId)
      .then((r) => setCount((r.data || []).length))
      .catch(() => setCount(-1))
  }, [ecosystemId])

  return (
    <Box sx={{ p: 3 }} data-test="users-rebuilt">
      <Typography
        variant="h4"
        sx={{ color: 'var(--game-text-primary)', fontFamily: 'var(--game-font-heading)' }}
      >
        Users in {name} (REBUILD MARKER)
      </Typography>
      <Typography sx={{ mt: 2, color: 'var(--game-text-muted)' }}>
        {count === null ? 'Loading…' : count === -1 ? 'Failed to load' : `${count} members`}
      </Typography>
    </Box>
  )
}
