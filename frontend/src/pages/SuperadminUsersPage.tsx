import React, { useEffect, useState } from 'react'
import EditIcon from '@mui/icons-material/Edit'
import EmailIcon from '@mui/icons-material/Email'
import LinkIcon from '@mui/icons-material/Link'
import LocationOnIcon from '@mui/icons-material/LocationOn'
import PublicIcon from '@mui/icons-material/Public'
import VerifiedIcon from '@mui/icons-material/Verified'
import VisibilityIcon from '@mui/icons-material/Visibility'
import {
  Avatar,
  Box,
  Button,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControlLabel,
  Grid,
  IconButton,
  Link,
  Paper,
  Switch,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { DataGrid, GridColDef } from '@mui/x-data-grid'
import axios from 'axios'
import { useToast } from '../components/ToastContext'
import { formatDateTime } from '../utils/dateTime'
import { GameChip, GameDialog, GameTooltip } from '../components/game'

interface User {
  id: number;
  username: string;
  email: string;
  first_name: string | null;
  last_name: string | null;
  avatar_url: string | null;
  bio: string | null;
  location: string | null;
  website_url: string | null;
  social_links: Record<string, string> | null;
  timezone: string | null;
  is_active: boolean;
  is_superuser: boolean;
  is_email_verified: boolean;
  is_verified: boolean;
  ap_federation_enabled: boolean;
  ap_discoverable: boolean;
  ap_indexable: boolean;
  profile_completeness: number;
  created_at: string;
  last_login_at: string | null;
  login_count: number;
  ecosystems: EcosystemMembership[];
}

interface EcosystemMembership {
  ecosystem_id: number;
  ecosystem_name: string;
  ecosystem_slug: string;
  role: string;
  joined_at: string;
}

interface TabPanelProps {
  children?: React.ReactNode;
  index: number;
  value: number;
}

function TabPanel(props: TabPanelProps) {
  const { children, value, index, ...other } = props;
  return (
    <div role="tabpanel" hidden={value !== index} {...other}>
      {value === index && <Box sx={{ pt: 2 }}>{children}</Box>}
    </div>
  );
}

export default function SuperadminUsersPage() {
  const { showToast } = useToast();
  const [users, setUsers] = useState<User[]>([]);
  const [loading, setLoading] = useState(false);
  const [selectedUser, setSelectedUser] = useState<User | null>(null);
  const [userDialogOpen, setUserDialogOpen] = useState(false);
  const [editMode, setEditMode] = useState(false);
  const [editForm, setEditForm] = useState<Partial<User>>({});
  const [saving, setSaving] = useState(false);
  const [tabValue, setTabValue] = useState(0);

  const fetchUsers = async () => {
    setLoading(true);
    try {
      const res = await axios.get('/api/admin/users');
      setUsers(res.data || []);
    } catch (err: any) {
      showToast('Failed to load users', 'error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchUsers();
  }, []);

  const handleViewUser = (user: User) => {
    setSelectedUser(user);
    setEditForm(user);
    setEditMode(false);
    setTabValue(0);
    setUserDialogOpen(true);
  };

  const toggleSuperuser = async (userId: number, currentStatus: boolean) => {
    try {
      await axios.post(`/api/admin/users/${userId}/toggle-superuser`, { superuser: !currentStatus });
      showToast('User status updated', 'success');
      fetchUsers();
    } catch (err: any) {
      showToast('Failed to update user status', 'error');
    }
  };

  const toggleActive = async (userId: number, currentStatus: boolean) => {
    try {
      await axios.post(`/api/admin/users/${userId}/toggle-active`, { active: !currentStatus });
      showToast('User status updated', 'success');
      fetchUsers();
    } catch (err: any) {
      showToast('Failed to update user status', 'error');
    }
  };

  const toggleVerified = async (userId: number, currentStatus: boolean) => {
    try {
      await axios.post(`/api/admin/users/${userId}/toggle-verified`, { verified: !currentStatus });
      showToast('Verification status updated', 'success');
      fetchUsers();
      if (selectedUser && selectedUser.id === userId) {
        setSelectedUser({ ...selectedUser, is_verified: !currentStatus });
      }
    } catch (err: any) {
      showToast('Failed to update verification status', 'error');
    }
  };

  const handleSaveProfile = async () => {
    if (!selectedUser) return;
    setSaving(true);
    try {
      await axios.put(`/api/admin/users/${selectedUser.id}/profile`, {
        first_name: editForm.first_name,
        last_name: editForm.last_name,
        bio: editForm.bio,
        location: editForm.location,
        website_url: editForm.website_url,
        social_links: editForm.social_links,
        timezone: editForm.timezone,
        ap_federation_enabled: editForm.ap_federation_enabled,
        ap_discoverable: editForm.ap_discoverable,
        ap_indexable: editForm.ap_indexable,
      });
      showToast('Profile updated', 'success');
      setEditMode(false);
      fetchUsers();
      // Update selected user
      setSelectedUser({ ...selectedUser, ...editForm });
    } catch (err: any) {
      showToast(err.response?.data?.detail || 'Failed to update profile', 'error');
    } finally {
      setSaving(false);
    }
  };

  const getDisplayName = (user: User) => {
    if (user.first_name || user.last_name) {
      return `${user.first_name || ''} ${user.last_name || ''}`.trim();
    }
    return user.username;
  };

  const columns: GridColDef[] = [
    { field: 'id', headerName: 'ID', width: 70 },
    {
      field: 'user',
      headerName: 'User',
      flex: 1.5,
      renderCell: (params) => (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Avatar src={params.row.avatar_url} sx={{ width: 32, height: 32 }}>
            {params.row.username?.[0]?.toUpperCase()}
          </Avatar>
          <Box>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              <Typography variant="body2" fontWeight="medium">
                {getDisplayName(params.row)}
              </Typography>
              {params.row.is_verified && (
                <VerifiedIcon sx={{ fontSize: 16, color: 'primary.main' }} />
              )}
            </Box>
            <Typography variant="caption" color="text.secondary">
              @{params.row.username}
            </Typography>
          </Box>
        </Box>
      ),
    },
    { field: 'email', headerName: 'Email', flex: 1 },
    {
      field: 'is_superuser',
      headerName: 'Role',
      width: 120,
      renderCell: (params) => (
        <GameChip
          label={params.value ? 'Superadmin' : 'User'}
          color={params.value ? 'primary' : 'default'}
          size="small"
          variant={params.value ? 'filled' : 'outlined'}
        />
      ),
    },
    {
      field: 'is_active',
      headerName: 'Status',
      width: 100,
      renderCell: (params) => (
        <GameChip
          label={params.value ? 'Active' : 'Inactive'}
          color={params.value ? 'success' : 'error'}
          size="small"
        />
      ),
    },
    {
      field: 'profile_completeness',
      headerName: 'Profile',
      width: 100,
      renderCell: (params) => (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Box
            sx={{
              width: 50,
              height: 6,
              bgcolor: 'grey.200',
              borderRadius: 1,
              overflow: 'hidden',
            }}
          >
            <Box
              sx={{
                width: `${params.value || 0}%`,
                height: '100%',
                bgcolor:
                  (params.value || 0) >= 80
                    ? 'success.main'
                    : (params.value || 0) >= 50
                    ? 'warning.main'
                    : 'error.main',
              }}
            />
          </Box>
          <Typography variant="caption">{params.value || 0}%</Typography>
        </Box>
      ),
    },
    {
      field: 'ecosystems',
      headerName: 'Ecosystems',
      width: 120,
      renderCell: (params) => {
        const count = (params.value || []).length;
        return (
          <GameChip label={`${count} ecosystem${count !== 1 ? 's' : ''}`} size="small" variant="outlined" />
        );
      },
    },
    {
      field: 'created_at',
      headerName: 'Created',
      width: 120,
      valueGetter: ({ value }) => formatDateTime(value),
    },
    {
      field: 'actions',
      headerName: 'Actions',
      width: 120,
      sortable: false,
      renderCell: (params) => (
        <Box>
          <GameTooltip title="View Details">
            <IconButton onClick={() => handleViewUser(params.row)} size="small">
              <VisibilityIcon />
            </IconButton>
          </GameTooltip>
          <GameTooltip title="Edit">
            <IconButton
              onClick={() => {
                handleViewUser(params.row);
                setEditMode(true);
              }}
              size="small"
            >
              <EditIcon />
            </IconButton>
          </GameTooltip>
        </Box>
      ),
    },
  ];

  return (
    <Box sx={{ p: 3 }}>
      <Typography variant="h4" gutterBottom>
        User Management
      </Typography>
      <Typography variant="body1" color="text.secondary" sx={{ mb: 3 }}>
        Manage all users across all ecosystems. View user details, profiles, and ecosystem memberships.
      </Typography>

      <Paper sx={{ height: 600, width: '100%' }}>
        <DataGrid
          rows={users}
          columns={columns}
          loading={loading}
          getRowId={(row) => row.id}
          initialState={{
            pagination: {
              paginationModel: { pageSize: 10 },
            },
          }}
          pageSizeOptions={[10, 25, 50]}
          disableRowSelectionOnClick
        />
      </Paper>

      {/* User Details Dialog */}
      <GameDialog compat
        open={userDialogOpen}
        onClose={() => {
          setUserDialogOpen(false);
          setEditMode(false);
        }}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
            <Avatar src={selectedUser?.avatar_url || undefined} sx={{ width: 48, height: 48 }}>
              {selectedUser?.username?.[0]?.toUpperCase()}
            </Avatar>
            <Box>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <Typography variant="h6">{selectedUser && getDisplayName(selectedUser)}</Typography>
                {selectedUser?.is_verified && <VerifiedIcon color="primary" />}
              </Box>
              <Typography variant="body2" color="text.secondary">
                @{selectedUser?.username} | {selectedUser?.email}
              </Typography>
            </Box>
          </Box>
        </DialogTitle>
        <DialogContent>
          {selectedUser && (
            <>
              <Tabs value={tabValue} onChange={(_, v) => setTabValue(v)} sx={{ mb: 2 }}>
                <Tab label="Profile" />
                <Tab label="Account" />
                <Tab label="Ecosystems" />
                <Tab label="Federation" />
              </Tabs>

              <TabPanel value={tabValue} index={0}>
                {/* Profile Tab */}
                <Grid container spacing={2}>
                  <Grid item xs={12} md={6}>
                    <TextField
                      label="First Name"
                      value={editMode ? editForm.first_name || '' : selectedUser.first_name || ''}
                      onChange={(e) => setEditForm({ ...editForm, first_name: e.target.value })}
                      fullWidth
                      size="small"
                      disabled={!editMode}
                    />
                  </Grid>
                  <Grid item xs={12} md={6}>
                    <TextField
                      label="Last Name"
                      value={editMode ? editForm.last_name || '' : selectedUser.last_name || ''}
                      onChange={(e) => setEditForm({ ...editForm, last_name: e.target.value })}
                      fullWidth
                      size="small"
                      disabled={!editMode}
                    />
                  </Grid>
                  <Grid item xs={12}>
                    <TextField
                      label="Bio"
                      value={editMode ? editForm.bio || '' : selectedUser.bio || ''}
                      onChange={(e) => setEditForm({ ...editForm, bio: e.target.value })}
                      fullWidth
                      size="small"
                      multiline
                      rows={3}
                      disabled={!editMode}
                    />
                  </Grid>
                  <Grid item xs={12} md={6}>
                    <TextField
                      label="Location"
                      value={editMode ? editForm.location || '' : selectedUser.location || ''}
                      onChange={(e) => setEditForm({ ...editForm, location: e.target.value })}
                      fullWidth
                      size="small"
                      disabled={!editMode}
                      InputProps={{
                        startAdornment: <LocationOnIcon sx={{ mr: 1, color: 'text.secondary' }} />,
                      }}
                    />
                  </Grid>
                  <Grid item xs={12} md={6}>
                    <TextField
                      label="Website"
                      value={editMode ? editForm.website_url || '' : selectedUser.website_url || ''}
                      onChange={(e) => setEditForm({ ...editForm, website_url: e.target.value })}
                      fullWidth
                      size="small"
                      disabled={!editMode}
                      InputProps={{
                        startAdornment: <LinkIcon sx={{ mr: 1, color: 'text.secondary' }} />,
                      }}
                    />
                  </Grid>
                  <Grid item xs={12} md={6}>
                    <TextField
                      label="Timezone"
                      value={editMode ? editForm.timezone || '' : selectedUser.timezone || ''}
                      onChange={(e) => setEditForm({ ...editForm, timezone: e.target.value })}
                      fullWidth
                      size="small"
                      disabled={!editMode}
                    />
                  </Grid>
                  <Grid item xs={12} md={6}>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, height: '100%' }}>
                      <Typography variant="body2">Profile Completeness:</Typography>
                      <GameChip
                        label={`${selectedUser.profile_completeness || 0}%`}
                        color={
                          (selectedUser.profile_completeness || 0) >= 80
                            ? 'success'
                            : (selectedUser.profile_completeness || 0) >= 50
                            ? 'warning'
                            : 'error'
                        }
                        size="small"
                      />
                    </Box>
                  </Grid>
                  <Grid item xs={12}>
                    <Divider sx={{ my: 1 }} />
                    <Typography variant="subtitle2" gutterBottom>
                      Social Links
                    </Typography>
                    <Grid container spacing={2}>
                      <Grid item xs={12} md={4}>
                        <TextField
                          label="Twitter/X"
                          value={
                            editMode
                              ? editForm.social_links?.twitter || ''
                              : selectedUser.social_links?.twitter || ''
                          }
                          onChange={(e) =>
                            setEditForm({
                              ...editForm,
                              social_links: { ...editForm.social_links, twitter: e.target.value },
                            })
                          }
                          fullWidth
                          size="small"
                          disabled={!editMode}
                        />
                      </Grid>
                      <Grid item xs={12} md={4}>
                        <TextField
                          label="LinkedIn"
                          value={
                            editMode
                              ? editForm.social_links?.linkedin || ''
                              : selectedUser.social_links?.linkedin || ''
                          }
                          onChange={(e) =>
                            setEditForm({
                              ...editForm,
                              social_links: { ...editForm.social_links, linkedin: e.target.value },
                            })
                          }
                          fullWidth
                          size="small"
                          disabled={!editMode}
                        />
                      </Grid>
                      <Grid item xs={12} md={4}>
                        <TextField
                          label="GitHub"
                          value={
                            editMode
                              ? editForm.social_links?.github || ''
                              : selectedUser.social_links?.github || ''
                          }
                          onChange={(e) =>
                            setEditForm({
                              ...editForm,
                              social_links: { ...editForm.social_links, github: e.target.value },
                            })
                          }
                          fullWidth
                          size="small"
                          disabled={!editMode}
                        />
                      </Grid>
                    </Grid>
                  </Grid>
                </Grid>
              </TabPanel>

              <TabPanel value={tabValue} index={1}>
                {/* Account Tab */}
                <Grid container spacing={2}>
                  <Grid item xs={12} md={6}>
                    <TextField
                      label="Username"
                      value={selectedUser.username}
                      fullWidth
                      size="small"
                      disabled
                    />
                  </Grid>
                  <Grid item xs={12} md={6}>
                    <TextField label="Email" value={selectedUser.email} fullWidth size="small" disabled />
                  </Grid>
                  <Grid item xs={12} md={6}>
                    <TextField
                      label="Created"
                      value={formatDateTime(selectedUser.created_at)}
                      fullWidth
                      size="small"
                      disabled
                    />
                  </Grid>
                  <Grid item xs={12} md={6}>
                    <TextField
                      label="Last Login"
                      value={selectedUser.last_login_at ? formatDateTime(selectedUser.last_login_at) : 'Never'}
                      fullWidth
                      size="small"
                      disabled
                    />
                  </Grid>
                  <Grid item xs={12} md={6}>
                    <TextField
                      label="Login Count"
                      value={selectedUser.login_count || 0}
                      fullWidth
                      size="small"
                      disabled
                    />
                  </Grid>
                  <Grid item xs={12}>
                    <Divider sx={{ my: 1 }} />
                    <Typography variant="subtitle2" gutterBottom>
                      Status & Permissions
                    </Typography>
                    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
                      <GameChip
                        label={selectedUser.is_active ? 'Active' : 'Inactive'}
                        color={selectedUser.is_active ? 'success' : 'error'}
                        onClick={() => toggleActive(selectedUser.id, selectedUser.is_active)}
                      />
                      <GameChip
                        label={selectedUser.is_superuser ? 'Superadmin' : 'Regular User'}
                        color={selectedUser.is_superuser ? 'primary' : 'default'}
                        onClick={() => toggleSuperuser(selectedUser.id, selectedUser.is_superuser)}
                      />
                      <GameChip
                        icon={<EmailIcon />}
                        label={selectedUser.is_email_verified ? 'Email Verified' : 'Email Not Verified'}
                        color={selectedUser.is_email_verified ? 'success' : 'warning'}
                        variant="outlined"
                      />
                      <GameChip
                        icon={<VerifiedIcon />}
                        label={selectedUser.is_verified ? 'Verified Badge' : 'Not Verified'}
                        color={selectedUser.is_verified ? 'primary' : 'default'}
                        variant="outlined"
                        onClick={() => toggleVerified(selectedUser.id, selectedUser.is_verified)}
                      />
                    </Box>
                  </Grid>
                </Grid>
              </TabPanel>

              <TabPanel value={tabValue} index={2}>
                {/* Ecosystems Tab */}
                {selectedUser.ecosystems.length === 0 ? (
                  <Typography color="text.secondary">No ecosystem memberships</Typography>
                ) : (
                  <Grid container spacing={2}>
                    {selectedUser.ecosystems.map((membership, index) => (
                      <Grid item xs={12} md={6} key={index}>
                        <Paper sx={{ p: 2 }} variant="outlined">
                          <Typography variant="subtitle1" fontWeight="medium">
                            {membership.ecosystem_name}
                          </Typography>
                          <Typography variant="body2" color="text.secondary">
                            Role:{' '}
                            <GameChip
                              label={membership.role}
                              size="small"
                              color={membership.role === 'admin' ? 'primary' : 'default'}
                            />
                          </Typography>
                          <Typography variant="caption" color="text.secondary">
                            Joined: {formatDateTime(membership.joined_at)}
                          </Typography>
                          <Box sx={{ mt: 1 }}>
                            <Button
                              size="small"
                              variant="outlined"
                              onClick={() =>
                                window.open(`/ecosystem/${membership.ecosystem_slug}/dashboard`, '_blank')
                              }
                            >
                              View Ecosystem
                            </Button>
                          </Box>
                        </Paper>
                      </Grid>
                    ))}
                  </Grid>
                )}
              </TabPanel>

              <TabPanel value={tabValue} index={3}>
                {/* Federation Tab */}
                <Grid container spacing={2}>
                  <Grid item xs={12}>
                    <Typography variant="body2" color="text.secondary" gutterBottom>
                      ActivityPub federation settings control how this user appears across the fediverse
                      (Mastodon, etc.).
                    </Typography>
                  </Grid>
                  <Grid item xs={12}>
                    <FormControlLabel
                      control={
                        <Switch
                          checked={
                            editMode
                              ? editForm.ap_federation_enabled ?? true
                              : selectedUser.ap_federation_enabled
                          }
                          onChange={(e) =>
                            setEditForm({ ...editForm, ap_federation_enabled: e.target.checked })
                          }
                          disabled={!editMode}
                        />
                      }
                      label="Enable Federation"
                    />
                    <Typography variant="caption" color="text.secondary" display="block">
                      Allow this user's profile to be visible across federated networks
                    </Typography>
                  </Grid>
                  <Grid item xs={12}>
                    <FormControlLabel
                      control={
                        <Switch
                          checked={
                            editMode ? editForm.ap_discoverable ?? true : selectedUser.ap_discoverable
                          }
                          onChange={(e) =>
                            setEditForm({ ...editForm, ap_discoverable: e.target.checked })
                          }
                          disabled={!editMode}
                        />
                      }
                      label="Appear in Directories"
                    />
                    <Typography variant="caption" color="text.secondary" display="block">
                      Show in public user directories and search results
                    </Typography>
                  </Grid>
                  <Grid item xs={12}>
                    <FormControlLabel
                      control={
                        <Switch
                          checked={editMode ? editForm.ap_indexable ?? false : selectedUser.ap_indexable}
                          onChange={(e) => setEditForm({ ...editForm, ap_indexable: e.target.checked })}
                          disabled={!editMode}
                        />
                      }
                      label="Allow Search Engine Indexing"
                    />
                    <Typography variant="caption" color="text.secondary" display="block">
                      Allow search engines to index this user's public profile
                    </Typography>
                  </Grid>
                  <Grid item xs={12}>
                    <Divider sx={{ my: 1 }} />
                    <Typography variant="subtitle2" gutterBottom>
                      Federation URLs
                    </Typography>
                    <Typography variant="body2" color="text.secondary">
                      WebFinger:{' '}
                      <Link
                        href={`/.well-known/webfinger?resource=acct:${selectedUser.username}@${window.location.host}`}
                        target="_blank"
                      >
                        acct:{selectedUser.username}@{window.location.host}
                      </Link>
                    </Typography>
                    <Typography variant="body2" color="text.secondary">
                      Actor URL:{' '}
                      <Link href={`/ap/users/${selectedUser.username}`} target="_blank">
                        /ap/users/{selectedUser.username}
                      </Link>
                    </Typography>
                  </Grid>
                </Grid>
              </TabPanel>
            </>
          )}
        </DialogContent>
        <DialogActions>
          {editMode ? (
            <>
              <Button onClick={() => setEditMode(false)}>Cancel</Button>
              <Button variant="contained" onClick={handleSaveProfile} disabled={saving}>
                {saving ? 'Saving...' : 'Save Changes'}
              </Button>
            </>
          ) : (
            <>
              <Button onClick={() => setUserDialogOpen(false)}>Close</Button>
              <Button variant="outlined" onClick={() => setEditMode(true)}>
                Edit Profile
              </Button>
            </>
          )}
        </DialogActions>
      </GameDialog>
    </Box>
  );
}
