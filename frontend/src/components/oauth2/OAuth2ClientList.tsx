import React, { useEffect, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import CancelIcon from '@mui/icons-material/Cancel'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import RefreshIcon from '@mui/icons-material/Refresh'
import ViewIcon from '@mui/icons-material/Visibility'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  Typography
} from '@mui/material'
import { deactivateOAuth2Client, getOAuth2Clients } from '../../api'
import { OAuth2ClientResponse } from '../../types'
import { LoadingIndicator } from '../loading'
import { OAuth2ClientDetails } from './OAuth2ClientDetails'
import { OAuth2ClientForm } from './OAuth2ClientForm'
import { GameChip, GameDataTable, GameDialog, GameTooltip } from '../game'
import type { GameTableColumn } from '../game'

interface OAuth2ClientListProps {
  onClientSelect?: (client: OAuth2ClientResponse) => void;
}

interface OAuth2ColumnsArgs {
  handleViewClient: (client: OAuth2ClientResponse) => void;
  handleEditClient: (client: OAuth2ClientResponse) => void;
  handleDeleteClient: (client: OAuth2ClientResponse) => void;
  formatDate: (dateString: string) => string;
}

const oauth2Columns = ({
  handleViewClient,
  handleEditClient,
  handleDeleteClient,
  formatDate,
}: OAuth2ColumnsArgs): GameTableColumn<OAuth2ClientResponse>[] => [
  {
    key: 'client_id',
    label: 'Client ID',
    render: (_v, client) => (
      <Typography variant="body2" fontFamily="monospace">
        {client.client_id}
      </Typography>
    ),
  },
  {
    key: 'name',
    label: 'Name',
    render: (_v, client) => (
      <Typography variant="body2" fontWeight="medium">
        {client.name}
      </Typography>
    ),
  },
  {
    key: 'status',
    label: 'Status',
    render: (_v, client) => (
      <GameChip
        icon={client.is_active ? <CheckCircleIcon /> : <CancelIcon />}
        label={client.is_active ? 'Active' : 'Inactive'}
        color={client.is_active ? 'success' : 'default'}
        size="small"
      />
    ),
  },
  {
    key: 'redirect_uris',
    label: 'Redirect URIs',
    render: (_v, client) => (
      <Typography variant="body2" color="text.secondary">
        {client.redirect_uris.length} URI{client.redirect_uris.length !== 1 ? 's' : ''}
      </Typography>
    ),
  },
  {
    key: 'scopes',
    label: 'Scopes',
    render: (_v, client) => (
      <Box display="flex" flexWrap="wrap" gap={0.5}>
        {client.scopes.slice(0, 2).map((scope) => (
          <GameChip key={scope} label={scope} size="small" variant="outlined" />
        ))}
        {client.scopes.length > 2 && (
          <GameChip
            label={`+${client.scopes.length - 2}`}
            size="small"
            variant="outlined"
            color="default"
          />
        )}
      </Box>
    ),
  },
  {
    key: 'created_at',
    label: 'Created',
    render: (_v, client) => (
      <Typography variant="body2" color="text.secondary">
        {formatDate(client.created_at)}
      </Typography>
    ),
  },
  {
    key: 'actions',
    label: 'Actions',
    align: 'right',
    render: (_v, client) => (
      <Box display="flex" gap={0.5} justifyContent="flex-end">
        <GameTooltip title="View Details">
          <IconButton size="small" onClick={() => handleViewClient(client)}>
            <ViewIcon />
          </IconButton>
        </GameTooltip>
        <GameTooltip title="Edit Client">
          <IconButton size="small" onClick={() => handleEditClient(client)}>
            <EditIcon />
          </IconButton>
        </GameTooltip>
        <GameTooltip title="Deactivate Client">
          <IconButton
            size="small"
            onClick={() => handleDeleteClient(client)}
            color="error"
          >
            <DeleteIcon />
          </IconButton>
        </GameTooltip>
      </Box>
    ),
  },
];

export const OAuth2ClientList: React.FC<OAuth2ClientListProps> = ({ onClientSelect }) => {
  const [clients, setClients] = useState<OAuth2ClientResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [editingClient, setEditingClient] = useState<OAuth2ClientResponse | null>(null);
  const [viewingClient, setViewingClient] = useState<OAuth2ClientResponse | null>(null);
  const [deletingClient, setDeletingClient] = useState<OAuth2ClientResponse | null>(null);

  useEffect(() => {
    fetchClients();
  }, []);

  const fetchClients = async () => {
    try {
      setLoading(true);
      setError(null);
      const response = await getOAuth2Clients();
      
      // Ensure response.data is an array
      if (Array.isArray(response.data)) {
        setClients(response.data);
      } else {
        console.error('OAuth2 clients API returned non-array data:', response.data);
        setClients([]);
        setError('Invalid response format from OAuth2 clients API');
      }
    } catch (err: any) {
      console.error('Error fetching OAuth2 clients:', err);
      setClients([]);
      setError(err.response?.data?.detail || 'Failed to fetch OAuth2 clients');
    } finally {
      setLoading(false);
    }
  };

  const handleCreateClient = () => {
    setEditingClient(null);
    setShowForm(true);
  };

  const handleEditClient = (client: OAuth2ClientResponse) => {
    setEditingClient(client);
    setShowForm(true);
  };

  const handleViewClient = (client: OAuth2ClientResponse) => {
    setViewingClient(client);
  };

  const handleDeleteClient = (client: OAuth2ClientResponse) => {
    setDeletingClient(client);
  };

  const confirmDeleteClient = async () => {
    if (!deletingClient) return;

    try {
      await deactivateOAuth2Client(deletingClient.client_id);
      await fetchClients();
      setDeletingClient(null);
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Failed to deactivate OAuth2 client');
    }
  };

  const handleFormClose = () => {
    setShowForm(false);
    setEditingClient(null);
  };

  const handleFormSuccess = () => {
    setShowForm(false);
    setEditingClient(null);
    fetchClients();
  };

  const formatDate = (dateString: string) => {
    return new Date(dateString).toLocaleDateString('en-US', {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit'
    });
  };

  if (loading) {
    return (
      <Box display="flex" justifyContent="center" alignItems="center" minHeight="200px">
        <LoadingIndicator variant="component" message="Loading OAuth2 clients..." />
      </Box>
    );
  }

  return (
    <Card>
      <CardHeader
        title="OAuth2 Clients"
        action={
          <Box display="flex" gap={1}>
            <Button
              variant="outlined"
              startIcon={<RefreshIcon />}
              onClick={fetchClients}
              disabled={loading}
            >
              Refresh
            </Button>
            <Button
              variant="contained"
              startIcon={<AddIcon />}
              onClick={handleCreateClient}
            >
              Create Client
            </Button>
          </Box>
        }
      />
      <CardContent>
        {error && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {error}
          </Alert>
        )}

        {clients.length === 0 ? (
          <Box textAlign="center" py={4}>
            <Typography variant="h6" color="text.secondary" gutterBottom>
              No OAuth2 clients found
            </Typography>
            <Typography variant="body2" color="text.secondary" paragraph>
              Create your first OAuth2 client to get started with OAuth2 integration.
            </Typography>
            <Button
              variant="contained"
              startIcon={<AddIcon />}
              onClick={handleCreateClient}
            >
              Create First Client
            </Button>
          </Box>
        ) : (
          <GameDataTable<OAuth2ClientResponse>
            data={clients}
            getRowKey={(client) => client.id}
            columns={oauth2Columns({ handleViewClient, handleEditClient, handleDeleteClient, formatDate })}
          />
        )}

        {/* OAuth2 Client Form Dialog */}
        <GameDialog compat
          open={showForm}
          onClose={handleFormClose}
          maxWidth="md"
          fullWidth
        >
          <OAuth2ClientForm
            client={editingClient}
            onClose={handleFormClose}
            onSuccess={handleFormSuccess}
          />
        </GameDialog>

        {/* OAuth2 Client Details Dialog */}
        <GameDialog compat
          open={!!viewingClient}
          onClose={() => setViewingClient(null)}
          maxWidth="md"
          fullWidth
        >
          {viewingClient && (
            <OAuth2ClientDetails
              client={viewingClient}
              onClose={() => setViewingClient(null)}
              onEdit={() => {
                setViewingClient(null);
                handleEditClient(viewingClient);
              }}
            />
          )}
        </GameDialog>

        {/* Delete Confirmation Dialog */}
        <GameDialog compat
          open={!!deletingClient}
          onClose={() => setDeletingClient(null)}
        >
          <DialogTitle>Deactivate OAuth2 Client</DialogTitle>
          <DialogContent>
            <Typography>
              Are you sure you want to deactivate the OAuth2 client "{deletingClient?.name}"?
              This action will prevent the client from being used for authentication.
            </Typography>
          </DialogContent>
          <DialogActions>
            <Button onClick={() => setDeletingClient(null)}>
              Cancel
            </Button>
            <Button onClick={confirmDeleteClient} color="error" variant="contained">
              Deactivate
            </Button>
          </DialogActions>
        </GameDialog>
      </CardContent>
    </Card>
  );
};
