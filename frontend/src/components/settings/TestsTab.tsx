import React, { useEffect, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CodeIcon from '@mui/icons-material/Code'
import VariableIcon from '@mui/icons-material/Code'
import DeleteIcon from '@mui/icons-material/Delete'
import DescriptionIcon from '@mui/icons-material/Description'
import EditIcon from '@mui/icons-material/Edit'
import ErrorIcon from '@mui/icons-material/Error'
import FileCopyIcon from '@mui/icons-material/FileCopy'
import FolderIcon from '@mui/icons-material/Folder'
import InfoIcon from '@mui/icons-material/Info'
import StorageIcon from '@mui/icons-material/Storage'
import ViewIcon from '@mui/icons-material/Visibility'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  FormControlLabel,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  Switch,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { GameChip, GameDialog, GameTooltip } from '../game'
import {
  CreateTestPromptPayload,
  CreateTestSuitePayload,
  CreateTestVariablePayload,
  PrerequisiteReport,
  TestExecution,
  TestPrompt,
  TestSuite,
  TestVariable,
  UpdateTestPromptPayload,
  UpdateTestSuitePayload,
  UpdateTestVariablePayload,
  cancelTestExecution,
  createTestPrompt,
  createTestSuite,
  createTestVariable,
  deleteTestPrompt,
  deleteTestSuite,
  deleteTestVariable,
  executeTestSuite,
  getTestExecutionResults,
  getTestExecutionStatus,
  getTestPrompts,
  getTestSuites,
  getTestVariables,
  getTestsCatalog,
  listTestExecutions,
  updateTestPrompt,
  updateTestSuite,
  updateTestVariable,
  validateTestPrerequisites
} from '../../api'

interface SuiteFormState extends CreateTestSuitePayload {
  id?: number;
}

interface PromptFormState extends Omit<CreateTestPromptPayload, 'suite_id'> {
  id?: number;
  suite_id?: number;
}

interface VariableFormState extends Omit<CreateTestVariablePayload, 'suite_id'> {
  id?: number;
  suite_id?: number;
}

const defaultSuiteForm: SuiteFormState = {
  name: '',
  slug: '',
  description: '',
  category: 'system',
  test_type: 'functional',
  execution_mode: 'manual',
  schedule_cron: '',
  is_active: true,
  requires_agents: false,
  agent_ids: [],
  test_config: {},
  variables: {},
  prompts: {},
  timeout_seconds: 300,
  max_retries: 0,
  parallel_execution: false,
  tags: [],
};

const defaultPromptForm: PromptFormState = {
  name: '',
  description: '',
  prompt_type: 'instruction',
  content: '',
  variables: {},
  is_system_prompt: false,
  priority: 0,
  is_active: true,
  tags: [],
};

const defaultVariableForm: VariableFormState = {
  name: '',
  description: '',
  variable_type: 'string',
  default_value: '',
  value: '',
  is_required: false,
  is_global: false,
  is_encrypted: false,
  validation_rules: {},
};

export default function TestsTab() {
  const [activeTab, setActiveTab] = useState(0);
  const [testSuites, setTestSuites] = useState<TestSuite[]>([]);
  const [testPrompts, setTestPrompts] = useState<TestPrompt[]>([]);
  const [testVariables, setTestVariables] = useState<TestVariable[]>([]);
  const [executionHistory, setExecutionHistory] = useState<TestExecution[]>([]);
  const [executionsLoading, setExecutionsLoading] = useState(false);
  const [prerequisiteReports, setPrerequisiteReports] = useState<Record<number, PrerequisiteReport>>({});
  const [testCatalog, setTestCatalog] = useState<{
    dynamic_tests: {
      suites: Array<{ 
        path: string; 
        name: string; 
        markers: string[]; 
        tests: any[]; 
        is_test_file: boolean;
        suite_id?: number;
        description?: string;
      }>;
      total_suites: number;
      type: string;
    };
    static_tests: {
      suites: Record<string, Array<{ 
        path: string; 
        name: string; 
        markers: string[]; 
        tests: any[]; 
        is_test_file: boolean;
      }>>;
      total_files: number;
      type: string;
    };
    generated_at: string;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Dialog states
  const [suiteDialog, setSuiteDialog] = useState<{ open: boolean; mode: 'create' | 'edit' }>({ open: false, mode: 'create' });
  const [promptDialog, setPromptDialog] = useState<{ open: boolean; mode: 'create' | 'edit' }>({ open: false, mode: 'create' });
  const [variableDialog, setVariableDialog] = useState<{ open: boolean; mode: 'create' | 'edit' }>({ open: false, mode: 'create' });
  const [viewDialog, setViewDialog] = useState<{ open: boolean; data: any; type: string }>({ open: false, data: null, type: '' });

  // Form states
  const [suiteForm, setSuiteForm] = useState<SuiteFormState>(defaultSuiteForm);

  const [promptForm, setPromptForm] = useState<PromptFormState>(defaultPromptForm);

  const [variableForm, setVariableForm] = useState<VariableFormState>({
    ...defaultVariableForm,
    variable_type: 'string',
  });

  useEffect(() => {
    loadTestData();
  }, []);

  const loadTestData = async () => {
    try {
      setLoading(true);
      setError(null);
      setExecutionsLoading(true);
      
      const [catalogData, suites, prompts, variables, executions] = await Promise.all([
        getTestsCatalog(),
        getTestSuites(),
        getTestPrompts(),
        getTestVariables(),
        listTestExecutions({ limit: 25 })
      ]);
      
      setTestCatalog(catalogData);
      setTestSuites(suites);
      setTestPrompts(prompts);
      setTestVariables(variables);
      setExecutionHistory(executions.items);
      
      // Load prerequisites for all test suites
      await loadPrerequisites(suites);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load test data');
    } finally {
      setLoading(false);
      setExecutionsLoading(false);
    }
  };

  const loadPrerequisites = async (suites: TestSuite[]) => {
    try {
      const reports: Record<number, PrerequisiteReport> = {};
      
      // Load prerequisites for each suite in parallel
      await Promise.all(
        suites.map(async (suite) => {
          try {
            const report = await validateTestPrerequisites(suite.id);
            reports[suite.id] = report;
          } catch (err) {
            console.error(`Failed to load prerequisites for suite ${suite.id}:`, err);
            // Create a default "unknown" report
            reports[suite.id] = {
              can_run: false,
              blocking_issues: ['Failed to validate prerequisites'],
              warnings: [],
              missing_agents: [],
              missing_api_keys: [],
              missing_ecosystem_config: [],
              missing_providers: [],
              available_agents: [],
              recommendations: []
            };
          }
        })
      );
      
      setPrerequisiteReports(reports);
    } catch (err) {
      console.error('Failed to load prerequisites:', err);
    }
  };

  const refreshExecutions = async () => {
    try {
      setExecutionsLoading(true);
      const executions = await listTestExecutions({ limit: 25 });
      setExecutionHistory(executions.items);
    } catch (err) {
      console.error('Failed to refresh executions', err);
    } finally {
      setExecutionsLoading(false);
    }
  };

  const handleCreateSuite = async () => {
    try {
      const { id, slug, schedule_cron, ...rest } = suiteForm;
      const payload: CreateTestSuitePayload = {
        ...rest,
        slug: slug?.trim() || undefined,
        schedule_cron: schedule_cron?.trim() || undefined,
      };
      await createTestSuite(payload);
      await loadTestData();
      setSuiteDialog({ open: false, mode: 'create' });
      resetSuiteForm();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create test suite');
    }
  };

  const handleUpdateSuite = async () => {
    try {
      const suiteId = suiteForm.id;
      if (suiteId) {
        const { id, slug, schedule_cron, ...rest } = suiteForm;
        const payload: UpdateTestSuitePayload = {
          ...rest,
          slug: slug?.trim() || undefined,
          schedule_cron: schedule_cron?.trim() || undefined,
        };
        await updateTestSuite(suiteId, payload);
        await loadTestData();
        setSuiteDialog({ open: false, mode: 'edit' });
        resetSuiteForm();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update test suite');
    }
  };

  const handleDeleteSuite = async (suiteId: number) => {
    if (window.confirm('Are you sure you want to delete this test suite?')) {
      try {
        await deleteTestSuite(suiteId);
        await loadTestData();
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to delete test suite');
      }
    }
  };

  const handleExecuteSuite = async (suiteId: number) => {
    try {
      const suiteVars = testVariables.filter((variable) => variable.suite_id === suiteId);
      const runVariables = suiteVars.reduce<Record<string, any>>((acc, variable) => {
        const value = variable.value ?? variable.default_value;
        if (value !== undefined && value !== null) {
          acc[variable.name] = value;
        }
        return acc;
      }, {});

      const ecosystemSlug = typeof runVariables.ecosystem_slug === 'string' ? runVariables.ecosystem_slug : undefined;
      if (ecosystemSlug) {
        delete runVariables.ecosystem_slug;
      }

      const execution = await executeTestSuite({
        test_suite_id: suiteId,
        execution_mode: 'manual',
        triggered_by: 'user',
        variables: Object.keys(runVariables).length ? runVariables : undefined,
        ecosystem_slug: ecosystemSlug,
      });

      setExecutionHistory((prev) => {
        const filtered = prev.filter((item) => item.execution_id !== execution.execution_id);
        return [execution, ...filtered].slice(0, 25);
      });

      pollExecutionStatus(execution.execution_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to execute test suite');
    }
  };

  const pollExecutionStatus = async (executionId: string, attempt = 0) => {
    try {
      const status = await getTestExecutionStatus(executionId);

      if (status && typeof status === 'object') {
        setExecutionHistory((prev) =>
          prev.map((execution) =>
            execution.execution_id === executionId
              ? {
                  ...execution,
                  status: status.status ?? execution.status,
                  start_time: status.start_time ?? execution.start_time,
                  end_time: status.end_time ?? execution.end_time,
                  duration_seconds: status.duration_seconds ?? execution.duration_seconds,
                  success_count: status.success_count ?? execution.success_count,
                  failure_count: status.failure_count ?? execution.failure_count,
                  total_count: status.total_count ?? execution.total_count,
                }
              : execution
          )
        );

        if (status.status === 'pending' || status.status === 'running') {
          const delay = Math.min(2000 + attempt * 500, 10000);
          setTimeout(() => pollExecutionStatus(executionId, attempt + 1), delay);
        } else {
          await refreshExecutions();
        }
      }
    } catch (err) {
      console.error('Failed to poll execution status', err);
    }
  };

  const handleCreatePrompt = async () => {
    try {
      if (!promptForm.suite_id) {
        setError('Please select a test suite for the prompt');
        return;
      }

      const { id, suite_id, variables, tags, ...rest } = promptForm;
      const payload: CreateTestPromptPayload = {
        suite_id,
        variables: variables ?? {},
        tags: tags ?? [],
        ...rest,
      };

      await createTestPrompt(payload);
      await loadTestData();
      setPromptDialog({ open: false, mode: 'create' });
      resetPromptForm();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create test prompt');
    }
  };

  const handleUpdatePrompt = async () => {
    try {
      const promptId = promptForm.id;
      if (promptId) {
        const { id, suite_id, variables, tags, ...rest } = promptForm;
        const payload: UpdateTestPromptPayload = {
          ...rest,
          suite_id,
          variables: variables ?? {},
          tags: tags ?? [],
        };

        await updateTestPrompt(promptId, payload);
        await loadTestData();
        setPromptDialog({ open: false, mode: 'edit' });
        resetPromptForm();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update test prompt');
    }
  };

  const handleDeletePrompt = async (promptId: number) => {
    if (window.confirm('Are you sure you want to delete this test prompt?')) {
      try {
        await deleteTestPrompt(promptId);
        await loadTestData();
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to delete test prompt');
      }
    }
  };

  const handleCreateVariable = async () => {
    try {
      if (!variableForm.suite_id) {
        setError('Please select a test suite for the variable');
        return;
      }

      const { id, suite_id, validation_rules, ...rest } = variableForm;
      const payload: CreateTestVariablePayload = {
        ...rest,
        suite_id,
        validation_rules: validation_rules ?? {},
      };

      await createTestVariable(payload);
      await loadTestData();
      setVariableDialog({ open: false, mode: 'create' });
      resetVariableForm();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create test variable');
    }
  };

  const handleUpdateVariable = async () => {
    try {
      const variableId = variableForm.id;
      if (variableId) {
        const { id, suite_id, validation_rules, ...rest } = variableForm;
        const payload: UpdateTestVariablePayload = {
          ...rest,
          suite_id,
          validation_rules: validation_rules ?? {},
        };

        await updateTestVariable(variableId, payload);
        await loadTestData();
        setVariableDialog({ open: false, mode: 'edit' });
        resetVariableForm();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update test variable');
    }
  };

  const handleViewExecutionResults = async (executionId: string) => {
    try {
      const results = await getTestExecutionResults(executionId);
      setViewDialog({ open: true, data: results, type: 'execution' });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load execution results');
    }
  };

  const handleCancelExecution = async (executionId: string) => {
    try {
      await cancelTestExecution(executionId);
      await refreshExecutions();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to cancel execution');
    }
  };

  const handleDeleteVariable = async (variableId: number) => {
    if (window.confirm('Are you sure you want to delete this test variable?')) {
      try {
        await deleteTestVariable(variableId);
        await loadTestData();
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to delete test variable');
      }
    }
  };

  const resetSuiteForm = () => {
    setSuiteForm({ ...defaultSuiteForm });
  };

  const resetPromptForm = () => {
    setPromptForm({ ...defaultPromptForm });
  };

  const resetVariableForm = () => {
    setVariableForm({ ...defaultVariableForm });
  };

  const openEditSuite = (suite: TestSuite) => {
    setSuiteForm({
      id: suite.id,
      name: suite.name,
      slug: suite.slug ?? '',
      description: suite.description ?? '',
      category: suite.category,
      test_type: suite.test_type,
      execution_mode: suite.execution_mode,
      schedule_cron: suite.schedule_cron ?? '',
      is_active: suite.is_active,
      requires_agents: suite.requires_agents,
      agent_ids: suite.agent_ids ?? [],
      ecosystem_id: suite.ecosystem_id ?? undefined,
      test_config: suite.test_config ?? {},
      variables: suite.variables ?? {},
      prompts: suite.prompts ?? {},
      timeout_seconds: suite.timeout_seconds,
      max_retries: suite.max_retries,
      parallel_execution: suite.parallel_execution,
      tags: suite.tags ?? [],
    });
    setSuiteDialog({ open: true, mode: 'edit' });
  };

  const openEditPrompt = (prompt: TestPrompt) => {
    setPromptForm({
      id: prompt.id,
      suite_id: prompt.suite_id ?? undefined,
      name: prompt.name,
      description: prompt.description ?? '',
      prompt_type: prompt.prompt_type,
      content: prompt.content,
      variables: prompt.variables ?? {},
      is_system_prompt: prompt.is_system_prompt,
      priority: prompt.priority,
      is_active: prompt.is_active,
      agent_id: prompt.agent_id ?? undefined,
      ecosystem_id: prompt.ecosystem_id ?? undefined,
      tags: prompt.tags ?? [],
    });
    setPromptDialog({ open: true, mode: 'edit' });
  };

  const openEditVariable = (variable: TestVariable) => {
    setVariableForm({
      id: variable.id,
      suite_id: variable.suite_id ?? undefined,
      name: variable.name,
      description: variable.description ?? '',
      variable_type: variable.value_type,
      default_value: variable.default_value ?? '',
      value: variable.value ?? '',
      is_required: variable.is_required,
      is_global: variable.is_global,
      is_encrypted: variable.is_encrypted,
      validation_rules: variable.validation_rules ?? {},
      ecosystem_id: variable.ecosystem_id ?? undefined,
    });
    setVariableDialog({ open: true, mode: 'edit' });
  };

  const getCategoryColor = (category: string) => {
    const colors: Record<string, string> = {
      'unit': 'primary',
      'integration': 'secondary',
      'e2e': 'success',
      'performance': 'warning',
      'security': 'error'
    };
    return colors[category.toLowerCase()] || 'default';
  };

  const getTestTypeColor = (testType: string) => {
    const colors: Record<string, string> = {
      'api': 'primary',
      'ui': 'secondary',
      'database': 'success',
      'file': 'warning',
      'network': 'error'
    };
    return colors[testType.toLowerCase()] || 'default';
  };

  const getExecutionModeIcon = (mode: string) => {
    switch (mode) {
      case 'manual':
        return <DescriptionIcon />;
      case 'scheduled':
        return <CodeIcon />;
      case 'triggered':
        return <VariableIcon />;
      default:
        return <CodeIcon />;
    }
  };

  if (loading) {
    return (
      <Box display="flex" justifyContent="center" alignItems="center" minHeight="400px">
        <CircularProgress />
      </Box>
    );
  }

  if (error) {
    return (
      <Alert severity="error" sx={{ mb: 2 }}>
        {error}
      </Alert>
    );
  }

  return (
    <Box>
      <Tabs value={activeTab} onChange={(_, newValue) => setActiveTab(newValue)} sx={{ mb: 3 }}>
        <Tab label="Test Catalog" />
        <Tab label="Test Suites" />
        <Tab label="Test Prompts" />
        <Tab label="Test Variables" />
      </Tabs>

      {/* Test Catalog Tab - Unified view of dynamic and static tests */}
      {activeTab === 0 && (
        <Box>
          <Typography variant="h5" gutterBottom>
            Test Discovery & Catalog
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
            Discover and manage both dynamic database tests and static file system tests
          </Typography>

          {/* Dynamic Tests Section */}
          <Box sx={{ mb: 4 }}>
            <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
              <Typography component="h3" variant="h6" display="flex" alignItems="center" gap={1}>
                <StorageIcon />
                Dynamic Database Tests
                <Badge badgeContent={testCatalog?.dynamic_tests.total_suites || 0} color="primary" />
              </Typography>
            </Box>
            
            <Grid container spacing={3}>
              {testCatalog?.dynamic_tests.suites.map((suite, index) => (
                <Grid item xs={12} md={6} lg={4} key={`dynamic-${index}`}>
                  <Card>
                    <CardContent>
                      <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={2}>
                        <Typography component="h3" variant="h6">
                          {suite.name}
                        </Typography>
                        <GameChip 
                          label="Database" 
                          size="small" 
                          color="primary" 
                          variant="outlined"
                        />
                      </Box>
                      
                      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                        {suite.description || 'No description provided'}
                      </Typography>
                      
                      <Box display="flex" gap={1} sx={{ mb: 2, flexWrap: 'wrap' }}>
                        {suite.markers.map((marker, idx) => (
                          <GameChip 
                            key={idx}
                            label={marker} 
                            size="small" 
                            variant="outlined"
                            color="secondary"
                          />
                        ))}
                      </Box>
                      
                      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                        {suite.is_test_file ? (
                          <>
                            <strong>Tests:</strong> {suite.tests.length} | <strong>Path:</strong> {suite.path}
                          </>
                        ) : (
                          <>
                            <strong>Type:</strong> Configuration-Based | <strong>Path:</strong> {suite.path}
                          </>
                        )}
                      </Typography>
                      
                      <Box display="flex" justifyContent="flex-end" gap={1}>
                        <GameTooltip title="View Details">
                          <IconButton
                            size="small"
                            onClick={() => setViewDialog({ open: true, data: suite, type: 'dynamic-suite' })}
                          >
                            <ViewIcon />
                          </IconButton>
                        </GameTooltip>
                      </Box>
                    </CardContent>
                  </Card>
                </Grid>
              ))}
            </Grid>
          </Box>

          <Divider sx={{ my: 3 }} />

          {/* Static Tests Section */}
          <Box>
            <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
              <Typography component="h3" variant="h6" display="flex" alignItems="center" gap={1}>
                <FileCopyIcon />
                Static File System Tests
                <Badge badgeContent={testCatalog?.static_tests.total_files || 0} color="secondary" />
              </Typography>
            </Box>
            
            {Object.entries(testCatalog?.static_tests.suites || {}).map(([directory, files]) => (
              <Box key={directory} sx={{ mb: 3 }}>
                <Typography variant="subtitle1" sx={{ mb: 2, color: 'text.secondary' }}>
                  <FolderIcon sx={{ mr: 1, verticalAlign: 'middle' }} />
                  {directory}
                </Typography>
                
                <Grid container spacing={2}>
                  {files.map((file, index) => (
                    <Grid item xs={12} md={6} lg={4} key={`static-${directory}-${index}`}>
                      <Card variant="outlined">
                        <CardContent>
                          <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={2}>
                            <Typography component="h3" variant="h6">
                              {file.name}
                            </Typography>
                            <GameChip 
                              label="File" 
                              size="small" 
                              color="secondary" 
                              variant="outlined"
                            />
                          </Box>
                          
                          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                            <strong>Path:</strong> {file.path}
                          </Typography>
                          
                          <Box display="flex" gap={1} sx={{ mb: 2, flexWrap: 'wrap' }}>
                            {file.markers.map((marker, idx) => (
                              <GameChip 
                                key={idx}
                                label={marker} 
                                size="small" 
                                variant="outlined"
                                color="default"
                              />
                            ))}
                          </Box>
                          
                          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                            <strong>Tests:</strong> {file.tests.length}
                          </Typography>
                          
                          <Box display="flex" justifyContent="flex-end" gap={1}>
                            <GameTooltip title="View Details">
                              <IconButton
                                size="small"
                                onClick={() => setViewDialog({ open: true, data: file, type: 'static-file' })}
                              >
                                <ViewIcon />
                              </IconButton>
                            </GameTooltip>
                          </Box>
                        </CardContent>
                      </Card>
                    </Grid>
                  ))}
                </Grid>
              </Box>
            ))}
          </Box>

          {testCatalog && (
            <Box sx={{ mt: 3, p: 2, bgcolor: 'action.hover', borderRadius: 1 }}>
              <Typography variant="body2" color="text.secondary">
                <strong>Catalog generated:</strong> {new Date(testCatalog.generated_at).toLocaleString()}
              </Typography>
            </Box>
          )}
        </Box>
      )}

      {/* Test Suites Tab */}
      {activeTab === 1 && (
        <Box>
          <Box display="flex" justifyContent="space-between" alignItems="center" mb={3}>
            <Typography component="h3" variant="h6">Test Suites</Typography>
            <Button
              variant="contained"
              startIcon={<AddIcon />}
              onClick={() => {
                resetSuiteForm();
                setSuiteDialog({ open: true, mode: 'create' });
              }}
            >
              Add Test Suite
            </Button>
          </Box>

          <Grid container spacing={3}>
            {testSuites.map((suite) => {
              const lastExecution = executionHistory.find((execution) => execution.test_suite_id === suite.id);
              const isRunning = lastExecution ? ['pending', 'running'].includes(lastExecution.status) : false;
              const prereqReport = prerequisiteReports[suite.id];
              const canRun = prereqReport?.can_run ?? true;

              return (
                <Grid item xs={12} md={6} lg={4} key={suite.id}>
                  <Card>
                    <CardContent>
                      <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={2}>
                        <Typography component="h3" variant="h6">
                          {suite.name}
                        </Typography>
                        <Box display="flex" gap={1}>
                          {prereqReport && (
                            <GameTooltip title={canRun ? "Ready to run" : "Prerequisites missing"}>
                              <GameChip 
                                icon={canRun ? <CheckCircleIcon /> : <ErrorIcon />}
                                label={canRun ? "Ready" : "Not Ready"} 
                                size="small" 
                                color={canRun ? "success" : "error"}
                              />
                            </GameTooltip>
                          )}
                          <GameChip 
                            label={suite.is_active ? "Active" : "Inactive"} 
                            size="small" 
                            color={suite.is_active ? "success" : "default"}
                          />
                        </Box>
                      </Box>
                      
                      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                        {suite.description || 'No description provided'}
                      </Typography>
                      
                      {/* Prerequisite Status */}
                      {prereqReport && !canRun && (
                        <Alert severity="error" sx={{ mb: 2 }}>
                          <Typography variant="body2" fontWeight="bold" gutterBottom>
                            Missing Prerequisites:
                          </Typography>
                          {prereqReport.blocking_issues.map((issue, idx) => (
                            <Typography key={idx} variant="body2">
                              • {issue}
                            </Typography>
                          ))}
                          {prereqReport.recommendations.length > 0 && (
                            <Box sx={{ mt: 1 }}>
                              <Typography variant="body2" fontWeight="bold">
                                Recommendations:
                              </Typography>
                              {prereqReport.recommendations.map((rec, idx) => (
                                <Typography key={idx} variant="body2">
                                  • {rec}
                                </Typography>
                              ))}
                            </Box>
                          )}
                        </Alert>
                      )}
                      
                      {prereqReport && prereqReport.warnings.length > 0 && canRun && (
                        <Alert severity="warning" sx={{ mb: 2 }}>
                          <Typography variant="body2" fontWeight="bold" gutterBottom>
                            Warnings:
                          </Typography>
                          {prereqReport.warnings.map((warning, idx) => (
                            <Typography key={idx} variant="body2">
                              • {warning}
                            </Typography>
                          ))}
                        </Alert>
                      )}
                      
                      <Box display="flex" gap={1} sx={{ mb: 2, flexWrap: 'wrap' }}>
                        <GameChip 
                          label={suite.category} 
                          size="small" 
                          variant="outlined"
                          color={getCategoryColor(suite.category) as any}
                        />
                        <GameChip 
                          label={suite.test_type} 
                          size="small" 
                          variant="outlined"
                          color={getTestTypeColor(suite.test_type) as any}
                        />
                      </Box>

                      {lastExecution && (
                        <Box sx={{ mb: 2 }}>
                          <Typography variant="body2" color="text.secondary">
                            <strong>Last Run:</strong> {new Date(lastExecution.created_at).toLocaleString()} ? {lastExecution.status}
                          </Typography>
                        </Box>
                      )}
                      
                      <Box display="flex" justifyContent="space-between" alignItems="center">
                        <FormControlLabel
                          control={
                            <Switch
                              checked={suite.is_active}
                              disabled
                            />
                          }
                          label={suite.is_active ? "Active" : "Inactive"}
                        />
                        
                        <Box display="flex" gap={1} alignItems="center">
                          <GameTooltip title={!canRun ? "Prerequisites missing - see details above" : ""}>
                            <span>
                              <Button
                                size="small"
                                variant="outlined"
                                onClick={() => handleExecuteSuite(suite.id)}
                                disabled={!suite.is_active || isRunning || !canRun}
                              >
                                {isRunning ? 'Running...' : 'Run' }
                              </Button>
                            </span>
                          </GameTooltip>
                          <GameTooltip title="View Details">
                            <IconButton
                              size="small"
                              onClick={() => setViewDialog({ open: true, data: suite, type: 'suite' })}
                            >
                              <ViewIcon />
                            </IconButton>
                          </GameTooltip>
                          
                          <GameTooltip title="Edit Suite">
                            <IconButton
                              size="small"
                              onClick={() => openEditSuite(suite)}
                            >
                              <EditIcon />
                            </IconButton>
                          </GameTooltip>
                          
                          <GameTooltip title="Delete Suite">
                            <IconButton
                              size="small"
                              color="error"
                              onClick={() => handleDeleteSuite(suite.id)}
                            >
                              <DeleteIcon />
                            </IconButton>
                          </GameTooltip>
                        </Box>
                      </Box>
                    </CardContent>
                  </Card>
                </Grid>
              );
            })}
          </Grid>

          <Box sx={{ mt: 4 }}>
            <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
              <Typography component="h3" variant="h6">Recent Executions</Typography>
              <Button size="small" onClick={refreshExecutions} disabled={executionsLoading}>
                Refresh
              </Button>
            </Box>

            {executionsLoading && executionHistory.length === 0 ? (
              <Box display="flex" justifyContent="center" alignItems="center" sx={{ py: 2 }}>
                <CircularProgress size={24} />
              </Box>
            ) : executionHistory.length === 0 ? (
              <Typography variant="body2" color="text.secondary">No executions recorded yet.</Typography>
            ) : (
              <Grid container spacing={2}>
                {executionHistory.map((execution) => {
                  const isActive = ['pending', 'running'].includes(execution.status);
                  return (
                    <Grid item xs={12} sm={6} md={4} key={execution.execution_id}>
                      <Card variant="outlined" sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
                        <CardContent sx={{ flexGrow: 1 }}>
                          <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={2}>
                            <Typography variant="subtitle1" fontWeight="medium" sx={{ flexGrow: 1, pr: 1 }}>
                              {execution.suite?.name || `Suite #${execution.test_suite_id}`}
                            </Typography>
                            <GameChip 
                              label={execution.status}
                              size="small"
                              color={execution.status === 'failed' ? 'error' : execution.status === 'completed' ? 'success' : 'default'}
                            />
                          </Box>
                          
                          <Typography variant="caption" color="text.secondary" display="block">
                            Started
                          </Typography>
                          <Typography variant="body2" sx={{ mb: 1 }}>
                            {execution.start_time ? new Date(execution.start_time).toLocaleString() : '?'}
                          </Typography>
                          
                          <Typography variant="caption" color="text.secondary" display="block">
                            Finished
                          </Typography>
                          <Typography variant="body2" sx={{ mb: 2 }}>
                            {execution.end_time ? new Date(execution.end_time).toLocaleString() : '?'}
                          </Typography>
                          
                          <Box display="flex" gap={1} sx={{ mb: 2 }}>
                            <GameChip 
                              label={`Success: ${execution.success_count}`}
                              size="small"
                              color="success"
                              variant="outlined"
                            />
                            <GameChip 
                              label={`Failures: ${execution.failure_count}`}
                              size="small"
                              color={execution.failure_count > 0 ? 'error' : 'default'}
                              variant="outlined"
                            />
                          </Box>
                          
                          <Box display="flex" gap={1} flexWrap="wrap">
                            <GameTooltip title="View Results">
                              <IconButton 
                                size="small" 
                                onClick={() => handleViewExecutionResults(execution.execution_id)}
                                sx={{ border: '1px solid', borderColor: 'divider' }}
                              >
                                <ViewIcon fontSize="small" />
                              </IconButton>
                            </GameTooltip>
                            
                            <GameTooltip title="Copy Test Output">
                              <IconButton 
                                size="small"
                                onClick={() => {
                                  const fullOutput = JSON.stringify(execution, null, 2);
                                  navigator.clipboard.writeText(fullOutput).then(() => {
                                    console.log('Test execution copied to clipboard');
                                  });
                                }}
                                sx={{ border: '1px solid', borderColor: 'divider' }}
                              >
                                <FileCopyIcon fontSize="small" />
                              </IconButton>
                            </GameTooltip>
                            
                            {isActive && (
                              <GameTooltip title="Cancel Execution">
                                <IconButton 
                                  size="small" 
                                  color="error"
                                  onClick={() => handleCancelExecution(execution.execution_id)}
                                  sx={{ border: '1px solid', borderColor: 'error.main' }}
                                >
                                  <DeleteIcon fontSize="small" />
                                </IconButton>
                              </GameTooltip>
                            )}
                          </Box>
                        </CardContent>
                      </Card>
                    </Grid>
                  );
                })}
              </Grid>
            )}
          </Box>
        </Box>
      )}

      {/* Test Prompts Tab */}
      {activeTab === 2 && (
        <Box>
          <Box display="flex" justifyContent="space-between" alignItems="center" mb={3}>
            <Typography component="h3" variant="h6">Test Prompts</Typography>
            <Button
              variant="contained"
              startIcon={<AddIcon />}
              onClick={() => {
                resetPromptForm();
                setPromptDialog({ open: true, mode: 'create' });
              }}
            >
              Add Test Prompt
            </Button>
          </Box>

          <Grid container spacing={3}>
            {testPrompts.map((prompt) => (
              <Grid item xs={12} md={6} lg={4} key={prompt.id}>
                <Card>
                  <CardContent>
                    <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={2}>
                      <Typography component="h3" variant="h6">
                        {prompt.name}
                      </Typography>
                      <GameChip 
                        label={prompt.is_active ? "Active" : "Inactive"} 
                        size="small" 
                        color={prompt.is_active ? "success" : "default"}
                      />
                    </Box>
                    
                    <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                      {prompt.description || 'No description provided'}
                    </Typography>
                    
                    <Box display="flex" gap={1} sx={{ mb: 2, flexWrap: 'wrap' }}>
                      <GameChip 
                        label={`Priority: ${prompt.priority}`} 
                        size="small" 
                        variant="outlined"
                      />
                      {prompt.suite_id && (
                        <GameChip 
                          label={`Suite: ${prompt.suite_id}`} 
                          size="small" 
                          variant="outlined"
                        />
                      )}
                    </Box>
                    
                    <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                      <strong>Type:</strong> {prompt.prompt_type} | <strong>System:</strong> {prompt.is_system_prompt ? 'Yes' : 'No'}
                    </Typography>
                    
                    <Box display="flex" justifyContent="space-between" alignItems="center">
                      <FormControlLabel
                        control={
                          <Switch
                            checked={prompt.is_active}
                            disabled
                          />
                        }
                        label={prompt.is_active ? "Active" : "Inactive"}
                      />
                      
                      <Box display="flex" gap={1}>
                        <GameTooltip title="View Details">
                          <IconButton
                            size="small"
                            onClick={() => setViewDialog({ open: true, data: prompt, type: 'prompt' })}
                          >
                            <ViewIcon />
                          </IconButton>
                        </GameTooltip>
                        
                        <GameTooltip title="Edit Prompt">
                          <IconButton
                            size="small"
                            onClick={() => openEditPrompt(prompt)}
                          >
                            <EditIcon />
                          </IconButton>
                        </GameTooltip>
                        
                        <GameTooltip title="Delete Prompt">
                          <IconButton
                            size="small"
                            color="error"
                            onClick={() => handleDeletePrompt(prompt.id)}
                          >
                            <DeleteIcon />
                          </IconButton>
                        </GameTooltip>
                      </Box>
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
            ))}
          </Grid>
        </Box>
      )}

      {/* Test Variables Tab */}
      {activeTab === 3 && (
        <Box>
          <Box display="flex" justifyContent="space-between" alignItems="center" mb={3}>
            <Typography component="h3" variant="h6">Test Variables</Typography>
            <Button
              variant="contained"
              startIcon={<AddIcon />}
              onClick={() => {
                resetVariableForm();
                setVariableDialog({ open: true, mode: 'create' });
              }}
            >
              Add Test Variable
            </Button>
          </Box>

          <Grid container spacing={3}>
            {testVariables.map((variable) => (
              <Grid item xs={12} md={6} lg={4} key={variable.id}>
                <Card>
                  <CardContent>
                    <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={2}>
                      <Typography component="h3" variant="h6">
                        {variable.name}
                      </Typography>
                      <GameChip 
                        label={variable.is_required ? "Required" : "Optional"} 
                        size="small" 
                        color={variable.is_required ? "warning" : "default"}
                      />
                    </Box>
                    
                    <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                      {variable.description || 'No description provided'}
                    </Typography>
                    
                    <Box display="flex" gap={1} sx={{ mb: 2, flexWrap: 'wrap' }}>
                      {variable.default_value && (
                        <GameChip 
                          label={`Default: ${variable.default_value}`} 
                          size="small" 
                          variant="outlined"
                        />
                      )}
                      {variable.suite_id && (
                        <GameChip 
                          label={`Suite: ${variable.suite_id}`} 
                          size="small" 
                          variant="outlined"
                        />
                      )}
                    </Box>
                    
                    <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                      <strong>Type:</strong> {variable.value_type} | <strong>Global:</strong> {variable.is_global ? 'Yes' : 'No'} | <strong>Encrypted:</strong> {variable.is_encrypted ? 'Yes' : 'No'}
                    </Typography>
                    
                    <Box display="flex" justifyContent="space-between" alignItems="center">
                      <FormControlLabel
                        control={
                          <Switch
                            checked={variable.is_required}
                            disabled
                          />
                        }
                        label={variable.is_required ? "Required" : "Optional"}
                      />
                      
                      <Box display="flex" gap={1}>
                        <GameTooltip title="View Details">
                          <IconButton
                            size="small"
                            onClick={() => setViewDialog({ open: true, data: variable, type: 'variable' })}
                          >
                            <ViewIcon />
                          </IconButton>
                        </GameTooltip>
                        
                        <GameTooltip title="Edit Variable">
                          <IconButton
                            size="small"
                            onClick={() => openEditVariable(variable)}
                          >
                            <EditIcon />
                          </IconButton>
                        </GameTooltip>
                        
                        <GameTooltip title="Delete Variable">
                          <IconButton
                            size="small"
                            color="error"
                            onClick={() => handleDeleteVariable(variable.id)}
                          >
                            <DeleteIcon />
                          </IconButton>
                        </GameTooltip>
                      </Box>
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
            ))}
          </Grid>
        </Box>
      )}

      {/* Suite Dialog */}
      <GameDialog compat open={suiteDialog.open} onClose={() => setSuiteDialog({ open: false, mode: 'create' })} maxWidth="md" fullWidth>
        <DialogTitle>{suiteDialog.mode === 'create' ? 'Create Test Suite' : 'Edit Test Suite'}</DialogTitle>
        <DialogContent>
          <Grid container spacing={2} sx={{ mt: 1 }}>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Name"
                value={suiteForm.name}
                onChange={(e) => setSuiteForm({ ...suiteForm, name: e.target.value })}
                margin="normal"
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Slug"
                value={suiteForm.slug}
                onChange={(e) => setSuiteForm({ ...suiteForm, slug: e.target.value })}
                margin="normal"
                helperText="Leave blank to auto-generate"
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Category"
                value={suiteForm.category}
                onChange={(e) => setSuiteForm({ ...suiteForm, category: e.target.value })}
                margin="normal"
              />
            </Grid>
            <Grid item xs={12}>
              <TextField
                fullWidth
                label="Description"
                value={suiteForm.description}
                onChange={(e) => setSuiteForm({ ...suiteForm, description: e.target.value })}
                margin="normal"
                multiline
                rows={3}
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Test Type"
                value={suiteForm.test_type}
                onChange={(e) => setSuiteForm({ ...suiteForm, test_type: e.target.value })}
                margin="normal"
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <FormControl fullWidth margin="normal">
                <InputLabel>Execution Mode</InputLabel>
                <Select
                  value={suiteForm.execution_mode}
                  onChange={(e) => setSuiteForm({ ...suiteForm, execution_mode: e.target.value })}
                  label="Execution Mode"
                >
                  <MenuItem value="manual">Manual</MenuItem>
                  <MenuItem value="scheduled">Scheduled</MenuItem>
                  <MenuItem value="triggered">Triggered</MenuItem>
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Schedule (CRON)"
                value={suiteForm.schedule_cron}
                onChange={(e) => setSuiteForm({ ...suiteForm, schedule_cron: e.target.value })}
                margin="normal"
                helperText="Only used for scheduled executions"
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Timeout (seconds)"
                type="number"
                value={suiteForm.timeout_seconds}
                onChange={(e) => setSuiteForm({ ...suiteForm, timeout_seconds: Number(e.target.value) || 0 })}
                margin="normal"
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Max Retries"
                type="number"
                value={suiteForm.max_retries}
                onChange={(e) => setSuiteForm({ ...suiteForm, max_retries: Number(e.target.value) || 0 })}
                margin="normal"
              />
            </Grid>
            <Grid item xs={12}>
              <FormControlLabel
                control={
                  <Switch
                    checked={suiteForm.parallel_execution}
                    onChange={(e) => setSuiteForm({ ...suiteForm, parallel_execution: e.target.checked })}
                  />
                }
                label="Parallel Execution"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={suiteForm.is_active}
                    onChange={(e) => setSuiteForm({ ...suiteForm, is_active: e.target.checked })}
                  />
                }
                label="Active"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={suiteForm.requires_agents}
                    onChange={(e) => setSuiteForm({ ...suiteForm, requires_agents: e.target.checked })}
                  />
                }
                label="Requires Agents"
              />
            </Grid>
          </Grid>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setSuiteDialog({ open: false, mode: 'create' })}>Cancel</Button>
          <Button 
            onClick={suiteDialog.mode === 'create' ? handleCreateSuite : handleUpdateSuite}
            variant="contained"
          >
            {suiteDialog.mode === 'create' ? 'Create' : 'Update'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Prompt Dialog */}
      <GameDialog compat open={promptDialog.open} onClose={() => setPromptDialog({ open: false, mode: 'create' })} maxWidth="md" fullWidth>
        <DialogTitle>{promptDialog.mode === 'create' ? 'Create Test Prompt' : 'Edit Test Prompt'}</DialogTitle>
        <DialogContent>
          <Grid container spacing={2} sx={{ mt: 1 }}>
            <Grid item xs={12} md={6}>
              <FormControl fullWidth margin="normal">
                <InputLabel>Test Suite</InputLabel>
                <Select
                  value={promptForm.suite_id ?? ''}
                  label="Test Suite"
                  onChange={(e) => {
                    const value = e.target.value;
                    setPromptForm({ ...promptForm, suite_id: value === '' ? undefined : Number(value) });
                  }}
                >
                  <MenuItem value="">
                    <em>Select suite</em>
                  </MenuItem>
                  {testSuites.map((suite) => (
                    <MenuItem key={suite.id} value={suite.id}>
                      {suite.name}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Name"
                value={promptForm.name}
                onChange={(e) => setPromptForm({ ...promptForm, name: e.target.value })}
                margin="normal"
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <FormControl fullWidth margin="normal">
                <InputLabel>Prompt Type</InputLabel>
                <Select
                  value={promptForm.prompt_type}
                  onChange={(e) => setPromptForm({ ...promptForm, prompt_type: e.target.value })}
                  label="Prompt Type"
                >
                  <MenuItem value="instruction">Instruction</MenuItem>
                  <MenuItem value="user">User</MenuItem>
                  <MenuItem value="system">System</MenuItem>
                  <MenuItem value="assistant">Assistant</MenuItem>
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12}>
              <TextField
                fullWidth
                label="Description"
                value={promptForm.description}
                onChange={(e) => setPromptForm({ ...promptForm, description: e.target.value })}
                margin="normal"
                multiline
                rows={2}
              />
            </Grid>
            <Grid item xs={12}>
              <TextField
                fullWidth
                label="Content"
                value={promptForm.content}
                onChange={(e) => setPromptForm({ ...promptForm, content: e.target.value })}
                margin="normal"
                multiline
                rows={6}
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Priority"
                type="number"
                value={promptForm.priority}
                onChange={(e) => setPromptForm({ ...promptForm, priority: Number(e.target.value) || 0 })}
                margin="normal"
              />
            </Grid>
            <Grid item xs={12}>
              <FormControlLabel
                control={
                  <Switch
                    checked={promptForm.is_active}
                    onChange={(e) => setPromptForm({ ...promptForm, is_active: e.target.checked })}
                  />
                }
                label="Active"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={promptForm.is_system_prompt}
                    onChange={(e) => setPromptForm({ ...promptForm, is_system_prompt: e.target.checked })}
                  />
                }
                label="System Prompt"
              />
            </Grid>
          </Grid>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setPromptDialog({ open: false, mode: 'create' })}>Cancel</Button>
          <Button 
            onClick={promptDialog.mode === 'create' ? handleCreatePrompt : handleUpdatePrompt}
            variant="contained"
          >
            {promptDialog.mode === 'create' ? 'Create' : 'Update'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Variable Dialog */}
      <GameDialog compat open={variableDialog.open} onClose={() => setVariableDialog({ open: false, mode: 'create' })} maxWidth="md" fullWidth>
        <DialogTitle>{variableDialog.mode === 'create' ? 'Create Test Variable' : 'Edit Test Variable'}</DialogTitle>
        <DialogContent>
          <Grid container spacing={2} sx={{ mt: 1 }}>
            <Grid item xs={12} md={6}>
              <FormControl fullWidth margin="normal">
                <InputLabel>Test Suite</InputLabel>
                <Select
                  value={variableForm.suite_id ?? ''}
                  label="Test Suite"
                  onChange={(e) => {
                    const value = e.target.value;
                    setVariableForm({ ...variableForm, suite_id: value === '' ? undefined : Number(value) });
                  }}
                >
                  <MenuItem value="">
                    <em>Select suite</em>
                  </MenuItem>
                  {testSuites.map((suite) => (
                    <MenuItem key={suite.id} value={suite.id}>
                      {suite.name}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} md={6}>
              <TextField
                fullWidth
                label="Name"
                value={variableForm.name}
                onChange={(e) => setVariableForm({ ...variableForm, name: e.target.value })}
                margin="normal"
              />
            </Grid>
            <Grid item xs={12} md={6}>
              <FormControl fullWidth margin="normal">
                <InputLabel>Value Type</InputLabel>
                <Select
                  value={variableForm.value_type}
                  onChange={(e) => setVariableForm({ ...variableForm, value_type: e.target.value })}
                  label="Value Type"
                >
                  <MenuItem value="string">String</MenuItem>
                  <MenuItem value="number">Number</MenuItem>
                  <MenuItem value="boolean">Boolean</MenuItem>
                  <MenuItem value="array">Array</MenuItem>
                  <MenuItem value="object">Object</MenuItem>
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12}>
              <TextField
                fullWidth
                label="Description"
                value={variableForm.description}
                onChange={(e) => setVariableForm({ ...variableForm, description: e.target.value })}
                margin="normal"
                multiline
                rows={2}
              />
            </Grid>
            <Grid item xs={12}>
              <TextField
                fullWidth
                label="Default Value"
                value={variableForm.default_value}
                onChange={(e) => setVariableForm({ ...variableForm, default_value: e.target.value })}
                margin="normal"
              />
            </Grid>
            <Grid item xs={12}>
              <FormControlLabel
                control={
                  <Switch
                    checked={variableForm.is_required}
                    onChange={(e) => setVariableForm({ ...variableForm, is_required: e.target.checked })}
                  />
                }
                label="Required"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={variableForm.is_global}
                    onChange={(e) => setVariableForm({ ...variableForm, is_global: e.target.checked })}
                  />
                }
                label="Global"
              />
              <FormControlLabel
                control={
                  <Switch
                    checked={variableForm.is_encrypted}
                    onChange={(e) => setVariableForm({ ...variableForm, is_encrypted: e.target.checked })}
                  />
                }
                label="Encrypted"
              />
            </Grid>
          </Grid>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setVariableDialog({ open: false, mode: 'create' })}>Cancel</Button>
          <Button 
            onClick={variableDialog.mode === 'create' ? handleCreateVariable : handleUpdateVariable}
            variant="contained"
          >
            {variableDialog.mode === 'create' ? 'Create' : 'Update'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* View Dialog */}
      <GameDialog compat open={viewDialog.open} onClose={() => setViewDialog({ open: false, data: null, type: '' })} maxWidth="md" fullWidth>
        <DialogTitle>
          {viewDialog.type === 'suite' && 'Test Suite Details'}
          {viewDialog.type === 'prompt' && 'Test Prompt Details'}
          {viewDialog.type === 'variable' && 'Test Variable Details'}
          {viewDialog.type === 'dynamic-suite' && 'Dynamic Test Suite Details'}
          {viewDialog.type === 'static-file' && 'Static Test File Details'}
          {viewDialog.type === 'execution' && 'Test Execution Results'}
        </DialogTitle>
        <DialogContent>
          {viewDialog.data && (
            <Box>
              {/* Header */}
              <Box sx={{ mb: 3 }}>
                <Typography variant="h5" gutterBottom fontWeight="medium">
                  {viewDialog.data.name}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  {viewDialog.data.description || 'No description available'}
                </Typography>
              </Box>

              {/* Test Suite Details */}
              {viewDialog.type === 'suite' && (
                <Box>
                  <Box sx={{ mb: 3, p: 2, bgcolor: 'background.default', borderRadius: 1 }}>
                    <Grid container spacing={2}>
                      {viewDialog.data.category && (
                        <Grid item xs={6} sm={4}>
                          <Typography variant="caption" color="text.secondary">Category</Typography>
                          <Typography variant="body2" fontWeight="medium">
                            {viewDialog.data.category}
                          </Typography>
                        </Grid>
                      )}
                      {viewDialog.data.test_type && (
                        <Grid item xs={6} sm={4}>
                          <Typography variant="caption" color="text.secondary">Type</Typography>
                          <Typography variant="body2" fontWeight="medium">
                            {viewDialog.data.test_type}
                          </Typography>
                        </Grid>
                      )}
                      {viewDialog.data.execution_mode && (
                        <Grid item xs={6} sm={4}>
                          <Typography variant="caption" color="text.secondary">Execution Mode</Typography>
                          <Typography variant="body2" fontWeight="medium">
                            {viewDialog.data.execution_mode}
                          </Typography>
                        </Grid>
                      )}
                      {viewDialog.data.timeout_seconds && (
                        <Grid item xs={6} sm={4}>
                          <Typography variant="caption" color="text.secondary">Timeout</Typography>
                          <Typography variant="body2" fontWeight="medium">
                            {viewDialog.data.timeout_seconds}s
                          </Typography>
                        </Grid>
                      )}
                      {viewDialog.data.is_active !== undefined && (
                        <Grid item xs={6} sm={4}>
                          <Typography variant="caption" color="text.secondary">Status</Typography>
                          <GameChip 
                            label={viewDialog.data.is_active ? 'Active' : 'Inactive'} 
                            color={viewDialog.data.is_active ? 'success' : 'default'}
                            size="small"
                          />
                        </Grid>
                      )}
                    </Grid>
                  </Box>

                  {/* Raw Data */}
                  <Box sx={{ mt: 3 }}>
                    <Typography variant="caption" color="text.secondary" display="block" gutterBottom>
                      Complete Data:
                    </Typography>
                    <Box sx={{
                      bgcolor: 'background.paper',
                      border: '1px solid',
                      borderColor: 'divider',
                      p: 1.5,
                      borderRadius: 1,
                      maxHeight: '300px',
                      overflow: 'auto'
                    }}>
                      <Box component="pre" sx={{
                        m: 0,
                        fontFamily: 'monospace',
                        fontSize: '0.75rem',
                        whiteSpace: 'pre-wrap',
                        wordBreak: 'break-word'
                      }}>
                        {JSON.stringify(viewDialog.data, null, 2)}
                      </Box>
                    </Box>
                  </Box>
                </Box>
              )}

              {/* Test Prompt Details */}
              {viewDialog.type === 'prompt' && (
                <Box>
                  {/* Prompt Info */}
                  <Box sx={{ mb: 3, p: 2, bgcolor: 'background.default', borderRadius: 1 }}>
                    <Grid container spacing={2}>
                      <Grid item xs={12}>
                        <Typography variant="caption" color="text.secondary">Prompt Key</Typography>
                        <Typography variant="body2" fontFamily="monospace" fontWeight="medium">
                          {viewDialog.data.key || viewDialog.data.prompt_key}
                        </Typography>
                      </Grid>
                      {viewDialog.data.category && (
                        <Grid item xs={6}>
                          <Typography variant="caption" color="text.secondary">Category</Typography>
                          <GameChip label={viewDialog.data.category} size="small" variant="outlined" />
                        </Grid>
                      )}
                      {viewDialog.data.is_active !== undefined && (
                        <Grid item xs={6}>
                          <Typography variant="caption" color="text.secondary">Status</Typography>
                          <GameChip 
                            label={viewDialog.data.is_active ? 'Active' : 'Inactive'} 
                            color={viewDialog.data.is_active ? 'success' : 'default'}
                            size="small"
                          />
                        </Grid>
                      )}
                    </Grid>
                  </Box>

                  {/* Prompt Content */}
                  {viewDialog.data.content && (
                    <Box sx={{ mb: 3 }}>
                      <Typography variant="subtitle2" gutterBottom>
                        Prompt Content
                      </Typography>
                      <Box sx={{
                        bgcolor: 'background.paper',
                        border: '1px solid',
                        borderColor: 'divider',
                        p: 2,
                        borderRadius: 1,
                        maxHeight: '400px',
                        overflow: 'auto'
                      }}>
                        <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>
                          {viewDialog.data.content}
                        </Typography>
                      </Box>
                    </Box>
                  )}

                  {/* Metadata */}
                  {viewDialog.data.metadata && Object.keys(viewDialog.data.metadata).length > 0 && (
                    <Box sx={{ mt: 3 }}>
                      <Typography variant="subtitle2" gutterBottom>
                        Metadata
                      </Typography>
                      <Box sx={{
                        bgcolor: 'background.paper',
                        border: '1px solid',
                        borderColor: 'divider',
                        p: 1.5,
                        borderRadius: 1
                      }}>
                        <Box component="pre" sx={{
                          m: 0,
                          fontFamily: 'monospace',
                          fontSize: '0.75rem',
                          whiteSpace: 'pre-wrap',
                          wordBreak: 'break-word'
                        }}>
                          {JSON.stringify(viewDialog.data.metadata, null, 2)}
                        </Box>
                      </Box>
                    </Box>
                  )}
                </Box>
              )}

              {/* Test Variable Details */}
              {viewDialog.type === 'variable' && (
                <Box>
                  {/* Variable Info */}
                  <Box sx={{ mb: 3, p: 2, bgcolor: 'background.default', borderRadius: 1 }}>
                    <Grid container spacing={2}>
                      <Grid item xs={12} sm={6}>
                        <Typography variant="caption" color="text.secondary">Variable Key</Typography>
                        <Typography variant="body2" fontFamily="monospace" fontWeight="medium">
                          {viewDialog.data.key || viewDialog.data.variable_key}
                        </Typography>
                      </Grid>
                      <Grid item xs={12} sm={6}>
                        <Typography variant="caption" color="text.secondary">Type</Typography>
                        <GameChip 
                          label={viewDialog.data.value_type || 'string'} 
                          size="small" 
                          color="primary"
                          variant="outlined"
                        />
                      </Grid>
                      {viewDialog.data.is_secret !== undefined && (
                        <Grid item xs={6}>
                          <Typography variant="caption" color="text.secondary">Secret</Typography>
                          <GameChip 
                            label={viewDialog.data.is_secret ? 'Yes' : 'No'} 
                            color={viewDialog.data.is_secret ? 'warning' : 'default'}
                            size="small"
                          />
                        </Grid>
                      )}
                      {viewDialog.data.is_active !== undefined && (
                        <Grid item xs={6}>
                          <Typography variant="caption" color="text.secondary">Status</Typography>
                          <GameChip 
                            label={viewDialog.data.is_active ? 'Active' : 'Inactive'} 
                            color={viewDialog.data.is_active ? 'success' : 'default'}
                            size="small"
                          />
                        </Grid>
                      )}
                    </Grid>
                  </Box>

                  {/* Variable Value */}
                  <Box sx={{ mb: 3 }}>
                    <Typography variant="subtitle2" gutterBottom>
                      Value
                    </Typography>
                    <Box sx={{
                      bgcolor: 'background.paper',
                      border: '1px solid',
                      borderColor: 'divider',
                      p: 2,
                      borderRadius: 1
                    }}>
                      {viewDialog.data.is_secret ? (
                        <Typography variant="body2" color="text.secondary" fontStyle="italic">
                          ••••••••••••••••
                        </Typography>
                      ) : (
                        <Typography variant="body2" fontFamily="monospace">
                          {typeof viewDialog.data.value === 'object' 
                            ? JSON.stringify(viewDialog.data.value, null, 2)
                            : String(viewDialog.data.value || 'null')}
                        </Typography>
                      )}
                    </Box>
                  </Box>

                  {/* Default Value */}
                  {viewDialog.data.default_value !== undefined && (
                    <Box sx={{ mb: 3 }}>
                      <Typography variant="subtitle2" gutterBottom>
                        Default Value
                      </Typography>
                      <Box sx={{
                        bgcolor: 'background.default',
                        border: '1px solid',
                        borderColor: 'divider',
                        p: 2,
                        borderRadius: 1
                      }}>
                        <Typography variant="body2" fontFamily="monospace">
                          {typeof viewDialog.data.default_value === 'object' 
                            ? JSON.stringify(viewDialog.data.default_value, null, 2)
                            : String(viewDialog.data.default_value)}
                        </Typography>
                      </Box>
                    </Box>
                  )}
                </Box>
              )}
              
              {(viewDialog.type === 'dynamic-suite' || viewDialog.type === 'static-file') && (
                <Box>
                  {/* Test Suite Info Card */}
                  <Box sx={{ mb: 3, p: 2, bgcolor: 'background.default', borderRadius: 1 }}>
                    <Grid container spacing={2}>
                      <Grid item xs={12}>
                        <Typography variant="caption" color="text.secondary">Path</Typography>
                        <Typography variant="body2" fontFamily="monospace" sx={{ 
                          bgcolor: 'background.paper', 
                          p: 1, 
                          borderRadius: 0.5,
                          border: '1px solid',
                          borderColor: 'divider'
                        }}>
                          {viewDialog.data.path}
                        </Typography>
                      </Grid>
                      
                      {/* Only show test count for actual test files (not database configs) */}
                      {viewDialog.data.is_test_file && (
                        <Grid item xs={6}>
                          <Typography variant="caption" color="text.secondary">Tests Found</Typography>
                          <Typography component="h3" variant="h6" color="primary.main">
                            {viewDialog.data.tests?.length || 0}
                          </Typography>
                        </Grid>
                      )}
                      
                      {/* For database test suites, show type instead */}
                      {!viewDialog.data.is_test_file && (
                        <Grid item xs={6}>
                          <Typography variant="caption" color="text.secondary">Type</Typography>
                          <GameChip label="Configuration-Based" size="small" color="primary" />
                        </Grid>
                      )}
                      
                      <Grid item xs={6}>
                        <Typography variant="caption" color="text.secondary">Markers</Typography>
                        <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap', mt: 0.5 }}>
                          {viewDialog.data.markers?.map((marker: string, idx: number) => (
                            <GameChip key={idx} label={marker} size="small" variant="outlined" />
                          ))}
                          {(!viewDialog.data.markers || viewDialog.data.markers.length === 0) && (
                            <Typography variant="body2" color="text.secondary">None</Typography>
                          )}
                        </Box>
                      </Grid>
                    </Grid>
                  </Box>

                  {/* Test Details */}
                  {viewDialog.data.tests && viewDialog.data.tests.length > 0 && (
                    <Box>
                      <Typography variant="subtitle1" gutterBottom sx={{ mt: 2, mb: 1 }}>
                        Test Details
                      </Typography>
                      <Box sx={{ border: '1px solid', borderColor: 'divider', borderRadius: 1, overflow: 'hidden' }}>
                        {viewDialog.data.tests.map((test: any, idx: number) => (
                          <Box
                            key={idx}
                            sx={{
                              p: 2,
                              borderBottom: idx < viewDialog.data.tests.length - 1 ? '1px solid' : 'none',
                              borderColor: 'divider',
                              bgcolor: 'background.paper'
                            }}
                          >
                            <Typography variant="body2" fontWeight="medium" gutterBottom>
                              {test}
                            </Typography>
                          </Box>
                        ))}
                      </Box>
                    </Box>
                  )}

                  {/* Raw Data (Collapsible) */}
                  <Box sx={{ mt: 3 }}>
                    <Typography variant="caption" color="text.secondary" display="block" gutterBottom>
                      Raw Data (for debugging):
                    </Typography>
                    <Box sx={{
                      bgcolor: 'background.paper',
                      border: '1px solid',
                      borderColor: 'divider',
                      p: 1.5,
                      borderRadius: 1,
                      maxHeight: '200px',
                      overflow: 'auto'
                    }}>
                      <Box component="pre" sx={{
                        m: 0,
                        fontFamily: 'monospace',
                        fontSize: '0.7rem',
                        whiteSpace: 'pre-wrap',
                        wordBreak: 'break-word'
                      }}>
                        {JSON.stringify(viewDialog.data, null, 2)}
                      </Box>
                    </Box>
                  </Box>
                </Box>
              )}
              
              {viewDialog.type === 'execution' && viewDialog.data.test_results && (
                <Box>
                  {/* Copy Full Output Button */}
                  <Box sx={{ mb: 2, display: 'flex', justifyContent: 'flex-end' }}>
                    <Button
                      variant="outlined"
                      size="small"
                      startIcon={<FileCopyIcon />}
                      onClick={() => {
                        const fullOutput = JSON.stringify(viewDialog.data, null, 2);
                        navigator.clipboard.writeText(fullOutput).then(() => {
                          // Could add a snackbar notification here
                          console.log('Test output copied to clipboard');
                        });
                      }}
                    >
                      Copy Full Test Output
                    </Button>
                  </Box>

                  {/* Execution Summary */}
                  <Box sx={{ mb: 3, p: 2, bgcolor: 'background.default', borderRadius: 1 }}>
                    <Grid container spacing={2}>
                      <Grid item xs={6} sm={3}>
                        <Typography variant="caption" color="text.secondary">Status</Typography>
                        <Typography variant="body1" fontWeight="bold">
                          {viewDialog.data.status}
                        </Typography>
                      </Grid>
                      <Grid item xs={6} sm={3}>
                        <Typography variant="caption" color="text.secondary">Duration</Typography>
                        <Typography variant="body1" fontWeight="bold">
                          {viewDialog.data.duration_seconds?.toFixed(3)}s
                        </Typography>
                      </Grid>
                      <Grid item xs={6} sm={3}>
                        <Typography variant="caption" color="text.secondary">Passed</Typography>
                        <Typography variant="body1" fontWeight="bold" color="success.main">
                          {viewDialog.data.success_count}
                        </Typography>
                      </Grid>
                      <Grid item xs={6} sm={3}>
                        <Typography variant="caption" color="text.secondary">Failed</Typography>
                        <Typography variant="body1" fontWeight="bold" color="error.main">
                          {viewDialog.data.failure_count}
                        </Typography>
                      </Grid>
                    </Grid>
                  </Box>

                  {/* Individual Test Results */}
                  <Typography variant="subtitle1" gutterBottom sx={{ mt: 2, mb: 1 }}>
                    Individual Test Results
                  </Typography>
                  <Box sx={{ border: '1px solid', borderColor: 'divider', borderRadius: 1, overflow: 'hidden' }}>
                    {viewDialog.data.test_results.map((test: any, idx: number) => (
                      <Box
                        key={idx}
                        sx={{
                          p: 2,
                          borderBottom: idx < viewDialog.data.test_results.length - 1 ? '1px solid' : 'none',
                          borderColor: 'divider',
                          bgcolor: test.status === 'passed' ? 'success.50' : test.status === 'failed' ? 'error.50' : 'background.paper'
                        }}
                      >
                        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
                          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                            {test.status === 'passed' ? (
                              <CheckCircleIcon color="success" fontSize="small" />
                            ) : (
                              <ErrorIcon color="error" fontSize="small" />
                            )}
                            <Typography variant="body1" fontWeight="medium">
                              {test.test_name}
                            </Typography>
                          </Box>
                          <GameChip
                            label={`${(test.duration * 1000).toFixed(2)}ms`}
                            size="small"
                            variant="outlined"
                          />
                        </Box>
                        
                        {test.error && (
                          <Alert severity="error" sx={{ mt: 1, mb: 1 }}>
                            {test.error}
                          </Alert>
                        )}
                        
                        {test.result && (
                          <Box sx={{
                            mt: 1,
                            p: 1.5,
                            bgcolor: 'background.paper',
                            borderRadius: 1,
                            border: '1px solid',
                            borderColor: 'divider'
                          }}>
                            <Typography variant="caption" color="text.secondary" display="block" gutterBottom>
                              Result:
                            </Typography>
                            <Box component="pre" sx={{
                              m: 0,
                              fontFamily: 'monospace',
                              fontSize: '0.75rem',
                              whiteSpace: 'pre-wrap',
                              wordBreak: 'break-word'
                            }}>
                              {JSON.stringify(test.result, null, 2)}
                            </Box>
                          </Box>
                        )}
                      </Box>
                    ))}
                  </Box>
                </Box>
              )}
              
              {viewDialog.type !== 'execution' && (
                <Box sx={{ 
                  backgroundColor: 'background.paper',
                  border: '1px solid',
                  borderColor: 'divider',
                  p: 2,
                  borderRadius: 1,
                  fontFamily: 'monospace',
                  fontSize: '0.875rem',
                  overflow: 'auto',
                  maxHeight: '300px'
                }}>
                  {JSON.stringify(viewDialog.data, null, 2)}
                </Box>
              )}
            </Box>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setViewDialog({ open: false, data: null, type: '' })}>Close</Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
} 