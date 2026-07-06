import React, { useState } from 'react'
import BugReportIcon from '@mui/icons-material/BugReport'
import CloseIcon from '@mui/icons-material/Close'
import DataObjectIcon from '@mui/icons-material/DataObject'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import HistoryIcon from '@mui/icons-material/History'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import StopIcon from '@mui/icons-material/Stop'
import TimelineIcon from '@mui/icons-material/Timeline'
import {
  Alert,
  Box,
  Button,
  Divider,
  Drawer,
  IconButton,
  Stack,
  Tab,
  Tabs,
  Typography,
  alpha
} from '@mui/material'
import { useWorkflowExecution } from '../../hooks/useWorkflowExecution'
import { useWorkflowExecutions } from '../../hooks/useWorkflowsAPI'
import { useWorkflowStore } from '../../stores/workflowStore'
import { ExecutionProgress, NodeExecutionList } from './execution/ExecutionProgress'
import { StateInspector } from './execution/StateInspector'
import { GameChip, GameTooltip } from '../game'
/**
 * Execution Panel Component
 * 
 * Bottom drawer for workflow execution monitoring with:
 * - Real-time progress tracking
 * - Node-by-node status
 * - State inspection
 * - Error display
 * - Execution history
 * - Pause/cancel controls
 * 
 * Gold standard execution monitoring interface.
 */

interface ExecutionPanelProps {
  workflowSlug: string;
  open?: boolean;
  onClose?: () => void;
}

/**
 * Tab Panel Component
 */
interface TabPanelProps {
  children?: React.ReactNode;
  index: number;
  value: number;
}

const TabPanel: React.FC<TabPanelProps> = ({ children, value, index }) => {
  return (
    <div
      role="tabpanel"
      hidden={value !== index}
      style={{ height: '100%', overflow: 'auto' }}
    >
      {value === index && <Box sx={{ p: 3 }}>{children}</Box>}
    </div>
  );
};

/**
 * Execution Panel Component
 */
export const ExecutionPanel: React.FC<ExecutionPanelProps> = ({ 
  workflowSlug, 
  open: controlledOpen, 
  onClose 
}) => {
  const [internalOpen, setInternalOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [activeTab, setActiveTab] = useState(0);

  // Use controlled open state if provided, otherwise use internal state
  const open = controlledOpen !== undefined ? controlledOpen : internalOpen;
  const setOpen = onClose ? () => onClose() : setInternalOpen;

  // Zustand store
  const isExecuting = useWorkflowStore((state) => state.isExecuting);
  const executionProgress = useWorkflowStore((state) => state.executionProgress);

  // Execution hook
  const { execute, cancel, error: executionError } = useWorkflowExecution({
    workflowSlug,
    onComplete: (_finalState) => {
      // Workflow execution completed - status shown in panel
    },
    onError: (_error) => {
      // Workflow execution error - errors displayed in Debug tab
    },
  });

  // Execution history
  const { data: executionHistory } = useWorkflowExecutions(workflowSlug);

  // Handle execute (only used if not controlled externally)
  const handleExecute = async () => {
    if (controlledOpen === undefined) {
      setInternalOpen(true);
    }
    setCollapsed(false);
    setActiveTab(0); // Switch to progress tab
    
    // Execute with test input
    await execute({
      input: 'Test workflow execution',
    });
  };

  // Handle cancel
  const handleCancel = () => {
    cancel();
  };

  // Handle tab change
  const handleTabChange = (_event: React.SyntheticEvent, newValue: number) => {
    setActiveTab(newValue);
  };

  // Toggle collapsed state
  const toggleCollapsed = () => {
    setCollapsed(!collapsed);
  };

  // Get drawer height
  const drawerHeight = collapsed ? 60 : 500;

  // Get current state for inspector
  const currentState = executionProgress?.events
    .filter((e) => e.event)
    .reduce((acc, e) => ({ ...acc, ...e.event }), {}) || {};

  return (
    <>
      {/* Execute Button (when not executing) */}
      {!isExecuting && !open && (
        <Box
          sx={{
            position: 'fixed',
            bottom: 20,
            right: 20,
            zIndex: 1000,
          }}
        >
          <GameTooltip title="Execute Workflow">
            <Button
              variant="contained"
              size="large"
              startIcon={<PlayArrowIcon />}
              onClick={handleExecute}
              sx={{
                borderRadius: 28,
                px: 3,
                boxShadow: 4,
                '&:hover': {
                  boxShadow: 8,
                },
              }}
            >
              Execute Workflow
            </Button>
          </GameTooltip>
        </Box>
      )}

      {/* Execution Drawer */}
      <Drawer
        anchor="bottom"
        open={open}
        variant="persistent"
        sx={{
          '& .MuiDrawer-paper': {
            height: drawerHeight,
            transition: 'height 0.3s ease-in-out',
            borderTop: 2,
            borderColor: 'divider',
            boxShadow: 8,
          },
        }}
      >
        {/* Header */}
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            p: 2,
            borderBottom: 1,
            borderColor: 'divider',
            bgcolor: 'background.paper',
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
            {/* Title */}
            <Typography variant="h6" fontWeight="bold">
              Workflow Execution
            </Typography>

            {/* Status Indicator */}
            {isExecuting && (
              <GameChip
                label="RUNNING"
                size="small"
                icon={<PlayArrowIcon fontSize="small" />}
                sx={{
                  bgcolor: alpha('#2196f3', 0.1),
                  color: '#2196f3',
                  fontWeight: 'bold',
                  animation: 'pulse 1.5s ease-in-out infinite',
                  '@keyframes pulse': {
                    '0%, 100%': { opacity: 1 },
                    '50%': { opacity: 0.6 },
                  },
                }}
              />
            )}

            {executionProgress && !isExecuting && (
              <GameChip
                label={executionProgress.status.toUpperCase()}
                size="small"
                sx={{
                  bgcolor: alpha(
                    executionProgress.status === 'failed' ? '#f44336' : '#4caf50',
                    0.1
                  ),
                  color: executionProgress.status === 'failed' ? '#f44336' : '#4caf50',
                  fontWeight: 'bold',
                }}
              />
            )}
          </Box>

          {/* Actions */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            {/* Cancel Button */}
            {isExecuting && (
              <GameTooltip title="Cancel Execution">
                <Button
                  variant="outlined"
                  size="small"
                  color="error"
                  startIcon={<StopIcon />}
                  onClick={handleCancel}
                >
                  Cancel
                </Button>
              </GameTooltip>
            )}

            {/* Collapse/Expand */}
            <GameTooltip title={collapsed ? 'Expand' : 'Collapse'}>
              <IconButton size="small" onClick={toggleCollapsed}>
                {collapsed ? <ExpandLessIcon /> : <ExpandMoreIcon />}
              </IconButton>
            </GameTooltip>

            {/* Close */}
            <GameTooltip title="Close">
              <IconButton size="small" onClick={() => setOpen(false)}>
                <CloseIcon />
              </IconButton>
            </GameTooltip>
          </Box>
        </Box>

        {/* Content */}
        {!collapsed && (
          <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
            {/* Tabs */}
            <Tabs
              value={activeTab}
              onChange={handleTabChange}
              sx={{
                borderBottom: 1,
                borderColor: 'divider',
                bgcolor: 'background.paper',
              }}
            >
              <Tab
                icon={<TimelineIcon />}
                iconPosition="start"
                label="Progress"
              />
              <Tab
                icon={<DataObjectIcon />}
                iconPosition="start"
                label="State"
              />
              <Tab
                icon={<BugReportIcon />}
                iconPosition="start"
                label="Debug"
              />
              <Tab
                icon={<HistoryIcon />}
                iconPosition="start"
                label="History"
              />
            </Tabs>

            {/* Tab Panels */}
            <Box sx={{ flex: 1, overflow: 'hidden' }}>
              {/* Progress Tab */}
              <TabPanel value={activeTab} index={0}>
                {executionProgress ? (
                  <Stack spacing={3}>
                    <ExecutionProgress progress={executionProgress} />
                    <Divider />
                    <Box>
                      <Typography variant="subtitle1" fontWeight="bold" gutterBottom>
                        Node Executions
                      </Typography>
                      <NodeExecutionList events={executionProgress.events} />
                    </Box>
                  </Stack>
                ) : (
                  <Alert severity="info">
                    No execution in progress. Click "Execute Workflow" to start.
                  </Alert>
                )}
              </TabPanel>

              {/* State Tab */}
              <TabPanel value={activeTab} index={1}>
                {executionProgress ? (
                  <StateInspector state={currentState} />
                ) : (
                  <Alert severity="info">
                    No state data available. Execute the workflow to see state.
                  </Alert>
                )}
              </TabPanel>

              {/* Debug Tab */}
              <TabPanel value={activeTab} index={2}>
                <Stack spacing={2}>
                  {/* Execution Error */}
                  {executionError && (
                    <Alert severity="error">
                      <Typography variant="subtitle2" fontWeight="bold">
                        Execution Error
                      </Typography>
                      <Typography variant="body2">{executionError}</Typography>
                    </Alert>
                  )}

                  {/* Node Errors */}
                  {executionProgress?.events
                    .filter((e) => e.error)
                    .map((event, index) => (
                      <Alert key={index} severity="error">
                        <Typography variant="subtitle2" fontWeight="bold">
                          Node: {event.node_id}
                        </Typography>
                        <Typography variant="body2">{event.error}</Typography>
                      </Alert>
                    ))}

                  {/* No Errors */}
                  {!executionError &&
                    executionProgress?.events.every((e) => !e.error) && (
                      <Alert severity="success">
                        No errors detected in this execution.
                      </Alert>
                    )}

                  {/* No Execution */}
                  {!executionProgress && (
                    <Alert severity="info">
                      No execution data available for debugging.
                    </Alert>
                  )}
                </Stack>
              </TabPanel>

              {/* History Tab */}
              <TabPanel value={activeTab} index={3}>
                {executionHistory && executionHistory.length > 0 ? (
                  <Stack spacing={1}>
                    {executionHistory.map((execution) => (
                      <Box
                        key={execution.id}
                        sx={{
                          p: 2,
                          border: 1,
                          borderColor: 'divider',
                          borderRadius: 1,
                          '&:hover': {
                            bgcolor: alpha('#000', 0.02),
                          },
                        }}
                      >
                        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                          <Box>
                            <Typography variant="body2" fontWeight="medium">
                              Execution #{execution.id}
                            </Typography>
                            <Typography variant="caption" color="text.secondary">
                              {new Date(execution.started_at).toLocaleString()}
                            </Typography>
                          </Box>
                          <GameChip
                            label={execution.status}
                            size="small"
                            sx={{
                              bgcolor: alpha(
                                execution.status === 'failed' ? '#f44336' : '#4caf50',
                                0.1
                              ),
                              color: execution.status === 'failed' ? '#f44336' : '#4caf50',
                            }}
                          />
                        </Box>
                        {execution.execution_time_ms && (
                          <Typography variant="caption" color="text.secondary">
                            Duration: {execution.execution_time_ms}ms
                          </Typography>
                        )}
                      </Box>
                    ))}
                  </Stack>
                ) : (
                  <Alert severity="info">
                    No execution history available.
                  </Alert>
                )}
              </TabPanel>
            </Box>
          </Box>
        )}
      </Drawer>
    </>
  );
};

export default ExecutionPanel;

