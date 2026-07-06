import React, { DragEvent, useCallback, useRef, useState } from 'react'
import DocumentIcon from '@mui/icons-material/Article'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import UploadIcon from '@mui/icons-material/CloudUpload'
import CodeIcon from '@mui/icons-material/Code'
import CopyIcon from '@mui/icons-material/ContentCopy'
import ArrayIcon from '@mui/icons-material/DataArray'
import ObjectIcon from '@mui/icons-material/DataObject'
import FileIcon from '@mui/icons-material/Description'
import DownloadIcon from '@mui/icons-material/Download'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import FolderIcon from '@mui/icons-material/Folder'
import ForumIcon from '@mui/icons-material/Forum'
import InfoIcon from '@mui/icons-material/Info'
import NumberIcon from '@mui/icons-material/Numbers'
import PersonIcon from '@mui/icons-material/Person'
import EcosystemIcon from '@mui/icons-material/Public'
import RefreshIcon from '@mui/icons-material/Refresh'
import AgentIcon from '@mui/icons-material/SmartToy'
import TextIcon from '@mui/icons-material/TextFields'
import BooleanIcon from '@mui/icons-material/ToggleOn'
import WorkIcon from '@mui/icons-material/Work'
import {
  Alert,
  AlertTitle,
  Box,
  Button,
  Card,
  CardActions,
  CardContent,
  Checkbox,
  CircularProgress,
  Collapse,
  Divider,
  FormControlLabel,
  IconButton,
  Link,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Paper,
  Stack,
  Typography
} from '@mui/material'
import { GameChip, GameTooltip } from '../game'
import {
  DocumentPreview,
  EcosystemImportExampleYaml,
  EcosystemImportPreview,
  EcosystemImportResult,
  EcosystemImportTemplateStructure,
  SchemaFieldPreview,
  SchemaPreview,
  getEcosystemImportExampleYaml,
  getEcosystemImportTemplate,
  importEcosystemZip,
  validateEcosystemZip
} from '../../api'
/**
 * EcosystemImportTab - Import new ecosystems from ZIP files
 * 
 * This tab allows superusers in the admin ecosystem to import new ecosystems
 * from ZIP files containing package-based configuration data.
 * 
 * Available only to superusers in ecosystem 1 (admin).
 */

type ImportStep = 'select' | 'preview' | 'importing' | 'complete' | 'error';

export default function EcosystemImportTab() {
  // State
  const [step, setStep] = useState<ImportStep>('select');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<EcosystemImportPreview | null>(null);
  const [validationErrors, setValidationErrors] = useState<string[]>([]);
  const [importResult, setImportResult] = useState<EcosystemImportResult | null>(null);
  const [seedDocuments, setSeedDocuments] = useState(true);
  const [isValidating, setIsValidating] = useState(false);
  const [isImporting, setIsImporting] = useState(false);
  const [showTemplate, setShowTemplate] = useState(false);
  const [showExamples, setShowExamples] = useState(false);
  const [template, setTemplate] = useState<EcosystemImportTemplateStructure | null>(null);
  const [examples, setExamples] = useState<EcosystemImportExampleYaml | null>(null);
  const [loadingTemplate, setLoadingTemplate] = useState(false);
  const [loadingExamples, setLoadingExamples] = useState(false);
  const [copySuccess, setCopySuccess] = useState<string | null>(null);
  const [isDragActive, setIsDragActive] = useState(false);

  // File input ref
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Handle file selection
  const handleFileSelect = useCallback(async (file: File) => {
    setSelectedFile(file);
    setValidationErrors([]);
    setPreview(null);
    setIsValidating(true);
    setStep('select');

    try {
      const result = await validateEcosystemZip(file);
      setPreview(result.preview);
      
      if (!result.valid) {
        setValidationErrors(result.errors);
        setStep('error');
      } else {
        setStep('preview');
      }
    } catch (error: any) {
      const message = error.response?.data?.detail || error.message || 'Validation failed';
      setValidationErrors([typeof message === 'string' ? message : JSON.stringify(message)]);
      setStep('error');
    } finally {
      setIsValidating(false);
    }
  }, []);

  // Handle file input change
  const handleInputChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = event.target.files;
    if (files && files.length > 0) {
      const file = files[0];
      if (file.name.endsWith('.zip')) {
        handleFileSelect(file);
      } else {
        setValidationErrors(['Please select a ZIP file']);
        setStep('error');
      }
    }
  };

  // Drag and drop handlers
  const handleDragEnter = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragActive(true);
  };

  const handleDragLeave = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragActive(false);
  };

  const handleDragOver = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragActive(false);

    const files = e.dataTransfer.files;
    if (files && files.length > 0) {
      const file = files[0];
      if (file.name.endsWith('.zip')) {
        handleFileSelect(file);
      } else {
        setValidationErrors(['Please drop a ZIP file']);
        setStep('error');
      }
    }
  };

  const handleClickUpload = () => {
    fileInputRef.current?.click();
  };

  // Handle import
  const handleImport = async () => {
    if (!selectedFile) return;

    setIsImporting(true);
    setStep('importing');

    try {
      const result = await importEcosystemZip(selectedFile, seedDocuments);
      setImportResult(result);
      
      if (result.success) {
        setStep('complete');
      } else {
        setValidationErrors(result.errors);
        setStep('error');
      }
    } catch (error: any) {
      const message = error.response?.data?.detail || error.message || 'Import failed';
      const errorDetail = typeof message === 'object' ? message.errors || [JSON.stringify(message)] : [message];
      setValidationErrors(Array.isArray(errorDetail) ? errorDetail : [errorDetail]);
      setStep('error');
    } finally {
      setIsImporting(false);
    }
  };

  // Reset to start
  const handleReset = () => {
    setStep('select');
    setSelectedFile(null);
    setPreview(null);
    setValidationErrors([]);
    setImportResult(null);
    setSeedDocuments(true);
  };

  // Load template structure
  const loadTemplate = async () => {
    if (template) {
      setShowTemplate(!showTemplate);
      return;
    }

    setLoadingTemplate(true);
    try {
      const data = await getEcosystemImportTemplate();
      setTemplate(data);
      setShowTemplate(true);
    } catch (error) {
      console.error('Failed to load template:', error);
    } finally {
      setLoadingTemplate(false);
    }
  };

  // Load example package files
  const loadExamples = async () => {
    if (examples) {
      setShowExamples(!showExamples);
      return;
    }

    setLoadingExamples(true);
    try {
      const data = await getEcosystemImportExampleYaml();
      setExamples(data);
      setShowExamples(true);
    } catch (error) {
      console.error('Failed to load examples:', error);
    } finally {
      setLoadingExamples(false);
    }
  };

  // Copy to clipboard
  const copyToClipboard = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopySuccess(label);
      setTimeout(() => setCopySuccess(null), 2000);
    } catch (error) {
      console.error('Failed to copy:', error);
    }
  };

  // Render file drop zone
  const renderDropZone = () => (
    <Paper
      onDragEnter={handleDragEnter}
      onDragLeave={handleDragLeave}
      onDragOver={handleDragOver}
      onDrop={handleDrop}
      onClick={handleClickUpload}
      sx={{
        p: 4,
        border: '2px dashed',
        borderColor: isDragActive ? 'primary.main' : 'divider',
        borderRadius: 2,
        bgcolor: isDragActive ? 'action.hover' : 'background.paper',
        cursor: 'pointer',
        transition: 'all 0.2s ease',
        textAlign: 'center',
        '&:hover': {
          borderColor: 'primary.main',
          bgcolor: 'action.hover',
        },
      }}
    >
      <input
        type="file"
        accept=".zip,application/zip,application/x-zip-compressed"
        ref={fileInputRef}
        onChange={handleInputChange}
        style={{ display: 'none' }}
      />
      <UploadIcon sx={{ fontSize: 48, color: 'primary.main', mb: 2 }} />
      <Typography component="h3" variant="h6" gutterBottom>
        {isDragActive ? 'Drop the ZIP file here' : 'Drag & drop an ecosystem ZIP file'}
      </Typography>
      <Typography color="text.secondary" sx={{ mb: 2 }}>
        or click to select a file
      </Typography>
      <Button variant="outlined" startIcon={<UploadIcon />}>
        Select ZIP File
      </Button>
    </Paper>
  );

  // Helper to get type icon
  const getTypeIcon = (type: string) => {
    switch (type) {
      case 'string': return <TextIcon fontSize="inherit" />;
      case 'number': return <NumberIcon fontSize="inherit" />;
      case 'boolean': return <BooleanIcon fontSize="inherit" />;
      case 'list': return <ArrayIcon fontSize="inherit" />;
      case 'object': return <ObjectIcon fontSize="inherit" />;
      default: return <CodeIcon fontSize="inherit" />;
    }
  };

  // Helper to format field value for display
  const formatFieldValue = (field: SchemaFieldPreview): string => {
    if (field.type === 'boolean') {
      return field.value ? 'true' : 'false';
    }
    if (field.type === 'number') {
      return String(field.value);
    }
    if (field.type === 'string') {
      return `"${field.value}"`;
    }
    if (field.type === 'list') {
      const sample = field.sample?.slice(0, 3).join(', ') || '';
      return `[${field.count} items${sample ? `: ${sample}` : ''}]`;
    }
    if (field.type === 'object') {
      const keys = field.keys?.slice(0, 4).join(', ') || '';
      return `{${keys}${(field.keys?.length || 0) > 4 ? ', ...' : ''}}`;
    }
    return String(field.value || '');
  };

  // Render a schema field row
  const renderSchemaField = (fieldPath: string, field: SchemaFieldPreview) => (
    <Box
      key={fieldPath}
      sx={{
        display: 'flex',
        alignItems: 'flex-start',
        gap: 1,
        py: 0.5,
        fontSize: '0.8rem',
      }}
    >
      <GameTooltip title={field.type}>
        <Box sx={{ color: 'text.secondary', display: 'flex', alignItems: 'center', minWidth: 16 }}>
          {getTypeIcon(field.type)}
        </Box>
      </GameTooltip>
      <Typography
        variant="body2"
        sx={{ fontFamily: 'monospace', fontSize: '0.75rem', color: 'primary.main', minWidth: 120 }}
      >
        {fieldPath.split('.').pop()}
      </Typography>
      <Typography
        variant="body2"
        sx={{
          fontFamily: 'monospace',
          fontSize: '0.75rem',
          color: 'text.secondary',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
          flex: 1,
        }}
      >
        {formatFieldValue(field)}
      </Typography>
    </Box>
  );

  // Render a schema category
  const renderSchemaCategory = (categoryName: string, fields: Record<string, SchemaFieldPreview>) => {
    if (!fields || Object.keys(fields).length === 0) return null;
    
    return (
      <Box key={categoryName} sx={{ mb: 1.5 }}>
        <Typography
          variant="caption"
          sx={{ fontWeight: 600, textTransform: 'uppercase', color: 'text.secondary', letterSpacing: 0.5 }}
        >
          {categoryName}
        </Typography>
        <Box sx={{ pl: 1, borderLeft: 2, borderColor: 'divider', ml: 0.5 }}>
          {Object.entries(fields).map(([path, field]) => renderSchemaField(path, field))}
        </Box>
      </Box>
    );
  };

  // Render an object schema card
  const renderObjectSchemaCard = (
    schema: SchemaPreview,
    index: number,
    icon: React.ReactNode,
    type: string
  ) => {
    // Get the name from identity fields
    const identityFields = schema.identity || {};
    const nameField = identityFields['name'] || identityFields['display_name'] || identityFields['email'];
    const slugField = identityFields['slug'] || identityFields['username'];
    const displayName = nameField?.value || slugField?.value || `${type} ${index + 1}`;

    return (
      <Paper
        key={index}
        variant="outlined"
        sx={{ p: 1.5, mb: 1, bgcolor: 'grey.50' }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ color: 'primary.main', display: 'flex' }}>{icon}</Box>
          <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>
            {displayName}
          </Typography>
          {slugField && slugField.value !== displayName && (
            <GameChip label={slugField.value} size="small" variant="outlined" sx={{ fontSize: '0.7rem' }} />
          )}
        </Box>
        <Box sx={{ pl: 3 }}>
          {Object.entries(schema)
            .filter(([key]) => key !== 'identity' && key !== '_raw')
            .map(([category, fields]) => renderSchemaCategory(category, fields as Record<string, SchemaFieldPreview>))}
        </Box>
      </Paper>
    );
  };

  // Render documents list
  const renderDocumentsList = (docs: DocumentPreview[]) => {
    if (!docs || docs.length === 0) return null;
    
    const formatSize = (bytes: number) => {
      if (bytes < 1024) return `${bytes} B`;
      if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
      return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    };

    // Group by extension
    const byExtension = docs.reduce((acc, doc) => {
      const ext = doc.extension || 'other';
      if (!acc[ext]) acc[ext] = [];
      acc[ext].push(doc);
      return acc;
    }, {} as Record<string, DocumentPreview[]>);

    return (
      <Box>
        {Object.entries(byExtension).map(([ext, extDocs]) => (
          <Box key={ext} sx={{ mb: 1 }}>
            <GameChip
              label={`${ext || 'no ext'} (${extDocs.length})`}
              size="small"
              variant="outlined"
              sx={{ mb: 0.5, mr: 0.5 }}
            />
            {extDocs.slice(0, 5).map((doc, i) => (
              <Typography
                key={i}
                variant="caption"
                sx={{ display: 'block', pl: 2, color: 'text.secondary', fontFamily: 'monospace' }}
              >
                {doc.path} ({formatSize(doc.size)})
              </Typography>
            ))}
            {extDocs.length > 5 && (
              <Typography variant="caption" sx={{ pl: 2, color: 'text.disabled' }}>
                ... and {extDocs.length - 5} more
              </Typography>
            )}
          </Box>
        ))}
      </Box>
    );
  };

  // State for expanded sections in preview
  const [expandedSections, setExpandedSections] = useState<Record<string, boolean>>({
    ecosystem: true,
    agents: true,
    users: false,
    jobs: false,
    social_rooms: false,
    documents: false,
  });

  const toggleSection = (section: string) => {
    setExpandedSections(prev => ({ ...prev, [section]: !prev[section] }));
  };

  // Render preview card with detailed schema
  const renderPreview = () => {
    if (!preview) return null;

    const socialRoomsCount = preview.social_rooms_schema?.length || 0;

    return (
      <Box>
        {/* Header Card */}
        <Card variant="outlined" sx={{ mb: 2 }}>
          <CardContent>
            <Box sx={{ display: 'flex', alignItems: 'center', mb: 2 }}>
              <EcosystemIcon sx={{ fontSize: 40, color: 'primary.main', mr: 2 }} />
              <Box sx={{ flex: 1 }}>
                <Typography component="h3" variant="h6">
                  {preview.ecosystem_name || 'Unknown Ecosystem'}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  Slug: <code>{preview.ecosystem_slug}</code>
                </Typography>
              </Box>
              <GameChip label="Ready to Import" color="success" size="small" />
            </Box>

            <Alert severity="info" sx={{ mb: 2 }}>
              <AlertTitle>Verification Complete</AlertTitle>
              Review the data below to confirm what will be created. Expand each section to see the schema details.
            </Alert>

            {/* Summary chips */}
            <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap sx={{ mb: 2 }}>
              <GameChip
                icon={<AgentIcon />}
                label={`${preview.agents_count} Agents`}
                size="small"
                color={preview.agents_count > 0 ? 'primary' : 'default'}
                variant="outlined"
                onClick={() => toggleSection('agents')}
              />
              <GameChip
                icon={<PersonIcon />}
                label={`${preview.users_count} Users`}
                size="small"
                color={preview.users_count > 0 ? 'primary' : 'default'}
                variant="outlined"
                onClick={() => toggleSection('users')}
              />
              <GameChip
                icon={<WorkIcon />}
                label={`${preview.jobs_count} Jobs`}
                size="small"
                color={preview.jobs_count > 0 ? 'primary' : 'default'}
                variant="outlined"
                onClick={() => toggleSection('jobs')}
              />
              {socialRoomsCount > 0 && (
                <GameChip
                  icon={<ForumIcon />}
                  label={`${socialRoomsCount} Social Rooms`}
                  size="small"
                  color="primary"
                  variant="outlined"
                  onClick={() => toggleSection('social_rooms')}
                />
              )}
              <GameChip
                icon={<DocumentIcon />}
                label={`${preview.documents_count} Documents`}
                size="small"
                color={preview.documents_count > 0 ? 'primary' : 'default'}
                variant="outlined"
                onClick={() => toggleSection('documents')}
              />
            </Stack>

            <FormControlLabel
              control={
                <Checkbox
                  checked={seedDocuments}
                  onChange={(e) => setSeedDocuments(e.target.checked)}
                />
              }
              label="Seed documents into ecosystem content (process for RAG)"
            />
          </CardContent>
        </Card>

        {/* Ecosystem Schema */}
        {preview.ecosystem_schema && (
          <Paper variant="outlined" sx={{ mb: 2, overflow: 'hidden' }}>
            <Box
              onClick={() => toggleSection('ecosystem')}
              sx={{
                display: 'flex',
                alignItems: 'center',
                p: 1.5,
                cursor: 'pointer',
                bgcolor: 'grey.50',
                '&:hover': { bgcolor: 'grey.100' },
              }}
            >
              <EcosystemIcon sx={{ mr: 1, color: 'primary.main' }} />
              <Typography variant="subtitle1" sx={{ flex: 1, fontWeight: 600 }}>
                Ecosystem Configuration
              </Typography>
              {expandedSections.ecosystem ? <ExpandLessIcon /> : <ExpandMoreIcon />}
            </Box>
            <Collapse in={expandedSections.ecosystem}>
              <Box sx={{ p: 2, borderTop: 1, borderColor: 'divider' }}>
                {Object.entries(preview.ecosystem_schema).map(([category, fields]) =>
                  renderSchemaCategory(category, fields as Record<string, SchemaFieldPreview>)
                )}
              </Box>
            </Collapse>
          </Paper>
        )}

        {/* Agents Schema */}
        {preview.agents_schema && preview.agents_schema.length > 0 && (
          <Paper variant="outlined" sx={{ mb: 2, overflow: 'hidden' }}>
            <Box
              onClick={() => toggleSection('agents')}
              sx={{
                display: 'flex',
                alignItems: 'center',
                p: 1.5,
                cursor: 'pointer',
                bgcolor: 'grey.50',
                '&:hover': { bgcolor: 'grey.100' },
              }}
            >
              <AgentIcon sx={{ mr: 1, color: 'primary.main' }} />
              <Typography variant="subtitle1" sx={{ flex: 1, fontWeight: 600 }}>
                Agents ({preview.agents_count})
              </Typography>
              {expandedSections.agents ? <ExpandLessIcon /> : <ExpandMoreIcon />}
            </Box>
            <Collapse in={expandedSections.agents}>
              <Box sx={{ p: 2, borderTop: 1, borderColor: 'divider' }}>
                {preview.agents_schema.map((schema, i) =>
                  renderObjectSchemaCard(schema, i, <AgentIcon fontSize="small" />, 'Agent')
                )}
              </Box>
            </Collapse>
          </Paper>
        )}

        {/* Users Schema */}
        {preview.users_schema && preview.users_schema.length > 0 && (
          <Paper variant="outlined" sx={{ mb: 2, overflow: 'hidden' }}>
            <Box
              onClick={() => toggleSection('users')}
              sx={{
                display: 'flex',
                alignItems: 'center',
                p: 1.5,
                cursor: 'pointer',
                bgcolor: 'grey.50',
                '&:hover': { bgcolor: 'grey.100' },
              }}
            >
              <PersonIcon sx={{ mr: 1, color: 'primary.main' }} />
              <Typography variant="subtitle1" sx={{ flex: 1, fontWeight: 600 }}>
                Users ({preview.users_count})
              </Typography>
              {expandedSections.users ? <ExpandLessIcon /> : <ExpandMoreIcon />}
            </Box>
            <Collapse in={expandedSections.users}>
              <Box sx={{ p: 2, borderTop: 1, borderColor: 'divider' }}>
                {preview.users_schema.map((schema, i) =>
                  renderObjectSchemaCard(schema, i, <PersonIcon fontSize="small" />, 'User')
                )}
              </Box>
            </Collapse>
          </Paper>
        )}

        {/* Jobs Schema */}
        {preview.jobs_schema && preview.jobs_schema.length > 0 && (
          <Paper variant="outlined" sx={{ mb: 2, overflow: 'hidden' }}>
            <Box
              onClick={() => toggleSection('jobs')}
              sx={{
                display: 'flex',
                alignItems: 'center',
                p: 1.5,
                cursor: 'pointer',
                bgcolor: 'grey.50',
                '&:hover': { bgcolor: 'grey.100' },
              }}
            >
              <WorkIcon sx={{ mr: 1, color: 'primary.main' }} />
              <Typography variant="subtitle1" sx={{ flex: 1, fontWeight: 600 }}>
                Jobs ({preview.jobs_count})
              </Typography>
              {expandedSections.jobs ? <ExpandLessIcon /> : <ExpandMoreIcon />}
            </Box>
            <Collapse in={expandedSections.jobs}>
              <Box sx={{ p: 2, borderTop: 1, borderColor: 'divider' }}>
                {preview.jobs_schema.map((schema, i) =>
                  renderObjectSchemaCard(schema, i, <WorkIcon fontSize="small" />, 'Job')
                )}
              </Box>
            </Collapse>
          </Paper>
        )}

        {/* Social Rooms Schema */}
        {preview.social_rooms_schema && preview.social_rooms_schema.length > 0 && (
          <Paper variant="outlined" sx={{ mb: 2, overflow: 'hidden' }}>
            <Box
              onClick={() => toggleSection('social_rooms')}
              sx={{
                display: 'flex',
                alignItems: 'center',
                p: 1.5,
                cursor: 'pointer',
                bgcolor: 'grey.50',
                '&:hover': { bgcolor: 'grey.100' },
              }}
            >
              <ForumIcon sx={{ mr: 1, color: 'primary.main' }} />
              <Typography variant="subtitle1" sx={{ flex: 1, fontWeight: 600 }}>
                Social Rooms ({socialRoomsCount})
              </Typography>
              {expandedSections.social_rooms ? <ExpandLessIcon /> : <ExpandMoreIcon />}
            </Box>
            <Collapse in={expandedSections.social_rooms}>
              <Box sx={{ p: 2, borderTop: 1, borderColor: 'divider' }}>
                {preview.social_rooms_schema.map((schema, i) =>
                  renderObjectSchemaCard(schema, i, <ForumIcon fontSize="small" />, 'Room')
                )}
              </Box>
            </Collapse>
          </Paper>
        )}

        {/* Documents List */}
        {preview.documents_list && preview.documents_list.length > 0 && (
          <Paper variant="outlined" sx={{ mb: 2, overflow: 'hidden' }}>
            <Box
              onClick={() => toggleSection('documents')}
              sx={{
                display: 'flex',
                alignItems: 'center',
                p: 1.5,
                cursor: 'pointer',
                bgcolor: 'grey.50',
                '&:hover': { bgcolor: 'grey.100' },
              }}
            >
              <DocumentIcon sx={{ mr: 1, color: 'primary.main' }} />
              <Typography variant="subtitle1" sx={{ flex: 1, fontWeight: 600 }}>
                Documents ({preview.documents_count})
              </Typography>
              {expandedSections.documents ? <ExpandLessIcon /> : <ExpandMoreIcon />}
            </Box>
            <Collapse in={expandedSections.documents}>
              <Box sx={{ p: 2, borderTop: 1, borderColor: 'divider' }}>
                {renderDocumentsList(preview.documents_list)}
              </Box>
            </Collapse>
          </Paper>
        )}

        {/* Action buttons */}
        <Card variant="outlined">
          <CardActions sx={{ justifyContent: 'flex-end', p: 2 }}>
            <Button onClick={handleReset} color="inherit">
              Cancel
            </Button>
            <Button
              variant="contained"
              onClick={handleImport}
              disabled={isImporting}
              startIcon={isImporting ? <CircularProgress size={16} /> : <UploadIcon />}
              size="large"
            >
              {isImporting ? 'Importing...' : 'Confirm & Import Ecosystem'}
            </Button>
          </CardActions>
        </Card>
      </Box>
    );
  };

  // Render import result
  const renderResult = () => {
    if (!importResult) return null;

    return (
      <Card variant="outlined" sx={{ mb: 3 }}>
        <CardContent>
          <Box sx={{ display: 'flex', alignItems: 'center', mb: 2 }}>
            <CheckCircleIcon sx={{ fontSize: 40, color: 'success.main', mr: 2 }} />
            <Box>
              <Typography component="h3" variant="h6" color="success.main">
                Ecosystem Imported Successfully
              </Typography>
              <Typography variant="body2" color="text.secondary">
                {importResult.ecosystem.name} (ID: {importResult.ecosystem.id})
              </Typography>
            </Box>
          </Box>

          <Divider sx={{ my: 2 }} />

          <Typography variant="subtitle2" gutterBottom>
            Created Resources
          </Typography>
          
          <List dense>
            <ListItem>
              <ListItemIcon><AgentIcon color="primary" /></ListItemIcon>
              <ListItemText 
                primary={`${importResult.created.agents} Agents`}
              />
            </ListItem>
            <ListItem>
              <ListItemIcon><PersonIcon color="primary" /></ListItemIcon>
              <ListItemText 
                primary={`${importResult.created.users} Users`}
              />
            </ListItem>
            <ListItem>
              <ListItemIcon><WorkIcon color="primary" /></ListItemIcon>
              <ListItemText 
                primary={`${importResult.created.jobs} Jobs`}
              />
            </ListItem>
            <ListItem>
              <ListItemIcon><DocumentIcon color="primary" /></ListItemIcon>
              <ListItemText 
                primary={`${importResult.created.documents} Documents`}
              />
            </ListItem>
          </List>

          {importResult.warnings.length > 0 && (
            <Alert severity="warning" sx={{ mt: 2 }}>
              <AlertTitle>Warnings</AlertTitle>
              <ul style={{ margin: 0, paddingLeft: 20 }}>
                {importResult.warnings.map((warning, i) => (
                  <li key={i}>{warning}</li>
                ))}
              </ul>
            </Alert>
          )}
        </CardContent>
        <CardActions sx={{ justifyContent: 'flex-end', p: 2, pt: 0 }}>
          <Button
            variant="outlined"
            onClick={handleReset}
            startIcon={<RefreshIcon />}
          >
            Import Another
          </Button>
          <Button
            variant="contained"
            href={`/ecosystem/${importResult.ecosystem.slug}`}
          >
            Go to Ecosystem
          </Button>
        </CardActions>
      </Card>
    );
  };

  // Render errors
  const renderErrors = () => {
    if (validationErrors.length === 0) return null;

    return (
      <Alert severity="error" sx={{ mb: 3 }}>
        <AlertTitle>
          {step === 'error' && selectedFile ? 'Import Failed' : 'Validation Errors'}
        </AlertTitle>
        <ul style={{ margin: 0, paddingLeft: 20 }}>
          {validationErrors.map((error, i) => (
            <li key={i}>{error}</li>
          ))}
        </ul>
        <Button
          size="small"
          onClick={handleReset}
          sx={{ mt: 1 }}
        >
          Try Again
        </Button>
      </Alert>
    );
  };

  // Render template info
  const renderTemplateInfo = () => (
    <Box sx={{ mb: 3 }}>
      <Typography variant="subtitle1" gutterBottom sx={{ fontWeight: 600 }}>
        Reference Materials
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Click the buttons below to view the expected file structure and example package files
        you can copy and customize for your ecosystem.
      </Typography>
      <Box sx={{ display: 'flex', gap: 1, mb: 2, flexWrap: 'wrap' }}>
        <Button
          variant="outlined"
          size="small"
          onClick={loadTemplate}
          startIcon={loadingTemplate ? <CircularProgress size={16} /> : (showTemplate ? <ExpandLessIcon /> : <ExpandMoreIcon />)}
        >
          {showTemplate ? 'Hide' : 'View'} File Structure Reference
        </Button>
        <Button
          variant="outlined"
          size="small"
          onClick={loadExamples}
          startIcon={loadingExamples ? <CircularProgress size={16} /> : (showExamples ? <ExpandLessIcon /> : <ExpandMoreIcon />)}
        >
          {showExamples ? 'Hide' : 'View'} Example Package Files
        </Button>
      </Box>

      <Collapse in={showTemplate && template !== null}>
        <Paper variant="outlined" sx={{ p: 2, mb: 2 }}>
          <Typography variant="subtitle2" gutterBottom>
            Expected ZIP Structure
          </Typography>
          <Box
            component="pre"
            sx={{
              fontFamily: 'monospace',
              fontSize: '0.875rem',
              bgcolor: 'grey.100',
              p: 1.5,
              borderRadius: 1,
              overflow: 'auto',
            }}
          >
            {template?.example_structure.join('\n')}
          </Box>
          
          <Typography variant="subtitle2" sx={{ mt: 2, mb: 1 }}>
            Required Files
          </Typography>
          {template && Object.entries(template.required_files).map(([file, info]) => (
            <Box key={file} sx={{ mb: 1 }}>
              <GameChip label={file} size="small" color="error" sx={{ mr: 1 }} />
              <Typography variant="body2" component="span" color="text.secondary">
                {info.description}
              </Typography>
            </Box>
          ))}

          <Typography variant="subtitle2" sx={{ mt: 2, mb: 1 }}>
            Optional Files
          </Typography>
          {template && Object.entries(template.optional_files).map(([file, info]) => (
            <Box key={file} sx={{ mb: 1 }}>
              <GameChip label={file} size="small" variant="outlined" sx={{ mr: 1 }} />
              <Typography variant="body2" component="span" color="text.secondary">
                {info.description}
              </Typography>
            </Box>
          ))}
        </Paper>
      </Collapse>

      <Collapse in={showExamples && examples !== null}>
        <Paper variant="outlined" sx={{ p: 2 }}>
          {examples && Object.entries(examples).map(([filename, content]) => (
            <Box key={filename} sx={{ mb: 3 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
                <Typography variant="subtitle2">{filename}</Typography>
                <GameTooltip title={copySuccess === filename ? 'Copied!' : 'Copy to clipboard'}>
                  <IconButton
                    size="small"
                    onClick={() => copyToClipboard(content, filename)}
                  >
                    <CopyIcon fontSize="small" />
                  </IconButton>
                </GameTooltip>
              </Box>
              <Box
                component="pre"
                sx={{
                  fontFamily: 'monospace',
                  fontSize: '0.75rem',
                  bgcolor: 'grey.100',
                  p: 1.5,
                  borderRadius: 1,
                  overflow: 'auto',
                  maxHeight: 300,
                  whiteSpace: 'pre-wrap',
                }}
              >
                {content}
              </Box>
            </Box>
          ))}
        </Paper>
      </Collapse>
    </Box>
  );

  // Render instructions section
  const renderInstructions = () => (
    <Paper variant="outlined" sx={{ p: 3, mb: 3, bgcolor: 'background.default' }}>
      <Typography component="h3" variant="h6" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <InfoIcon color="primary" />
        How to Import an Ecosystem
      </Typography>
      
      <Divider sx={{ my: 2 }} />
      
      <Typography variant="subtitle2" gutterBottom color="primary">
        Step 1: Prepare Your Import Bundle
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Create a ZIP with a single root folder, then place your package bundle under
        <code>packages/</code>. The platform manifest must declare exactly one ecosystem.
      </Typography>

      <Typography variant="subtitle2" gutterBottom color="primary">
        Step 2: Create the Platform Package Files
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        The required minimum is <code>packages/platform/manifest.json</code> plus
        <code>packages/platform/ecosystems/&lt;slug&gt;/ecosystem.yaml</code>. Click the example button
        below for starter files.
      </Typography>

      <Typography variant="subtitle2" gutterBottom color="primary">
        Step 3: Add Optional Configuration Files
      </Typography>
      <Box component="ul" sx={{ pl: 3, mt: 0, mb: 2, color: 'text.secondary', fontSize: '0.875rem' }}>
        <li><strong>packages/agents/*</strong> - Add standalone agent packages and reference them from <code>agent_packages</code></li>
        <li><strong>packages/jobs/*</strong> - Add standalone job packages to install with the bundle</li>
        <li><strong>users.yaml</strong> - Pre-create user accounts and memberships inside the ecosystem folder</li>
        <li><strong>social_rooms.yaml</strong> - Create social rooms inside the ecosystem folder</li>
        <li><strong>documents/</strong> folder - Include Markdown, text, HTML, or PDF files to seed as content</li>
      </Box>

      <Typography variant="subtitle2" gutterBottom color="primary">
        Step 4: Create the ZIP File
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Compress the bundle into a ZIP file. The ZIP should contain a single root directory
        that contains the <code>packages/</code> tree:
      </Typography>
      <Box
        component="pre"
        sx={{
          fontFamily: 'monospace',
          fontSize: '0.8rem',
          bgcolor: 'grey.100',
          p: 1.5,
          borderRadius: 1,
          mb: 2,
          overflow: 'auto',
        }}
      >
{`my-ecosystem-bundle.zip
└── my-ecosystem-bundle/
    └── packages/
        ├── platform/
        │   ├── manifest.json        ← Required
        │   └── ecosystems/
        │       └── my-ecosystem/
        │           ├── ecosystem.yaml ← Required
        │           ├── users.yaml
        │           └── documents/
        │               ├── guide.md
        │               └── faq.md
        └── agents/
            └── primary-agent/
                ├── manifest.json
                └── agent.yaml`}
      </Box>

      <Typography variant="subtitle2" gutterBottom color="primary">
        Step 5: Upload and Import
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Drag and drop your ZIP file below, or click to select it. The system will validate 
        the structure and show you a preview before importing. Once confirmed, the ecosystem 
        and all its resources will be created.
      </Typography>

      <Alert severity="warning" sx={{ mt: 2 }}>
        <AlertTitle>Important Notes</AlertTitle>
        <Box component="ul" sx={{ pl: 2, m: 0, fontSize: '0.875rem' }}>
          <li>The ecosystem slug must be unique - you cannot import an ecosystem that already exists</li>
          <li>Model configurations inherit from the Admin ecosystem by default</li>
          <li>Documents in the <code>documents/</code> folder will be processed for RAG if enabled</li>
          <li>Large imports with many documents may take several minutes to complete</li>
        </Box>
      </Alert>
    </Paper>
  );

  return (
    <Box>
      <Typography variant="h5" gutterBottom>
        Import Ecosystem
      </Typography>
      <Typography color="text.secondary" sx={{ mb: 3 }}>
        Create a new ecosystem by uploading a ZIP file containing a package bundle.
        This feature allows you to add ecosystems after the initial platform deployment.
      </Typography>

      {/* Instructions section */}
      {renderInstructions()}

      {/* Template and examples section */}
      {renderTemplateInfo()}

      {/* Validation/Import errors */}
      {renderErrors()}

      {/* Upload section header */}
      {(step === 'select' || step === 'error') && !isValidating && (
        <>
          <Divider sx={{ my: 3 }} />
          <Typography variant="subtitle1" gutterBottom sx={{ fontWeight: 600 }}>
            Upload Ecosystem ZIP
          </Typography>
        </>
      )}

      {/* Loading state */}
      {isValidating && (
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', py: 4 }}>
          <CircularProgress sx={{ mr: 2 }} />
          <Typography>Validating ZIP file...</Typography>
        </Box>
      )}

      {/* Importing state */}
      {step === 'importing' && (
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', py: 4 }}>
          <CircularProgress sx={{ mr: 2 }} />
          <Typography>Importing ecosystem... This may take a moment.</Typography>
        </Box>
      )}

      {/* Step: Select file */}
      {step === 'select' && !isValidating && renderDropZone()}

      {/* Step: Preview */}
      {step === 'preview' && renderPreview()}

      {/* Step: Complete */}
      {step === 'complete' && renderResult()}

      {/* Step: Error with retry option */}
      {step === 'error' && !isValidating && (
        <Box sx={{ mt: 2 }}>
          {renderDropZone()}
        </Box>
      )}
    </Box>
  );
}
