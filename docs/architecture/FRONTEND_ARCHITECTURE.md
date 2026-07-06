# LaborForge Frontend Architecture Documentation

## Overview

The LaborForge frontend is built with React 18, TypeScript, and Material-UI (MUI), providing a modern, responsive interface for managing AI agents, conversations, and analytics.

## Technology Stack

### Core Technologies
- **React 18**: Component-based UI library
- **TypeScript**: Type-safe JavaScript
- **Material-UI (MUI)**: Component library and design system
- **Vite**: Build tool and development server
- **React Router**: Client-side routing
- **React Query**: Server state management
- **Axios**: HTTP client

### Development Tools
- **ESLint**: Code linting
- **Prettier**: Code formatting
- **Vitest**: Unit testing
- **Playwright**: E2E testing

## Project Structure

```
frontend/
├── src/
│   ├── api/                    # API client and types
│   │   ├── index.ts           # Main API client
│   │   └── content.ts         # Content API functions
│   ├── components/            # Reusable UI components
│   │   ├── ChatWindow.tsx     # Chat interface
│   │   ├── Dashboard.tsx      # Analytics dashboard
│   │   ├── AgentForm.tsx      # Agent management
│   │   ├── JsonEditor.tsx     # Advanced JSON editor
│   │   └── ...               # Other components
│   ├── pages/                 # Page components
│   │   ├── DashboardPage.tsx  # Main dashboard
│   │   ├── ChatPage.tsx       # Chat interface
│   │   ├── AgentsPage.tsx     # Agent management
│   │   ├── ToolManagementPage.tsx # Tool configuration
│   │   └── ...               # Other pages
│   ├── types/                 # TypeScript type definitions
│   │   ├── index.ts          # Main types
│   │   └── chat.ts           # Chat-specific types
│   ├── utils/                 # Utility functions
│   │   ├── agents.ts         # Agent utilities
│   │   ├── dateTime.ts       # Date/time utilities
│   │   └── errorHandling.ts  # Error handling
│   ├── constants/             # Application constants
│   │   ├── capabilities.ts   # Agent capabilities
│   │   └── tools.ts          # Tool definitions
│   ├── App.tsx               # Main application component
│   ├── main.tsx              # Application entry point
│   └── index.css             # Global styles
├── public/                   # Static assets
├── package.json              # Dependencies and scripts
├── vite.config.ts           # Vite configuration
└── tsconfig.json            # TypeScript configuration
```

## Core Components

### 1. Application Structure

#### App.tsx
Main application component with routing and global providers.

```typescript
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ThemeProvider } from '@mui/material/styles';
import { CssBaseline } from '@mui/material';

const App = () => {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: 1,
        refetchOnWindowFocus: false,
      },
    },
  });

  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>
        <CssBaseline />
        <BrowserRouter>
          <EcosystemProvider>
            <Routes>
              <Route path="/" element={<LandingPage />} />
              <Route path="/login" element={<LoginPage />} />
              <Route path="/dashboard" element={<DashboardPage />} />
              <Route path="/chat" element={<ChatPage />} />
              <Route path="/agents" element={<AgentsPage />} />
              <Route path="/ecosystem/:slug/tools" element={<ToolManagementPage />} />
              {/* Other routes */}
            </Routes>
          </EcosystemProvider>
        </BrowserRouter>
      </ThemeProvider>
    </QueryClientProvider>
  );
};
```

### 2. Advanced JSON Editor Component

#### JsonEditor.tsx
A sophisticated JSON editor component with validation, formatting, and user-friendly features.

**Key Features**:
- **Real-time Validation**: Instant JSON validation with visual indicators
- **Format/Beautify**: Automatic JSON formatting with manual format button
- **Reset Functionality**: Reset to default values
- **Visual Feedback**: Success/error indicators and helpful messages
- **Customizable**: Configurable height, labels, and placeholders
- **TypeScript Support**: Full TypeScript integration with proper types

```typescript
interface JsonEditorProps {
  value: string | object
  onChange: (value: string) => void
  label?: string
  placeholder?: string
  error?: string
  disabled?: boolean
  minHeight?: number
  maxHeight?: number
}

const JsonEditor: React.FC<JsonEditorProps> = ({
  value,
  onChange,
  label = 'JSON Configuration',
  placeholder = 'Enter JSON configuration...',
  error,
  disabled = false,
  minHeight = 200,
  maxHeight = 400
}) => {
  const [jsonString, setJsonString] = useState('')
  const [isValid, setIsValid] = useState(true)
  const [validationError, setValidationError] = useState('')
  const [isFormatted, setIsFormatted] = useState(false)

  // Validation and formatting logic
  const validateAndUpdate = (newValue: string) => {
    setJsonString(newValue)
    try {
      if (newValue.trim() === '') {
        setIsValid(true)
        setValidationError('')
        onChange('{}')
        return
      }
      const parsed = JSON.parse(newValue)
      setIsValid(true)
      setValidationError('')
      onChange(JSON.stringify(parsed))
    } catch (err) {
      setIsValid(false)
      setValidationError('Invalid JSON format')
    }
  }

  const formatJson = () => {
    try {
      const parsed = JSON.parse(jsonString)
      const formatted = JSON.stringify(parsed, null, 2)
      setJsonString(formatted)
      setIsFormatted(true)
      onChange(JSON.stringify(parsed))
    } catch (err) {
      setValidationError('Cannot format invalid JSON')
    }
  }

  const resetToDefault = () => {
    const defaultValue = '{}'
    setJsonString(defaultValue)
    setIsValid(true)
    setValidationError('')
    setIsFormatted(true)
    onChange(defaultValue)
  }

  return (
    <Box>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
        <Typography variant="subtitle2" color="text.secondary">
          {label}
        </Typography>
        <Box sx={{ display: 'flex', gap: 1 }}>
          <Tooltip title="Format JSON">
            <IconButton 
              size="small" 
              onClick={formatJson}
              disabled={disabled || !isValid}
            >
              <FormatIcon />
            </IconButton>
          </Tooltip>
          <Tooltip title="Reset to default">
            <IconButton 
              size="small" 
              onClick={resetToDefault}
              disabled={disabled}
            >
              <RefreshIcon />
            </IconButton>
          </Tooltip>
          {isValid ? (
            <ValidIcon color="success" fontSize="small" />
          ) : (
            <ErrorIcon color="error" fontSize="small" />
          )}
        </Box>
      </Box>
      
      <Paper 
        variant="outlined" 
        sx={{ 
          borderColor: isValid ? 'divider' : 'error.main',
          '&:hover': {
            borderColor: isValid ? 'primary.main' : 'error.main'
          }
        }}
      >
        <TextField
          multiline
          fullWidth
          value={jsonString}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => validateAndUpdate(e.target.value)}
          placeholder={placeholder}
          disabled={disabled}
          error={!isValid}
          variant="standard"
          InputProps={{
            disableUnderline: true,
            style: {
              fontFamily: 'monospace',
              fontSize: '14px',
              lineHeight: '1.5',
              padding: '16px'
            }
          }}
          sx={{
            minHeight: minHeight,
            maxHeight: maxHeight,
            '& .MuiInputBase-root': {
              minHeight: minHeight,
              maxHeight: maxHeight,
              overflow: 'auto'
            }
          }}
        />
      </Paper>
      
      {validationError && (
        <Alert severity="error" sx={{ mt: 1 }}>
          {validationError}
        </Alert>
      )}
      
      {error && (
        <Alert severity="error" sx={{ mt: 1 }}>
          {error}
        </Alert>
      )}
      
      {!isFormatted && isValid && (
        <Alert severity="info" sx={{ mt: 1 }}>
          Click the format button to properly format the JSON
        </Alert>
      )}
    </Box>
  )
}
```

**Usage Examples**:
```typescript
// Tool Configuration
<JsonEditor
  value={config.config_data || {}}
  onChange={(value) => setConfig(prev => ({ ...prev, config_data: JSON.parse(value) }))}
  label="Tool Configuration"
  placeholder="Enter tool-specific configuration settings..."
  minHeight={200}
  maxHeight={400}
/>

// Usage Limits
<JsonEditor
  value={config.usage_limits || {}}
  onChange={(value) => setConfig(prev => ({ ...prev, usage_limits: JSON.parse(value) }))}
  label="Usage Limits"
  placeholder="Enter rate limiting and usage restrictions..."
  minHeight={200}
  maxHeight={400}
/>
```

### 3. Tool Management System

#### ToolManagementPage.tsx
Comprehensive tool management interface with configuration, testing, and analytics.

**Key Features**:
- **Tool Configuration**: Advanced JSON editor for tool settings
- **System Tool Toggle**: Admin-only tool restrictions
- **Tool Testing**: Test tool functionality directly
- **Analytics Integration**: Tool usage analytics and insights
- **Ecosystem Isolation**: Tool configurations per ecosystem

```typescript
export default function ToolManagementPage() {
  const { ecosystem } = useEcosystem()
  const [tools, setTools] = useState<EcosystemToolConfig[]>([])
  const [selectedTool, setSelectedTool] = useState<EcosystemToolConfig | null>(null)
  const [configDialogOpen, setConfigDialogOpen] = useState(false)

  const loadTools = async () => {
    try {
      const response = await api.get(`/api/ecosystems/${ecosystem?.slug}/tools`)
      setTools(response.data)
    } catch (error) {
      console.error('Error loading tools:', error)
    }
  }

  const handleToolToggle = async (tool: EcosystemToolConfig) => {
    try {
      await api.put(`/api/ecosystems/${ecosystem?.slug}/tools/${tool.tool_id}/toggle`)
      await loadTools()
    } catch (error) {
      console.error('Error toggling tool:', error)
    }
  }

  const handleSystemToolToggle = async (toolId: string, isRestricted: boolean) => {
    try {
      await api.put(`/api/tools/registry/${toolId}/settings`, {
        ecosystem_restricted: isRestricted
      })
      await loadTools()
    } catch (error) {
      console.error('Error updating tool settings:', error)
    }
  }

  return (
    <Box sx={{ p: 3 }}>
      <Typography variant="h4" gutterBottom>
        Tool Management
      </Typography>
      
      <Grid container spacing={3}>
        {tools.map((tool) => (
          <Grid item xs={12} md={6} lg={4} key={tool.tool_id}>
            <Card>
              <CardContent>
                <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <Typography variant="h6">{tool.display_name}</Typography>
                  <Switch
                    checked={tool.is_enabled}
                    onChange={() => handleToolToggle(tool)}
                  />
                </Box>
                
                <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                  {tool.description}
                </Typography>
                
                {/* System Tool Toggle - Only show for admin ecosystem */}
                {ecosystem?.id === 1 && (
                  <FormControlLabel
                    control={
                      <Switch
                        checked={tool.ecosystem_restricted || false}
                        onChange={(e) => {
                          handleSystemToolToggle(tool.tool_id, e.target.checked);
                        }}
                      />
                    }
                    label="Restrict to admin ecosystem only (System Tool)"
                    sx={{ mb: 2 }}
                  />
                )}
                
                <Box sx={{ display: 'flex', gap: 1 }}>
                  <Button
                    variant="outlined"
                    size="small"
                    onClick={() => {
                      setSelectedTool(tool);
                      setConfigDialogOpen(true);
                    }}
                  >
                    Configure
                  </Button>
                  <Button
                    variant="outlined"
                    size="small"
                    onClick={() => handleTestTool(tool)}
                  >
                    Test
                  </Button>
                </Box>
              </CardContent>
            </Card>
          </Grid>
        ))}
      </Grid>
      
      {/* Tool Configuration Dialog */}
      {selectedTool && (
        <ToolConfigurationForm
          tool={selectedTool}
          onSave={handleSaveConfiguration}
          open={configDialogOpen}
          onClose={() => setConfigDialogOpen(false)}
        />
      )}
    </Box>
  )
}
```

#### ToolConfigurationForm.tsx
Advanced tool configuration form with JSON editors and prompt management.

```typescript
function ToolConfigurationForm({ tool, onSave, open, onClose }: ToolConfigurationFormProps) {
  const [config, setConfig] = useState({
    config_data: tool.config_data || {},
    usage_limits: tool.usage_limits || {},
    api_keys: tool.api_keys || {}
  })
  
  const [prompts, setPrompts] = useState({
    when_to_use_prompt: tool.when_to_use_prompt || '',
    how_to_use_prompt: tool.how_to_use_prompt || '',
    system_prompt_addition: tool.system_prompt_addition || ''
  })

  const handleSave = () => {
    onSave({
      tool_id: tool.tool_id,
      config_data: config.config_data,
      usage_limits: config.usage_limits,
      api_keys: config.api_keys,
      when_to_use_prompt: prompts.when_to_use_prompt,
      how_to_use_prompt: prompts.how_to_use_prompt,
      system_prompt_addition: prompts.system_prompt_addition
    })
    onClose()
  }

  return (
    <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle>Configure {tool.display_name}</DialogTitle>
      <DialogContent>
        <Box sx={{ mt: 2 }}>
          {/* Prompts Section */}
          <Accordion>
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Typography variant="h6">Tool Prompts</Typography>
            </AccordionSummary>
            <AccordionDetails>
              <Grid container spacing={2}>
                <Grid item xs={12}>
                  <TextField
                    fullWidth
                    multiline
                    rows={3}
                    label="When to Use This Tool"
                    value={prompts.when_to_use_prompt}
                    onChange={(e) => setPrompts(prev => ({ ...prev, when_to_use_prompt: e.target.value }))}
                    helperText="Instructions for when the agent should use this tool"
                  />
                </Grid>
                <Grid item xs={12}>
                  <TextField
                    fullWidth
                    multiline
                    rows={3}
                    label="How to Use This Tool"
                    value={prompts.how_to_use_prompt}
                    onChange={(e) => setPrompts(prev => ({ ...prev, how_to_use_prompt: e.target.value }))}
                    helperText="Instructions for how to use this tool effectively"
                  />
                </Grid>
                <Grid item xs={12}>
                  <TextField
                    fullWidth
                    multiline
                    rows={2}
                    label="System Prompt Addition"
                    value={prompts.system_prompt_addition}
                    onChange={(e) => setPrompts(prev => ({ ...prev, system_prompt_addition: e.target.value }))}
                    helperText="Additional text to add to the system prompt when this tool is enabled"
                  />
                </Grid>
              </Grid>
            </AccordionDetails>
          </Accordion>

          {/* Configuration Section */}
          <Accordion>
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Typography variant="h6">Configuration</Typography>
            </AccordionSummary>
            <AccordionDetails>
              <JsonEditor
                value={config.config_data || {}}
                onChange={(value) => setConfig(prev => ({ ...prev, config_data: JSON.parse(value) }))}
                label="Tool Configuration"
                placeholder="Enter tool-specific configuration settings..."
                minHeight={200}
                maxHeight={400}
              />
            </AccordionDetails>
          </Accordion>

          {/* Usage Limits Section */}
          <Accordion>
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Typography variant="h6">Usage Limits</Typography>
            </AccordionSummary>
            <AccordionDetails>
              <JsonEditor
                value={config.usage_limits || {}}
                onChange={(value) => setConfig(prev => ({ ...prev, usage_limits: JSON.parse(value) }))}
                label="Usage Limits"
                placeholder="Enter rate limiting and usage restrictions..."
                minHeight={200}
                maxHeight={400}
              />
            </AccordionDetails>
          </Accordion>
        </Box>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button onClick={handleSave} variant="contained">
          Save Configuration
        </Button>
      </DialogActions>
    </Dialog>
  )
}
```

### 4. API Integration

#### API Client (`api/index.ts`)
Enhanced API client with tool management endpoints.

```typescript
// Tool Management API calls
export const getEcosystemTools = (ecosystemSlug: string) =>
  api.get<EcosystemToolConfig[]>(`/api/ecosystems/${ecosystemSlug}/tools`)

export const updateToolConfiguration = (ecosystemSlug: string, toolId: string, config: ToolConfigRequest) =>
  api.put<{ message: string }>(`/api/ecosystems/${ecosystemSlug}/tools/${toolId}/config`, config)

export const toggleTool = (ecosystemSlug: string, toolId: string) =>
  api.put<{ message: string }>(`/api/ecosystems/${ecosystemSlug}/tools/${toolId}/toggle`)

export const testTool = (ecosystemSlug: string, toolId: string) =>
  api.post<{ result: string }>(`/api/ecosystems/${ecosystemSlug}/tools/${toolId}/test`)

export const updateToolRegistrySettings = (toolId: string, settings: Record<string, any>) =>
  api.put<{ message: string }>(`/api/tools/registry/${toolId}/settings`, settings)
```

### 5. Type Definitions

#### Tool Types (`types/index.ts`)
Comprehensive type definitions for tool management.

```typescript
export interface EcosystemToolConfig {
  id: number
  ecosystem_id: number
  tool_id: string
  tool_name: string
  display_name: string
  description: string
  is_enabled: boolean
  ecosystem_restricted?: boolean
  api_key?: string
  api_keys: Record<string, any>
  config_data: Record<string, any>
  usage_limits: Record<string, any>
  when_to_use_prompt?: string
  how_to_use_prompt?: string
  system_prompt_addition?: string
  created_at: string
  updated_at: string
}

export interface ToolConfigRequest {
  tool_id: string
  config_data: Record<string, any>
  usage_limits: Record<string, any>
  api_keys: Record<string, any>
  when_to_use_prompt: string
  how_to_use_prompt: string
  system_prompt_addition: string
}

export interface ToolRegistrySettings {
  ecosystem_restricted?: boolean
  permission_level?: string
  display_name?: string
  description?: string
}
```

## State Management

### 1. React Query Integration
Efficient server state management with caching and synchronization.

```typescript
// Tool management queries
export const useEcosystemTools = (ecosystemSlug: string) => {
  return useQuery({
    queryKey: ['ecosystem-tools', ecosystemSlug],
    queryFn: () => getEcosystemTools(ecosystemSlug),
    enabled: !!ecosystemSlug
  })
}

// Tool configuration mutations
export const useUpdateToolConfig = () => {
  const queryClient = useQueryClient()
  
  return useMutation({
    mutationFn: ({ ecosystemSlug, toolId, config }: {
      ecosystemSlug: string
      toolId: string
      config: ToolConfigRequest
    }) => updateToolConfiguration(ecosystemSlug, toolId, config),
    onSuccess: (_, { ecosystemSlug }) => {
      queryClient.invalidateQueries(['ecosystem-tools', ecosystemSlug])
    }
  })
}
```

### 2. Local State Management
Component-level state management for forms and UI interactions.

```typescript
// Form state management
const [config, setConfig] = useState({
  config_data: {},
  usage_limits: {},
  api_keys: {}
})

const [prompts, setPrompts] = useState({
  when_to_use_prompt: '',
  how_to_use_prompt: '',
  system_prompt_addition: ''
})

// Validation state
const [isValid, setIsValid] = useState(true)
const [validationErrors, setValidationErrors] = useState<string[]>([])
```

## Error Handling

### 1. API Error Handling
Comprehensive error handling for tool management operations.

```typescript
const handleSaveConfiguration = async (config: ToolConfigRequest) => {
  try {
    await updateToolConfiguration(ecosystem?.slug!, selectedTool!.tool_id, config)
    toast.success('Tool configuration saved successfully')
    setConfigDialogOpen(false)
  } catch (error) {
    console.error('Error saving tool configuration:', error)
    toast.error('Failed to save tool configuration')
  }
}

const handleSystemToolToggle = async (toolId: string, isRestricted: boolean) => {
  try {
    await updateToolRegistrySettings(toolId, { ecosystem_restricted: isRestricted })
    toast.success('Tool settings updated successfully')
    await loadTools()
  } catch (error) {
    console.error('Error updating tool settings:', error)
    toast.error('Failed to update tool settings')
  }
}
```

### 2. Validation Error Handling
Real-time validation with user-friendly error messages.

```typescript
const validateJson = (jsonString: string): boolean => {
  try {
    JSON.parse(jsonString)
    return true
  } catch (error) {
    return false
  }
}

const handleJsonChange = (value: string, field: string) => {
  if (validateJson(value)) {
    setConfig(prev => ({ ...prev, [field]: JSON.parse(value) }))
    setValidationErrors(prev => prev.filter(err => !err.includes(field)))
  } else {
    setValidationErrors(prev => [...prev, `${field} contains invalid JSON`])
  }
}
```

## Performance Optimization

### 1. Component Optimization
Efficient rendering and state management.

```typescript
// Memoized components
const ToolCard = React.memo(({ tool, onToggle, onConfigure }: ToolCardProps) => {
  return (
    <Card>
      <CardContent>
        {/* Tool card content */}
      </CardContent>
    </Card>
  )
})

// Optimized re-renders
const useToolConfig = (toolId: string) => {
  return useMemo(() => {
    return tools.find(tool => tool.tool_id === toolId)
  }, [tools, toolId])
}
```

### 2. Data Fetching Optimization
Efficient data loading and caching strategies.

```typescript
// Optimized queries
export const useEcosystemTools = (ecosystemSlug: string) => {
  return useQuery({
    queryKey: ['ecosystem-tools', ecosystemSlug],
    queryFn: () => getEcosystemTools(ecosystemSlug),
    enabled: !!ecosystemSlug,
    staleTime: 5 * 60 * 1000, // 5 minutes
    cacheTime: 10 * 60 * 1000, // 10 minutes
  })
}

// Optimistic updates
const useToggleTool = () => {
  const queryClient = useQueryClient()
  
  return useMutation({
    mutationFn: ({ ecosystemSlug, toolId }: { ecosystemSlug: string, toolId: string }) =>
      toggleTool(ecosystemSlug, toolId),
    onMutate: async ({ ecosystemSlug, toolId }) => {
      await queryClient.cancelQueries(['ecosystem-tools', ecosystemSlug])
      
      const previousTools = queryClient.getQueryData(['ecosystem-tools', ecosystemSlug])
      
      queryClient.setQueryData(['ecosystem-tools', ecosystemSlug], (old: any) =>
        old?.map((tool: any) =>
          tool.tool_id === toolId ? { ...tool, is_enabled: !tool.is_enabled } : tool
        )
      )
      
      return { previousTools }
    },
    onError: (err, variables, context) => {
      if (context?.previousTools) {
        queryClient.setQueryData(['ecosystem-tools', variables.ecosystemSlug], context.previousTools)
      }
    },
    onSettled: (data, error, variables) => {
      queryClient.invalidateQueries(['ecosystem-tools', variables.ecosystemSlug])
    }
  })
}
```

## Security Considerations

### 1. Input Validation
Comprehensive validation for all user inputs.

```typescript
// JSON validation
const validateJsonInput = (input: string): boolean => {
  try {
    const parsed = JSON.parse(input)
    return typeof parsed === 'object' && parsed !== null
  } catch {
    return false
  }
}

// API key validation
const validateApiKey = (key: string): boolean => {
  return key.length > 0 && /^[a-zA-Z0-9_-]+$/.test(key)
}

// Prompt validation
const validatePrompt = (prompt: string): boolean => {
  return prompt.length <= 1000 && !prompt.includes('<script>')
}
```

### 2. Access Control
Role-based access control for tool management.

```typescript
// Admin-only features
const isAdmin = user?.role === 'admin' || user?.role === 'superuser'
const isSystemEcosystem = ecosystem?.id === 1

// Conditional rendering
{isAdmin && isSystemEcosystem && (
  <FormControlLabel
    control={
      <Switch
        checked={tool.ecosystem_restricted || false}
        onChange={(e) => handleSystemToolToggle(tool.tool_id, e.target.checked)}
      />
    }
    label="Restrict to admin ecosystem only (System Tool)"
  />
)}
```

## Testing Strategy

### 1. Unit Testing
Comprehensive testing of individual components.

```typescript
// JsonEditor tests
describe('JsonEditor', () => {
  it('should validate JSON input correctly', () => {
    render(<JsonEditor value={{}} onChange={jest.fn()} />)
    const input = screen.getByRole('textbox')
    
    fireEvent.change(input, { target: { value: '{"valid": "json"}' } })
    expect(screen.getByTestId('valid-icon')).toBeInTheDocument()
    
    fireEvent.change(input, { target: { value: '{"invalid": json}' } })
    expect(screen.getByTestId('error-icon')).toBeInTheDocument()
  })
  
  it('should format JSON correctly', () => {
    render(<JsonEditor value={{}} onChange={jest.fn()} />)
    const formatButton = screen.getByTitle('Format JSON')
    
    fireEvent.click(formatButton)
    expect(screen.getByTestId('valid-icon')).toBeInTheDocument()
  })
})
```

### 2. Integration Testing
End-to-end testing of tool management workflows.

```typescript
// Tool management workflow tests
describe('Tool Management', () => {
  it('should allow tool configuration', async () => {
    render(<ToolManagementPage />)
    
    const configureButton = screen.getByText('Configure')
    fireEvent.click(configureButton)
    
    const configEditor = screen.getByLabelText('Tool Configuration')
    fireEvent.change(configEditor, { target: { value: '{"test": "value"}' } })
    
    const saveButton = screen.getByText('Save Configuration')
    fireEvent.click(saveButton)
    
    await waitFor(() => {
      expect(screen.getByText('Tool configuration saved successfully')).toBeInTheDocument()
    })
  })
})
```

## Future Enhancements

### 1. Advanced Features
- **Tool Marketplace**: External tool integration
- **Tool Analytics**: Usage analytics and insights
- **Tool Templates**: Predefined tool configurations
- **Tool Versioning**: Version control for tool configurations

### 2. User Experience Improvements
- **Drag-and-Drop**: Visual tool configuration
- **Tool Wizards**: Guided tool setup
- **Tool Sharing**: Share configurations between ecosystems
- **Tool Backup**: Configuration backup and restore

### 3. Performance Enhancements
- **Virtual Scrolling**: For large tool lists
- **Lazy Loading**: For tool configurations
- **Caching**: Advanced caching strategies
- **Optimization**: Bundle size optimization

This comprehensive frontend architecture provides a robust foundation for tool management, with advanced JSON editing capabilities, efficient state management, and excellent user experience. 