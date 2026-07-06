import React, { useEffect, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import CopyIcon from '@mui/icons-material/ContentCopy'
import DeleteIcon from '@mui/icons-material/Delete'
import VisibilityIcon from '@mui/icons-material/Visibility'
import VisibilityOffIcon from '@mui/icons-material/VisibilityOff'
import {
  Alert,
  Box,
  Button,
  Checkbox,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  FormControlLabel,
  FormGroup,
  FormLabel,
  IconButton,
  InputAdornment,
  TextField,
  Typography
} from '@mui/material'
import { createOAuth2Client, updateOAuth2Client } from '../../api'
import { OAuth2ClientCreate, OAuth2ClientResponse, OAuth2ClientUpdate } from '../../types'
import { GameChip, GameDialog } from '../game'

interface OAuth2ClientFormProps {
  client?: OAuth2ClientResponse | null;
  onClose: () => void;
  onSuccess: () => void;
}

const AVAILABLE_SCOPES = [
  { value: 'read', label: 'Read', description: 'Read access to user data' },
  { value: 'write', label: 'Write', description: 'Write access to user data' },
  { value: 'ecosystem', label: 'Ecosystem', description: 'Access to ecosystem-specific data' },
  { value: 'admin', label: 'Admin', description: 'Administrative access' }
];

export const OAuth2ClientForm: React.FC<OAuth2ClientFormProps> = ({
  client,
  onClose,
  onSuccess
}) => {
  const [formData, setFormData] = useState({
    client_id: '',
    client_secret: '',
    name: '',
    redirect_uris: [''],
    scopes: ['read', 'write'],
    is_active: true
  });
  const [redirectUriInput, setRedirectUriInput] = useState('');
  const [showSecret, setShowSecret] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [generatedSecret, setGeneratedSecret] = useState<string | null>(null);

  const isEditing = !!client;

  useEffect(() => {
    if (client) {
      setFormData({
        client_id: client.client_id,
        client_secret: '', // Don't show existing secret
        name: client.name,
        redirect_uris: client.redirect_uris.length > 0 ? client.redirect_uris : [''],
        scopes: client.scopes,
        is_active: client.is_active
      });
    } else {
      // Generate a default client ID for new clients
      const defaultClientId = `laborforge_${Date.now()}`;
      setFormData(prev => ({
        ...prev,
        client_id: defaultClientId
      }));
    }
  }, [client]);

  const generateSecret = () => {
    const array = new Uint8Array(32);
    crypto.getRandomValues(array);
    const secret = Array.from(array, byte => byte.toString(16).padStart(2, '0')).join('');
    setGeneratedSecret(secret);
    setFormData(prev => ({ ...prev, client_secret: secret }));
  };

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
  };

  const handleInputChange = (field: string, value: any) => {
    setFormData(prev => ({ ...prev, [field]: value }));
  };

  const handleRedirectUriAdd = () => {
    if (redirectUriInput.trim()) {
      setFormData(prev => ({
        ...prev,
        redirect_uris: [...prev.redirect_uris.filter(uri => uri.trim()), redirectUriInput.trim()]
      }));
      setRedirectUriInput('');
    }
  };

  const handleRedirectUriRemove = (index: number) => {
    setFormData(prev => ({
      ...prev,
      redirect_uris: prev.redirect_uris.filter((_, i) => i !== index)
    }));
  };

  const handleScopeToggle = (scope: string) => {
    setFormData(prev => ({
      ...prev,
      scopes: prev.scopes.includes(scope)
        ? prev.scopes.filter(s => s !== scope)
        : [...prev.scopes, scope]
    }));
  };

  const validateForm = () => {
    if (!formData.client_id.trim()) {
      setError('Client ID is required');
      return false;
    }
    if (!formData.name.trim()) {
      setError('Client name is required');
      return false;
    }
    if (!isEditing && !formData.client_secret.trim()) {
      setError('Client secret is required');
      return false;
    }
    if (formData.redirect_uris.length === 0 || formData.redirect_uris.every(uri => !uri.trim())) {
      setError('At least one redirect URI is required');
      return false;
    }
    if (formData.scopes.length === 0) {
      setError('At least one scope is required');
      return false;
    }
    return true;
  };

  const handleSubmit = async () => {
    if (!validateForm()) return;

    try {
      setLoading(true);
      setError(null);

      const cleanRedirectUris = formData.redirect_uris.filter(uri => uri.trim());

      if (isEditing) {
        const updateData: OAuth2ClientUpdate = {
          name: formData.name,
          redirect_uris: cleanRedirectUris,
          scopes: formData.scopes,
          is_active: formData.is_active
        };
        await updateOAuth2Client(formData.client_id, updateData);
      } else {
        const createData: OAuth2ClientCreate = {
          client_id: formData.client_id,
          client_secret: formData.client_secret,
          name: formData.name,
          redirect_uris: cleanRedirectUris,
          scopes: formData.scopes,
          is_active: formData.is_active
        };
        await createOAuth2Client(createData);
      }

      onSuccess();
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Failed to save OAuth2 client');
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <DialogTitle>
        {isEditing ? 'Edit OAuth2 Client' : 'Create OAuth2 Client'}
      </DialogTitle>
      <DialogContent>
        {error && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {error}
          </Alert>
        )}

        <Box display="flex" flexDirection="column" gap={3} sx={{ pt: 1 }}>
          {/* Client ID */}
          <TextField
            label="Client ID"
            value={formData.client_id}
            onChange={(e) => handleInputChange('client_id', e.target.value)}
            fullWidth
            required
            disabled={isEditing} // Don't allow changing client ID when editing
            helperText={isEditing ? "Client ID cannot be changed after creation" : "Unique identifier for the OAuth2 client"}
          />

          {/* Client Secret */}
          {!isEditing && (
            <Box>
              <TextField
                label="Client Secret"
                type={showSecret ? 'text' : 'password'}
                value={formData.client_secret}
                onChange={(e) => handleInputChange('client_secret', e.target.value)}
                fullWidth
                required
                helperText="Keep this secret secure. It will not be shown again after creation."
                InputProps={{
                  endAdornment: (
                    <InputAdornment position="end">
                      <IconButton
                        onClick={() => setShowSecret(!showSecret)}
                        edge="end"
                      >
                        {showSecret ? <VisibilityOffIcon /> : <VisibilityIcon />}
                      </IconButton>
                      <IconButton
                        onClick={generateSecret}
                        edge="end"
                        title="Generate random secret"
                      >
                        <AddIcon />
                      </IconButton>
                      {generatedSecret && (
                        <IconButton
                          onClick={() => copyToClipboard(formData.client_secret)}
                          edge="end"
                          title="Copy to clipboard"
                        >
                          <CopyIcon />
                        </IconButton>
                      )}
                    </InputAdornment>
                  )
                }}
              />
              {generatedSecret && (
                <Alert severity="info" sx={{ mt: 1 }}>
                  Secret generated! Make sure to copy and save it securely.
                </Alert>
              )}
            </Box>
          )}

          {/* Client Name */}
          <TextField
            label="Client Name"
            value={formData.name}
            onChange={(e) => handleInputChange('name', e.target.value)}
            fullWidth
            required
            helperText="Human-readable name for the OAuth2 client"
          />

          {/* Redirect URIs */}
          <Box>
            <Typography variant="subtitle2" gutterBottom>
              Redirect URIs
            </Typography>
            <Box display="flex" gap={1} mb={1}>
              <TextField
                label="Add Redirect URI"
                value={redirectUriInput}
                onChange={(e) => setRedirectUriInput(e.target.value)}
                fullWidth
                placeholder="https://example.com/oauth/callback"
                onKeyPress={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    handleRedirectUriAdd();
                  }
                }}
              />
              <Button
                variant="outlined"
                startIcon={<AddIcon />}
                onClick={handleRedirectUriAdd}
                disabled={!redirectUriInput.trim()}
              >
                Add
              </Button>
            </Box>
            <Box display="flex" flexWrap="wrap" gap={1}>
              {formData.redirect_uris.map((uri, index) => (
                <GameChip
                  key={index}
                  label={uri}
                  onDelete={() => handleRedirectUriRemove(index)}
                  color="primary"
                  variant="outlined"
                />
              ))}
            </Box>
          </Box>

          {/* Scopes */}
          <FormControl component="fieldset">
            <FormLabel component="legend">Scopes</FormLabel>
            <FormGroup>
              {AVAILABLE_SCOPES.map((scope) => (
                <FormControlLabel
                  key={scope.value}
                  control={
                    <Checkbox
                      checked={formData.scopes.includes(scope.value)}
                      onChange={() => handleScopeToggle(scope.value)}
                    />
                  }
                  label={
                    <Box>
                      <Typography variant="body2" fontWeight="medium">
                        {scope.label}
                      </Typography>
                      <Typography variant="caption" color="text.secondary">
                        {scope.description}
                      </Typography>
                    </Box>
                  }
                />
              ))}
            </FormGroup>
          </FormControl>

          {/* Active Status */}
          <FormControlLabel
            control={
              <Checkbox
                checked={formData.is_active}
                onChange={(e) => handleInputChange('is_active', e.target.checked)}
              />
            }
            label="Active (client can be used for authentication)"
          />
        </Box>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={loading}>
          Cancel
        </Button>
        <Button
          onClick={handleSubmit}
          variant="contained"
          disabled={loading}
        >
          {isEditing ? 'Update Client' : 'Create Client'}
        </Button>
      </DialogActions>
    </>
  );
};
