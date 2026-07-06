import React, { useEffect, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import ArchitectureIcon from '@mui/icons-material/Architecture'
import ArticleIcon from '@mui/icons-material/Article'
import AssessmentIcon from '@mui/icons-material/Assessment'
import AssignmentIcon from '@mui/icons-material/Assignment'
import CodeIcon from '@mui/icons-material/Code'
import DeleteIcon from '@mui/icons-material/Delete'
import DescriptionIcon from '@mui/icons-material/Description'
import EditIcon from '@mui/icons-material/Edit'
import FileCopyIcon from '@mui/icons-material/FileCopy'
import FolderIcon from '@mui/icons-material/Folder'
import GavelIcon from '@mui/icons-material/Gavel'
import LockIcon from '@mui/icons-material/Lock'
import MenuBookIcon from '@mui/icons-material/MenuBook'
import NewReleasesIcon from '@mui/icons-material/NewReleases'
import PolicyIcon from '@mui/icons-material/Policy'
import PublicIcon from '@mui/icons-material/Public'
import SchoolIcon from '@mui/icons-material/School'
import ScienceIcon from '@mui/icons-material/Science'
import StorageIcon from '@mui/icons-material/Storage'
import {
  Alert,
  Box,
  Button,
  Card,
  CardActions,
  CardContent,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  Grid,
  InputLabel,
  MenuItem,
  Select,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { useEcosystem } from '../EcosystemProvider'
import { GameChip, GameDialog, GameTooltip } from '../game'

// Icon mapping for selection
const ICON_MAP: Record<string, React.ElementType> = {
    Article: ArticleIcon,
    Description: DescriptionIcon,
    MenuBook: MenuBookIcon,
    Assignment: AssignmentIcon,
    Science: ScienceIcon,
    Assessment: AssessmentIcon,
    School: SchoolIcon,
    Code: CodeIcon,
    Architecture: ArchitectureIcon,
    NewReleases: NewReleasesIcon,
    Policy: PolicyIcon,
    Gavel: GavelIcon,
    Folder: FolderIcon,
    Storage: StorageIcon,
    FileCopy: FileCopyIcon
};

interface Category {
    id: number;
    slug: string;
    name: string;
    description: string;
    icon: string;
    is_public: boolean;
    is_system: boolean;
    display_order: number;
    default_view_style?: 'file' | 'newsletter' | 'magazine' | null;
    document_count?: number;  // Number of documents in this category
}

interface CategoryFormData {
    slug: string;
    name: string;
    description: string;
    icon: string;
    is_public: boolean;
    default_view_style?: 'file' | 'newsletter' | 'magazine' | null;
}

export const CategoryManagement: React.FC = () => {
    const { id: ecosystemId } = useEcosystem();
    const [categories, setCategories] = useState<Category[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [openDialog, setOpenDialog] = useState(false);
    const [editingCategory, setEditingCategory] = useState<Category | null>(null);
    const [formData, setFormData] = useState<CategoryFormData>({
        slug: '',
        name: '',
        description: '',
        icon: 'Article',
        is_public: true,
        default_view_style: null,
    });

    useEffect(() => {
        if (ecosystemId) {
            fetchCategories();
        }
    }, [ecosystemId]);

    const fetchCategories = async () => {
        try {
            setLoading(true);
            const response = await fetch(`/api/ecosystems/${ecosystemId}/categories`, {
                credentials: 'include',
            });
            if (!response.ok) throw new Error('Failed to fetch categories');
            const data = await response.json();
            setCategories(data);
        } catch (err) {
            setError(err instanceof Error ? err.message : 'An error occurred');
        } finally {
            setLoading(false);
        }
    };

    const handleOpenDialog = (category?: Category) => {
        if (category) {
            setEditingCategory(category);
            setFormData({
                slug: category.slug,
                name: category.name,
                description: category.description || '',
                icon: category.icon,
                is_public: category.is_public,
                default_view_style: category.default_view_style ?? null,
            });
        } else {
            setEditingCategory(null);
            setFormData({
                slug: '',
                name: '',
                description: '',
                icon: 'Article',
                is_public: true,
                default_view_style: null,
            });
        }
        setOpenDialog(true);
    };

    const handleCloseDialog = () => {
        setOpenDialog(false);
        setEditingCategory(null);
    };

    const handleSubmit = async () => {
        try {
            const url = editingCategory
                ? `/api/ecosystems/${ecosystemId}/categories/${editingCategory.id}`
                : `/api/ecosystems/${ecosystemId}/categories`;

            const method = editingCategory ? 'PUT' : 'POST';

            const response = await fetch(url, {
                method,
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(formData),
                credentials: 'include',
            });

            if (!response.ok) {
                const errorData = await response.json();
                throw new Error(errorData.detail || 'Operation failed');
            }

            fetchCategories();
            handleCloseDialog();
        } catch (err) {
            setError(err instanceof Error ? err.message : 'An error occurred');
        }
    };

    const handleDelete = async (id: number) => {
        if (!confirm('Are you sure you want to delete this category?')) return;

        try {
            const response = await fetch(`/api/ecosystems/${ecosystemId}/categories/${id}`, {
                method: 'DELETE',
                credentials: 'include',
            });

            if (!response.ok) {
                const errorData = await response.json();
                throw new Error(errorData.detail || 'Delete failed');
            }

            fetchCategories();
        } catch (err) {
            setError(err instanceof Error ? err.message : 'An error occurred');
        }
    };

    const IconComponent = (iconName: string) => {
        const Icon = ICON_MAP[iconName] || ArticleIcon;
        return <Icon />;
    };

    if (loading) {
        return (
            <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '200px' }}>
                <Typography>Loading categories...</Typography>
            </Box>
        );
    }

    return (
        <Box>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
                <Typography variant="h6">Content Categories</Typography>
                <Button
                    variant="contained"
                    startIcon={<AddIcon />}
                    onClick={() => handleOpenDialog()}
                >
                    New Category
                </Button>
            </Box>

            {error && (
                <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
                    {error}
                </Alert>
            )}

            <Grid container spacing={3}>
                {categories.map((category) => (
                    <Grid item xs={12} sm={6} md={4} key={category.slug}>
                        <Card 
                            sx={{ 
                                height: '100%', 
                                display: 'flex', 
                                flexDirection: 'column',
                                '&:hover': {
                                    boxShadow: 4
                                }
                            }}
                        >
                            <CardContent sx={{ flexGrow: 1 }}>
                                {/* Icon and Title */}
                                <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 2, mb: 2 }}>
                                    <Box sx={{ color: 'primary.main', mt: 0.5 }}>
                                        {IconComponent(category.icon)}
                                    </Box>
                                    <Box sx={{ flexGrow: 1 }}>
                                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
                                            <Typography variant="h6" component="div">
                                                {category.name}
                                            </Typography>
                                            {category.is_public ? (
                                                <GameTooltip title="Public">
                                                    <PublicIcon fontSize="small" color="action" />
                                                </GameTooltip>
                                            ) : (
                                                <GameTooltip title="Private">
                                                    <LockIcon fontSize="small" color="action" />
                                                </GameTooltip>
                                            )}
                                        </Box>
                                        <Typography 
                                            variant="body2" 
                                            color="text.secondary"
                                            sx={{
                                                overflow: 'hidden',
                                                textOverflow: 'ellipsis',
                                                display: '-webkit-box',
                                                WebkitLineClamp: 2,
                                                WebkitBoxOrient: 'vertical',
                                                minHeight: '40px'
                                            }}
                                        >
                                            {category.description}
                                        </Typography>
                                    </Box>
                                </Box>

                                {/* Badges */}
                                <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mt: 2 }}>
                                    {category.is_system && (
                                        <GameChip
                                            label="Platform"
                                            size="small"
                                            color="primary"
                                            variant="outlined"
                                        />
                                    )}
                                    <GameChip 
                                        label={`${category.document_count || 0} documents`} 
                                        size="small" 
                                        variant="outlined"
                                    />
                                </Box>
                            </CardContent>
                            
                            <CardActions sx={{ justifyContent: 'flex-end', px: 2, pb: 2 }}>
                                <Button
                                    size="small"
                                    startIcon={<EditIcon />}
                                    onClick={() => handleOpenDialog(category)}
                                >
                                    Edit
                                </Button>
                                {!category.is_system && (
                                    <Button
                                        size="small"
                                        color="error"
                                        startIcon={<DeleteIcon />}
                                        onClick={() => handleDelete(category.id)}
                                    >
                                        Delete
                                    </Button>
                                )}
                            </CardActions>
                        </Card>
                    </Grid>
                ))}
            </Grid>

            <GameDialog compat open={openDialog} onClose={handleCloseDialog} maxWidth="sm" fullWidth>
                <DialogTitle>{editingCategory ? 'Edit Category' : 'New Category'}</DialogTitle>
                <DialogContent>
                    {editingCategory?.is_system && (
                        <Alert severity="info" sx={{ mb: 2 }}>
                            This is a system category inherited from the admin ecosystem. Changes will create a local override for this ecosystem only.
                        </Alert>
                    )}
                    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2, mt: 1 }}>
                        <TextField
                            label="Name"
                            value={formData.name}
                            onChange={(e) => {
                                const name = e.target.value;
                                setFormData(prev => ({
                                    ...prev,
                                    name,
                                    // Auto-generate slug from name if creating new
                                    slug: !editingCategory ? name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '') : prev.slug
                                }));
                            }}
                            fullWidth
                            required
                        />
                        <TextField
                            label="Slug"
                            value={formData.slug}
                            onChange={(e) => setFormData({ ...formData, slug: e.target.value })}
                            fullWidth
                            required
                            disabled={!!editingCategory} // Slug cannot be changed after creation
                            helperText="Unique identifier used in URLs (e.g., 'blog-posts')"
                        />
                        <TextField
                            label="Description"
                            value={formData.description}
                            onChange={(e) => setFormData({ ...formData, description: e.target.value })}
                            fullWidth
                            multiline
                            rows={2}
                        />

                        <FormControl fullWidth size="small">
                            <InputLabel>Default View Style</InputLabel>
                            <Select
                                label="Default View Style"
                                value={formData.default_view_style || ''}
                                onChange={(e) => {
                                    const v = (e.target.value || '') as any;
                                    setFormData({ ...formData, default_view_style: v ? v : null });
                                }}
                            >
                                <MenuItem value="">
                                    <em>Inherit</em>
                                </MenuItem>
                                <MenuItem value="file">File</MenuItem>
                                <MenuItem value="newsletter">Newsletter</MenuItem>
                                <MenuItem value="magazine">Magazine</MenuItem>
                            </Select>
                        </FormControl>

                        <Typography variant="subtitle2" sx={{ mt: 1 }}>Icon</Typography>
                        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
                            {Object.keys(ICON_MAP).map((iconName) => (
                                <GameChip
                                    key={iconName}
                                    icon={React.createElement(ICON_MAP[iconName])}
                                    label={iconName}
                                    onClick={() => setFormData({ ...formData, icon: iconName })}
                                    color={formData.icon === iconName ? 'primary' : 'default'}
                                    variant={formData.icon === iconName ? 'filled' : 'outlined'}
                                    clickable
                                />
                            ))}
                        </Box>

                        <FormControlLabel
                            control={
                                <Switch
                                    checked={formData.is_public}
                                    onChange={(e) => setFormData({ ...formData, is_public: e.target.checked })}
                                />
                            }
                            label="Publicly Visible"
                        />
                    </Box>
                </DialogContent>
                <DialogActions>
                    <Button onClick={handleCloseDialog}>Cancel</Button>
                    <Button onClick={handleSubmit} variant="contained">Save</Button>
                </DialogActions>
            </GameDialog>
        </Box>
    );
};

