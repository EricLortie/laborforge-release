import React, { useMemo, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import DownIcon from '@mui/icons-material/ArrowDownward'
import UpIcon from '@mui/icons-material/ArrowUpward'
import DeleteIcon from '@mui/icons-material/Delete'
import InstallIcon from '@mui/icons-material/Download'
import {
  Alert,
  Box,
  Button,
  Divider,
  Drawer,
  IconButton,
  List,
  ListItem,
  ListItemText,
  Paper,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getJobsCatalog, installEcosystemJobRelease, listEcosystemJobInstalls } from '../../../api'
import type { JobInstallRead, JobTemplateRead } from '../../../types/jobs'
import type { AgentFormValues } from '../../../utils/agents'
import { useEcosystem } from '../../EcosystemProvider'
import { GameChip } from '../../game'

interface JobsTabProps {
  formData: AgentFormValues
  onChange: (updates: Partial<AgentFormValues>) => void
}

export default function JobsTab({ formData, onChange }: JobsTabProps) {
  const { slug: ecosystemSlug } = useEcosystem()
  const qc = useQueryClient()
  const [drawerOpen, setDrawerOpen] = useState(false)

  const installsQuery = useQuery({
    queryKey: ['ecosystem-job-installs', ecosystemSlug],
    queryFn: () => listEcosystemJobInstalls(ecosystemSlug).then((r) => r.data),
    enabled: !!ecosystemSlug,
  })

  const catalogQuery = useQuery({
    queryKey: ['jobs-catalog'],
    queryFn: () => getJobsCatalog().then((r) => r.data),
    enabled: !!ecosystemSlug,
  })

  const installsById = useMemo(() => {
    const installs = installsQuery.data || []
    const map = new Map<number, JobInstallRead>()
    installs.forEach((i) => map.set(i.id, i))
    return map
  }, [installsQuery.data])

  const installByTemplateId = useMemo(() => {
    const installs = installsQuery.data || []
    const map = new Map<number, JobInstallRead>()
    installs.forEach((i) => map.set(i.template.id, i))
    return map
  }, [installsQuery.data])

  const jobAssignments = useMemo(() => {
    const raw = formData.jobAssignments || []
    return [...raw].sort((a, b) => (a.stack_order || 0) - (b.stack_order || 0))
  }, [formData.jobAssignments])

  const assignedInstallIds = useMemo(() => new Set(jobAssignments.map((a) => a.job_install_id)), [jobAssignments])

  const setAssignments = (next: Array<{ job_install_id: number; stack_order: number; assignment_overrides?: Record<string, any> }>) => {
    // Normalize stack_order to list order
    const normalized = next.map((a, idx) => ({
      ...a,
      stack_order: idx,
    }))
    onChange({ jobAssignments: normalized })
  }

  const installMutation = useMutation({
    mutationFn: async (templateId: number) =>
      installEcosystemJobRelease(ecosystemSlug, { template_id: templateId }).then((r) => r.data),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['ecosystem-job-installs', ecosystemSlug] })
      await qc.invalidateQueries({ queryKey: ['jobs-catalog'] })
    },
  })

  const handleMove = (idx: number, delta: -1 | 1) => {
    const next = [...jobAssignments]
    const target = idx + delta
    if (target < 0 || target >= next.length) return
    const tmp = next[idx]
    next[idx] = next[target]
    next[target] = tmp
    setAssignments(next)
  }

  const handleRemove = (idx: number) => {
    const next = jobAssignments.filter((_, i) => i !== idx)
    setAssignments(next)
  }

  const handleAddInstallId = (jobInstallId: number) => {
    if (assignedInstallIds.has(jobInstallId)) return
    const next = [...jobAssignments, { job_install_id: jobInstallId, stack_order: jobAssignments.length }]
    setAssignments(next)
  }

  const handleAddFromCatalog = async (job: JobTemplateRead) => {
    const existingInstall = installByTemplateId.get(job.id)
    if (existingInstall) {
      handleAddInstallId(existingInstall.id)
      setDrawerOpen(false)
      return
    }

    const created = await installMutation.mutateAsync(job.id)
    handleAddInstallId(created.id)
    setDrawerOpen(false)
  }

  return (
    <Box>
      <Paper variant="outlined" sx={{ p: 2, mb: 2 }}>
        <Typography variant="h6" sx={{ mb: 0.5 }}>
          Job Stack
        </Typography>
        <Typography variant="body2" color="text.secondary">
          Apply reusable capability stacks and tool policy to this agent.
        </Typography>
      </Paper>

      {jobAssignments.length === 0 ? (
        <Alert severity="info" sx={{ mb: 2 }}>
          No jobs assigned yet.
        </Alert>
      ) : (
        <Paper variant="outlined" sx={{ mb: 2 }}>
          <List dense>
            {jobAssignments.map((a, idx) => {
              const install = installsById.get(a.job_install_id)
              const title = install?.template?.display_name || `Job Install #${a.job_install_id}`
              const subtitle = install?.release?.version
                ? `${install.template.visibility} • ${install.template.assignability} • ${install.release.version}`
                : undefined

              return (
                <React.Fragment key={`${a.job_install_id}-${idx}`}>
                  <ListItem
                    secondaryAction={
                      <Box sx={{ display: 'flex', gap: 1, alignItems: 'center' }}>
                        {install?.status && (
                          <GameChip
                            label={install.status}
                            size="small"
                            color={install.status === 'installed' ? 'success' : 'default'}
                          />
                        )}
                        <IconButton size="small" onClick={() => handleMove(idx, -1)} disabled={idx === 0}>
                          <UpIcon fontSize="small" />
                        </IconButton>
                        <IconButton
                          size="small"
                          onClick={() => handleMove(idx, 1)}
                          disabled={idx === jobAssignments.length - 1}
                        >
                          <DownIcon fontSize="small" />
                        </IconButton>
                        <IconButton size="small" color="error" onClick={() => handleRemove(idx)}>
                          <DeleteIcon fontSize="small" />
                        </IconButton>
                      </Box>
                    }
                  >
                    <ListItemText
                      primary={title}
                      secondary={subtitle}
                    />
                  </ListItem>
                  {idx < jobAssignments.length - 1 && <Divider component="li" />}
                </React.Fragment>
              )
            })}
          </List>
        </Paper>
      )}

      <Button variant="contained" startIcon={<AddIcon />} onClick={() => setDrawerOpen(true)}>
        Add Job
      </Button>

      <Drawer
        anchor="bottom"
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        PaperProps={{ sx: { height: '90vh', borderTopLeftRadius: 16, borderTopRightRadius: 16, p: 2 } }}
      >
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
          <Typography variant="h6">Add a Job</Typography>
          <Button onClick={() => setDrawerOpen(false)}>Close</Button>
        </Box>

        {(installsQuery.isError || catalogQuery.isError) && (
          <Alert severity="error" sx={{ mb: 2 }}>
            Failed to load jobs catalog.
          </Alert>
        )}

        <Paper variant="outlined" sx={{ p: 1 }}>
          <List>
            {(catalogQuery.data || []).map((job) => {
              const installed = !!installByTemplateId.get(job.id) || job.installed
              const alreadyAssigned = installed
                ? assignedInstallIds.has(installByTemplateId.get(job.id)?.id || -1)
                : false

              return (
                <React.Fragment key={job.id}>
                  <ListItem
                    secondaryAction={
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        {installed && <GameChip label="Installed" size="small" color="success" />}
                        {!installed && <GameChip label="Not installed" size="small" />}
                        <Button
                          size="small"
                          variant="contained"
                          startIcon={!installed ? <InstallIcon /> : undefined}
                          disabled={alreadyAssigned || installMutation.isPending}
                          onClick={() => handleAddFromCatalog(job)}
                        >
                          {alreadyAssigned ? 'Added' : installed ? 'Add' : 'Install & Add'}
                        </Button>
                      </Box>
                    }
                  >
                    <ListItemText
                      primary={job.display_name}
                      secondary={job.description || `${job.visibility} • ${job.assignability}`}
                    />
                  </ListItem>
                  <Divider component="li" />
                </React.Fragment>
              )
            })}
          </List>
        </Paper>
      </Drawer>
    </Box>
  )
}

