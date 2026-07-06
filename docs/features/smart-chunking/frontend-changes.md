# Frontend Changes for Configurable Smart Chunking

## Overview

This document outlines the specific frontend changes required to implement the Configurable Smart Chunking System. These changes will add new UI components for chunking configuration management and update existing interfaces to support chunking strategy selection.

## New Components

### 1. ChunkingConfigPanel Component

**File**: `frontend/src/components/ChunkingConfigPanel.tsx`

**Purpose**: Main component for managing chunking configuration at the ecosystem level.

**Features**:
- Strategy selection and configuration
- Parameter adjustment for each strategy
- Live preview of configuration impact
- Save/reset functionality
- Configuration inheritance visualization

**Component Structure**:
```typescript
interface ChunkingConfigPanelProps {
  ecosystemId: number;
  currentConfig: EcosystemChunkingConfig;
  onConfigUpdate: (config: UpdateEcosystemChunkingConfigRequest) => Promise<void>;
  isAdmin: boolean;
}

interface ChunkingConfigPanelState {
  localConfig: EcosystemChunkingConfig;
  isDirty: boolean;
  isSaving: boolean;
  error: string | null;
  previewData: ChunkingPreviewData | null;
}
```

**Key Sections**:
```tsx
const ChunkingConfigPanel: React.FC<ChunkingConfigPanelProps> = ({
  ecosystemId,
  currentConfig,
  onConfigUpdate,
  isAdmin
}) => {
  return (
    <Box>
      {/* Strategy Selection */}
      <StrategySelectionSection 
        config={localConfig}
        onChange={handleStrategyChange}
        disabled={!isAdmin}
      />
      
      {/* Strategy Configuration */}
      <StrategyConfigurationSection 
        config={localConfig}
        onChange={handleParameterChange}
        disabled={!isAdmin}
      />
      
      {/* Smart Selection Settings */}
      <SmartSelectionSection 
        config={localConfig}
        onChange={handleSmartSelectionChange}
        disabled={!isAdmin}
      />
      
      {/* Live Preview */}
      <ChunkingPreviewSection 
        previewData={previewData}
        config={localConfig}
      />
      
      {/* Action Buttons */}
      <ActionButtons 
        isDirty={isDirty}
        isSaving={isSaving}
        onSave={handleSave}
        onReset={handleReset}
        disabled={!isAdmin}
      />
    </Box>
  );
};
```

### 2. StrategySelectionSection Component

**File**: `frontend/src/components/chunking/StrategySelectionSection.tsx`

**Purpose**: Allows users to select the default chunking strategy and enable/disable specific strategies.

**Features**:
- Dropdown for default strategy selection
- Checkboxes for enabling/disabling strategies
- Strategy descriptions and use cases
- Performance characteristics display

**Component Structure**:
```tsx
interface StrategySelectionSectionProps {
  config: EcosystemChunkingConfig;
  onChange: (updates: Partial<EcosystemChunkingConfig>) => void;
  disabled: boolean;
}

const StrategySelectionSection: React.FC<StrategySelectionSectionProps> = ({
  config,
  onChange,
  disabled
}) => {
  return (
    <Card>
      <CardHeader title="Chunking Strategy Selection" />
      <CardContent>
        {/* Default Strategy */}
        <FormControl fullWidth margin="normal">
          <InputLabel>Default Strategy</InputLabel>
          <Select
            value={config.default_strategy}
            onChange={(e) => onChange({ default_strategy: e.target.value })}
            disabled={disabled}
          >
            {Object.entries(strategies).map(([key, strategy]) => (
              <MenuItem key={key} value={key}>
                <Box>
                  <Typography variant="subtitle1">
                    {strategy.display_name}
                  </Typography>
                  <Typography variant="body2" color="textSecondary">
                    {strategy.description}
                  </Typography>
                </Box>
              </MenuItem>
            ))}
          </Select>
        </FormControl>
        
        {/* Enabled Strategies */}
        <Typography variant="h6" gutterBottom>
          Enabled Strategies
        </Typography>
        {Object.entries(config.strategies).map(([key, strategy]) => (
          <FormControlLabel
            key={key}
            control={
              <Checkbox
                checked={strategy.enabled}
                onChange={(e) => handleStrategyToggle(key, e.target.checked)}
                disabled={disabled}
              />
            }
            label={
              <Box>
                <Typography variant="subtitle2">
                  {strategies[key].display_name}
                </Typography>
                <Typography variant="caption" color="textSecondary">
                  {strategies[key].use_cases.join(', ')}
                </Typography>
              </Box>
            }
          />
        ))}
      </CardContent>
    </Card>
  );
};
```

### 3. StrategyConfigurationSection Component

**File**: `frontend/src/components/chunking/StrategyConfigurationSection.tsx`

**Purpose**: Provides parameter configuration for each enabled chunking strategy.

**Features**:
- Dynamic parameter forms based on strategy
- Parameter validation and constraints
- Real-time parameter updates
- Parameter descriptions and help text

**Component Structure**:
```tsx
interface StrategyConfigurationSectionProps {
  config: EcosystemChunkingConfig;
  onChange: (updates: Partial<EcosystemChunkingConfig>) => void;
  disabled: boolean;
}

const StrategyConfigurationSection: React.FC<StrategyConfigurationSectionProps> = ({
  config,
  onChange,
  disabled
}) => {
  return (
    <Card>
      <CardHeader title="Strategy Parameters" />
      <CardContent>
        {Object.entries(config.strategies)
          .filter(([_, strategy]) => strategy.enabled)
          .map(([strategyKey, strategy]) => (
            <Accordion key={strategyKey}>
              <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                <Typography variant="h6">
                  {strategies[strategyKey].display_name} Parameters
                </Typography>
              </AccordionSummary>
              <AccordionDetails>
                <StrategyParameterForm
                  strategyKey={strategyKey}
                  parameters={strategy.parameters}
                  onChange={(params) => handleParameterUpdate(strategyKey, params)}
                  disabled={disabled}
                />
              </AccordionDetails>
            </Accordion>
          ))}
      </CardContent>
    </Card>
  );
};
```

### 4. ChunkingPreviewSection Component

**File**: `frontend/src/components/chunking/ChunkingPreviewSection.tsx`

**Purpose**: Shows a live preview of how the current configuration will affect chunking.

**Features**:
- Sample content chunking preview
- Performance metrics display
- Quality indicators
- Strategy selection reasoning

**Component Structure**:
```tsx
interface ChunkingPreviewSectionProps {
  previewData: ChunkingPreviewData | null;
  config: EcosystemChunkingConfig;
}

const ChunkingPreviewSection: React.FC<ChunkingPreviewSectionProps> = ({
  previewData,
  config
}) => {
  if (!previewData) {
    return (
      <Card>
        <CardHeader title="Chunking Preview" />
        <CardContent>
          <Typography color="textSecondary">
            Upload a sample document to see chunking preview
          </Typography>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader title="Chunking Preview" />
      <CardContent>
        {/* Strategy Selection Info */}
        <Box mb={2}>
          <Typography variant="subtitle1" gutterBottom>
            Selected Strategy: {previewData.strategy_selected}
          </Typography>
          <Typography variant="body2" color="textSecondary">
            Reason: {previewData.selection_reason} (Confidence: {previewData.confidence}%)
          </Typography>
        </Box>
        
        {/* Chunking Results */}
        <Box mb={2}>
          <Typography variant="h6" gutterBottom>
            Results
          </Typography>
          <Grid container spacing={2}>
            <Grid item xs={6}>
              <Typography variant="body2">
                Total Chunks: {previewData.chunking_results.total_chunks}
              </Typography>
            </Grid>
            <Grid item xs={6}>
              <Typography variant="body2">
                Avg Chunk Size: {previewData.chunking_results.average_chunk_size}
              </Typography>
            </Grid>
            <Grid item xs={6}>
              <Typography variant="body2">
                Quality Score: {previewData.chunking_results.quality_score}
              </Typography>
            </Grid>
            <Grid item xs={6}>
              <Typography variant="body2">
                Processing Time: {previewData.chunking_results.processing_time_ms}ms
              </Typography>
            </Grid>
          </Grid>
        </Box>
        
        {/* Sample Chunks */}
        <Box>
          <Typography variant="h6" gutterBottom>
            Sample Chunks
          </Typography>
          {previewData.sample_chunks.slice(0, 3).map((chunk, index) => (
            <Paper key={index} variant="outlined" sx={{ p: 1, mb: 1 }}>
              <Typography variant="caption" color="textSecondary">
                Chunk {index + 1} ({chunk.token_count} tokens)
              </Typography>
              <Typography variant="body2" noWrap>
                {chunk.content.substring(0, 100)}...
              </Typography>
            </Paper>
          ))}
        </Box>
      </CardContent>
    </Card>
  );
};
```

## Updated Components

### 1. ContentUpload Component

**File**: `frontend/src/components/ContentUpload.tsx`

**Changes Required**:
- Add chunking strategy selection
- Show inherited ecosystem settings
- Allow per-upload overrides
- Display strategy descriptions and recommendations

**Updated Interface**:
```tsx
interface ContentUploadProps {
  ecosystemId: number;
  onUploadSuccess: (content: ContentItem) => void;
  onUploadError: (error: string) => void;
}

interface ContentUploadState {
  file: File | null;
  agentId: number | null;
  chunkingOverride: {
    strategy: string | null;
    parameters: Record<string, any>;
  } | null;
  isUploading: boolean;
  error: string | null;
  inheritedConfig: EcosystemChunkingConfig | null;
}
```

**New Sections**:
```tsx
const ContentUpload: React.FC<ContentUploadProps> = ({
  ecosystemId,
  onUploadSuccess,
  onUploadError
}) => {
  return (
    <Card>
      <CardHeader title="Upload Content" />
      <CardContent>
        {/* File Selection */}
        <FileSelectionSection 
          file={file}
          onFileSelect={handleFileSelect}
        />
        
        {/* Agent Selection */}
        <AgentSelectionSection 
          agentId={agentId}
          onAgentSelect={handleAgentSelect}
          ecosystemId={ecosystemId}
        />
        
        {/* Chunking Override */}
        <ChunkingOverrideSection 
          override={chunkingOverride}
          inheritedConfig={inheritedConfig}
          onOverrideChange={handleOverrideChange}
          file={file}
        />
        
        {/* Upload Button */}
        <UploadButton 
          isUploading={isUploading}
          disabled={!file || isUploading}
          onClick={handleUpload}
        />
      </CardContent>
    </Card>
  );
};
```

### 2. DocumentCard Component

**File**: `frontend/src/components/DocumentCard.tsx`

**Changes Required**:
- Display chunking metadata
- Show chunking strategy used
- Display chunking quality metrics
- Allow strategy comparison

**New Sections**:
```tsx
const DocumentCard: React.FC<DocumentCardProps> = ({ document }) => {
  return (
    <Card>
      {/* Existing Content */}
      <CardContent>
        {/* ... existing fields ... */}
        
        {/* Chunking Information */}
        {document.chunking_metadata && (
          <ChunkingInfoSection 
            metadata={document.chunking_metadata}
            document={document}
          />
        )}
      </CardContent>
      
      {/* Existing Actions */}
      <CardActions>
        {/* ... existing actions ... */}
        
        {/* Chunking Actions */}
        <ChunkingActions 
          document={document}
          onReprocess={handleReprocess}
        />
      </CardActions>
    </Card>
  );
};
```

### 3. EcosystemSettingsPage Component

**File**: `frontend/src/pages/EcosystemSettingsPage.tsx`

**Changes Required**:
- Add chunking configuration tab
- Integrate ChunkingConfigPanel
- Show configuration inheritance
- Display performance metrics

**New Tab**:
```tsx
const EcosystemSettingsPage: React.FC = () => {
  const [activeTab, setActiveTab] = useState(0);
  
  return (
    <Container maxWidth="lg">
      <Typography variant="h4" gutterBottom>
        Ecosystem Settings
      </Typography>
      
      <Tabs value={activeTab} onChange={(_, value) => setActiveTab(value)}>
        <Tab label="General" />
        <Tab label="Chunking Configuration" />
        <Tab label="Vector Providers" />
        <Tab label="Advanced" />
      </Tabs>
      
      {activeTab === 0 && <GeneralSettingsTab />}
      {activeTab === 1 && <ChunkingConfigurationTab />}
      {activeTab === 2 && <VectorProvidersTab />}
      {activeTab === 3 && <AdvancedSettingsTab />}
    </Container>
  );
};

const ChunkingConfigurationTab: React.FC = () => {
  const { ecosystemId } = useParams();
  const { data: config, refetch } = useChunkingConfig(ecosystemId);
  
  return (
    <Box mt={3}>
      <ChunkingConfigPanel
        ecosystemId={ecosystemId}
        currentConfig={config}
        onConfigUpdate={handleConfigUpdate}
        isAdmin={isAdmin}
      />
    </Box>
  );
};
```

## New Hooks

### 1. useChunkingConfig Hook

**File**: `frontend/src/hooks/useChunkingConfig.ts`

**Purpose**: Manage chunking configuration data and updates.

**Implementation**:
```typescript
export const useChunkingConfig = (ecosystemId: number) => {
  const queryClient = useQueryClient();
  
  const { data, isLoading, error, refetch } = useQuery(
    ['chunking-config', ecosystemId],
    () => getChunkingConfig(ecosystemId),
    {
      staleTime: 5 * 60 * 1000, // 5 minutes
      cacheTime: 10 * 60 * 1000, // 10 minutes
    }
  );
  
  const updateConfig = useMutation(
    (updates: UpdateEcosystemChunkingConfigRequest) =>
      updateChunkingConfig(ecosystemId, updates),
    {
      onSuccess: () => {
        queryClient.invalidateQueries(['chunking-config', ecosystemId]);
        queryClient.invalidateQueries(['ecosystem-settings', ecosystemId]);
      },
    }
  );
  
  return {
    data,
    isLoading,
    error,
    refetch,
    updateConfig,
  };
};
```

### 2. useChunkingStrategies Hook

**File**: `frontend/src/hooks/useChunkingStrategies.ts`

**Purpose**: Manage available chunking strategies and their metadata.

**Implementation**:
```typescript
export const useChunkingStrategies = () => {
  return useQuery(
    ['chunking-strategies'],
    getChunkingStrategies,
    {
      staleTime: 60 * 60 * 1000, // 1 hour
      cacheTime: 2 * 60 * 60 * 1000, // 2 hours
    }
  );
};
```

### 3. useChunkingPreview Hook

**File**: `frontend/src/hooks/useChunkingPreview.ts`

**Purpose**: Generate chunking previews for configuration changes.

**Implementation**:
```typescript
export const useChunkingPreview = (
  content: string,
  config: EcosystemChunkingConfig
) => {
  return useQuery(
    ['chunking-preview', content, config],
    () => generateChunkingPreview(content, config),
    {
      enabled: !!content && !!config,
      staleTime: 30 * 1000, // 30 seconds
      cacheTime: 5 * 60 * 1000, // 5 minutes
    }
  );
};
```

## New API Functions

### 1. Chunking Configuration API

**File**: `frontend/src/api/chunking.ts`

**Functions**:
```typescript
// Get available chunking strategies
export const getChunkingStrategies = async (): Promise<ChunkingStrategiesResponse> => {
  const response = await api.get('/chunking-strategies');
  return response.data;
};

// Get ecosystem chunking configuration
export const getChunkingConfig = async (ecosystemId: number): Promise<EcosystemChunkingConfigResponse> => {
  const response = await api.get(`/ecosystems/${ecosystemId}/chunking-config`);
  return response.data;
};

// Update ecosystem chunking configuration
export const updateChunkingConfig = async (
  ecosystemId: number,
  config: UpdateEcosystemChunkingConfigRequest
): Promise<UpdateEcosystemChunkingConfigResponse> => {
  const response = await api.put(`/ecosystems/${ecosystemId}/chunking-config`, config);
  return response.data;
};

// Generate chunking preview
export const generateChunkingPreview = async (
  content: string,
  config: EcosystemChunkingConfig
): Promise<ChunkingPreviewData> => {
  const response = await api.post('/chunking/preview', { content, config });
  return response.data;
};
```

## Type Definitions

### 1. Chunking Types

**File**: `frontend/src/types/chunking.ts`

**Interfaces**:
```typescript
export interface ChunkingStrategy {
  display_name: string;
  description: string;
  parameters: Record<string, ChunkingParameter>;
  use_cases: string[];
  performance_characteristics: PerformanceCharacteristics;
}

export interface ChunkingParameter {
  type: 'number' | 'boolean' | 'string' | 'select';
  default: any;
  required: boolean;
  description: string;
  options?: string[];
  min?: number;
  max?: number;
}

export interface PerformanceCharacteristics {
  speed: 'fast' | 'medium' | 'slow';
  memory_usage: 'low' | 'medium' | 'high';
  quality: 'low' | 'medium' | 'high';
}

export interface EcosystemChunkingConfig {
  ecosystem_id: number;
  default_strategy: string;
  strategies: Record<string, StrategyConfig>;
  smart_selection: SmartSelectionConfig;
  inherited_from?: InheritanceInfo;
}

export interface StrategyConfig {
  enabled: boolean;
  parameters: Record<string, any>;
}

export interface SmartSelectionConfig {
  enabled: boolean;
  content_analysis: boolean;
  performance_tracking: boolean;
}

export interface InheritanceInfo {
  level: 'system' | 'ecosystem' | 'provider';
  source_id?: number;
  source_name?: string;
}
```

## UI/UX Considerations

### 1. Progressive Disclosure

- **Basic Settings**: Show essential configuration options first
- **Advanced Settings**: Collapse detailed parameters in expandable sections
- **Expert Mode**: Toggle for advanced users to see all options

### 2. Visual Feedback

- **Live Preview**: Real-time chunking results as configuration changes
- **Performance Indicators**: Visual cues for strategy performance
- **Quality Metrics**: Charts and graphs showing chunking quality

### 3. Help and Guidance

- **Tooltips**: Contextual help for each parameter
- **Examples**: Sample configurations for common use cases
- **Best Practices**: Recommendations based on content type

### 4. Responsive Design

- **Mobile Friendly**: Collapsible sections for small screens
- **Touch Optimized**: Large touch targets for mobile devices
- **Progressive Enhancement**: Core functionality works without JavaScript

## Testing Strategy

### 1. Component Testing

- **Unit Tests**: Test individual component logic
- **Integration Tests**: Test component interactions
- **Snapshot Tests**: Ensure UI consistency

### 2. User Experience Testing

- **Usability Testing**: Test with real users
- **Accessibility Testing**: Ensure WCAG compliance
- **Performance Testing**: Measure rendering performance

### 3. Cross-Browser Testing

- **Browser Compatibility**: Test in major browsers
- **Mobile Testing**: Test on various devices
- **Responsive Testing**: Test different screen sizes

## Implementation Timeline

### Phase 1: Core Components (Week 1-2)
- [ ] Create ChunkingConfigPanel component
- [ ] Implement basic strategy selection
- [ ] Add parameter configuration forms

### Phase 2: Integration (Week 3-4)
- [ ] Update ContentUpload component
- [ ] Integrate with ecosystem settings
- [ ] Add chunking metadata display

### Phase 3: Enhancement (Week 5-6)
- [ ] Add live preview functionality
- [ ] Implement performance metrics
- [ ] Add help and guidance features

### Phase 4: Testing & Polish (Week 7-8)
- [ ] Comprehensive testing
- [ ] Performance optimization
- [ ] UI/UX improvements

## Next Steps

1. **Review component specifications** with design team
2. **Set up component development environment**
3. **Begin Phase 1 implementation**
4. **Establish component testing strategy**
5. **Plan integration with existing components** 