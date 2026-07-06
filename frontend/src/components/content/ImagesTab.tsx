import React, { useEffect, useMemo, useState } from 'react'
import ImageIcon from '@mui/icons-material/Image'
import Refresh from '@mui/icons-material/Refresh'
import {
  Alert,
  Box,
  Button,
  Grid,
  Snackbar,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getAgents } from '../../api'
import { deleteGalleryImage, downloadGalleryImage, getGalleryImages } from '../../api/gallery'
import { AuthenticatedSectionCard } from '../authenticated'
import { DiscoveryPageHeader, ViewModeToggle } from '../common'
import { useEcosystem } from '../EcosystemProvider'
import { GameSearchFilterPanel } from '../game'
import ImageCard from '../ImageCard'
import ImageDetailsDialog from '../ImageDetailsDialog'
import ImageUploadZone from '../ImageUploadZone'
import LoadingSpinner from '../LoadingSpinner'
import type { GalleryImage, GalleryListParams } from '../../types/gallery'


export default function ImagesTab() {
  const qc = useQueryClient();
  const { id: ecosystemId } = useEcosystem();

  // Fetch agents for filtering
  const { data: agents = [] } = useQuery({
    queryKey: ['agents', ecosystemId],
    queryFn: () => getAgents().then((r) => r.data),
    enabled: !!ecosystemId,
  });

  // Fetch categories
  const [categories, setCategories] = useState<Array<{ id: number; name: string; slug: string }>>([]);
  useEffect(() => {
    if (ecosystemId) {
      fetch(`/api/ecosystems/${ecosystemId}/categories`)
        .then(res => res.json())
        .then(data => setCategories(data || []))
        .catch(err => {
          console.error('Failed to fetch categories:', err);
          setCategories([]);
        });
    }
  }, [ecosystemId]);

  // State
  const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid');
  const [searchQuery, setSearchQuery] = useState('');
  const [filterAgent, setFilterAgent] = useState<string>('all');
  const [filterKind, setFilterKind] = useState<string>('all');
  const [filterCategory, setFilterCategory] = useState<string>('all');
  const [selectedImage, setSelectedImage] = useState<GalleryImage | null>(null);
  const [showDetailsDialog, setShowDetailsDialog] = useState(false);
  const [notif, setNotif] = useState<{
    open: boolean;
    message: string;
    severity: 'success' | 'error' | 'warning' | 'info';
  }>({ open: false, message: '', severity: 'info' });

  // Fetch gallery images
  const { data: images = [], isLoading: loadingImages, refetch } = useQuery<GalleryImage[]>({
    queryKey: ['gallery', ecosystemId, filterAgent, filterKind, filterCategory, searchQuery],
    queryFn: () => {
      const params: GalleryListParams = {
        limit: 500,
        offset: 0
      };
      if (filterAgent !== 'all') {
        if (filterAgent === 'ecosystem') {
          params.agent_id = 0; // Ecosystem-level
        } else {
          params.agent_id = parseInt(filterAgent);
        }
      }
      if (filterKind !== 'all') {
        params.lf_kind = filterKind;
      }
      if (filterCategory !== 'all') {
        params.category = filterCategory;
      }
      if (searchQuery) {
        params.search = searchQuery;
      }
      return getGalleryImages(params);
    },
    enabled: !!ecosystemId,
  });

  // Filtered images
  const filteredImages = useMemo(() => {
    return images; // Backend already filters, but we can add client-side filtering here if needed
  }, [images]);

  // Get unique image kinds for filter
  const imageKinds = useMemo(() => {
    const kinds = new Set<string>();
    images.forEach(img => {
      if (img.lf_kind) {
        kinds.add(img.lf_kind);
      }
    });
    return Array.from(kinds).sort();
  }, [images]);

  // Get unique categories for filter
  const imageCategories = useMemo(() => {
    const cats = new Set<string>();
    images.forEach(img => {
      if (img.category) {
        cats.add(img.category);
      }
    });
    return Array.from(cats).sort();
  }, [images]);

  // Delete mutation
  const deleteMut = useMutation({
    mutationFn: (imageId: number) => deleteGalleryImage(imageId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['gallery', ecosystemId] });
      setNotif({
        open: true,
        message: 'Image deleted successfully',
        severity: 'success'
      });
    },
    onError: (error: any) => {
      setNotif({
        open: true,
        message: error.response?.data?.detail || error.message || 'Failed to delete image',
        severity: 'error'
      });
    }
  });

  // Handlers
  const handleViewImage = (image: GalleryImage) => {
    setSelectedImage(image);
    setShowDetailsDialog(true);
  };

  const handleEditImage = (image: GalleryImage) => {
    setSelectedImage(image);
    setShowDetailsDialog(true);
  };

  const handleDeleteImage = (image: GalleryImage) => {
    if (window.confirm(`Delete "${image.filename}"? This action cannot be undone.`)) {
      deleteMut.mutate(image.id);
    }
  };

  const handleDownloadImage = async (image: GalleryImage) => {
    try {
      const blob = await downloadGalleryImage(image.id);
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = image.filename;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      window.URL.revokeObjectURL(url);
    } catch (error: any) {
      setNotif({
        open: true,
        message: error.response?.data?.detail || error.message || 'Failed to download image',
        severity: 'error'
      });
    }
  };

  const handleUploadSuccess = (result: any) => {
    qc.invalidateQueries({ queryKey: ['gallery', ecosystemId] });
    setNotif({
      open: true,
      message: `Image "${result.filename}" uploaded successfully`,
      severity: 'success'
    });
  };

  const handleUploadError = (error: string) => {
    setNotif({
      open: true,
      message: error,
      severity: 'error'
    });
  };

  const handleUpdateImage = (updated: GalleryImage) => {
    qc.invalidateQueries({ queryKey: ['gallery', ecosystemId] });
    setSelectedImage(updated);
    setNotif({
      open: true,
      message: 'Image updated successfully',
      severity: 'success'
    });
  };

  if (!ecosystemId || loadingImages) {
    return (
      <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <LoadingSpinner message="Loading gallery..." size="large" />
      </Box>
    );
  }

  return (
    <Box sx={{ p: 3 }}>
      <DiscoveryPageHeader
        title="Image Gallery"
        description="View, upload, and manage images stored in your ecosystem."
        icon={<ImageIcon />}
        actions={
          <Button
            variant="outlined"
            startIcon={<Refresh />}
            onClick={() => refetch()}
            disabled={loadingImages}
            size="small"
          >
            Refresh
          </Button>
        }
      />

      {/* Upload Zone */}
      <AuthenticatedSectionCard
        title="Upload Images"
        description="Add new gallery images and assign them to categories."
        sx={{ mb: 3 }}
      >
        <ImageUploadZone
          onUploadSuccess={handleUploadSuccess}
          onUploadError={handleUploadError}
          categories={categories}
        />
      </AuthenticatedSectionCard>

      {/* Filters and View Controls */}
      <AuthenticatedSectionCard
        title="Filters"
        description="Search the gallery and narrow results by agent, type, and category."
        sx={{ mb: 3 }}
      >
        <GameSearchFilterPanel
          searchPlaceholder="Search images..."
          searchValue={searchQuery}
          onSearchChange={setSearchQuery}
          searchAriaLabel="Search gallery images"
          filters={[
            {
              key: 'agent',
              label: 'Agent',
              value: filterAgent,
              onChange: setFilterAgent,
              options: [
                { value: 'all', label: 'All Agents' },
                { value: 'ecosystem', label: 'Ecosystem-level' },
                ...agents.map((agent) => ({
                  value: agent.id.toString(),
                  label: agent.name,
                })),
              ],
              width: { xs: 12, sm: 6, md: 3 },
            },
            ...(imageKinds.length > 0
              ? [{
                  key: 'kind',
                  label: 'Type',
                  value: filterKind,
                  onChange: setFilterKind,
                  options: [
                    { value: 'all', label: 'All Types' },
                    ...imageKinds.map((kind) => ({ value: kind, label: kind })),
                  ],
                  width: { xs: 12, sm: 6, md: 3 },
                } as const]
              : []),
            ...(imageCategories.length > 0
              ? [{
                  key: 'category',
                  label: 'Category',
                  value: filterCategory,
                  onChange: setFilterCategory,
                  options: [
                    { value: 'all', label: 'All Categories' },
                    ...imageCategories.map((cat) => ({ value: cat, label: cat })),
                  ],
                  width: { xs: 12, sm: 6, md: 3 },
                } as const]
              : []),
          ]}
          sx={{ mb: 2 }}
        />
        <Box sx={{ display: 'flex', justifyContent: 'flex-end' }}>
          <ViewModeToggle
            value={viewMode}
            onChange={(mode) => setViewMode(mode === 'list' ? 'list' : 'grid')}
            modes={['grid', 'list']}
            showLabels
          />
        </Box>
      </AuthenticatedSectionCard>

      {/* Image Grid/List */}
      <AuthenticatedSectionCard
        title="Gallery"
        description="Browse stored ecosystem images in grid or list mode."
      >
        {filteredImages.length === 0 ? (
          <Box sx={{ p: 4, textAlign: 'center' }}>
            <ImageIcon sx={{ fontSize: 64, color: 'text.secondary', mb: 2 }} />
            <Typography variant="h6" color="text.secondary" gutterBottom>
              No images found
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {searchQuery || filterAgent !== 'all' || filterKind !== 'all' || filterCategory !== 'all'
                ? 'Try adjusting your filters'
                : 'Upload your first image to get started'}
            </Typography>
          </Box>
        ) : (
          <Grid container spacing={3}>
            {filteredImages.map((image) => (
              <Grid
                item
                xs={12}
                sm={6}
                md={viewMode === 'grid' ? 4 : 12}
                lg={viewMode === 'grid' ? 3 : 12}
                key={image.id}
              >
                <ImageCard
                  image={image}
                  onView={handleViewImage}
                  onEdit={handleEditImage}
                  onDownload={handleDownloadImage}
                  onDelete={handleDeleteImage}
                  showActions={true}
                />
              </Grid>
            ))}
          </Grid>
        )}
      </AuthenticatedSectionCard>

      {/* Image Details Dialog */}
      {selectedImage && (
        <ImageDetailsDialog
          open={showDetailsDialog}
          onClose={() => {
            setShowDetailsDialog(false);
            setSelectedImage(null);
          }}
          image={selectedImage}
          categories={categories}
          agents={agents}
          onUpdate={handleUpdateImage}
          onDelete={handleDeleteImage}
          onDownload={handleDownloadImage}
        />
      )}

      {/* Notification Snackbar */}
      <Snackbar
        open={notif.open}
        autoHideDuration={6000}
        onClose={() => setNotif({ ...notif, open: false })}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
      >
        <Alert
          onClose={() => setNotif({ ...notif, open: false })}
          severity={notif.severity}
          sx={{ width: '100%' }}
        >
          {notif.message}
        </Alert>
      </Snackbar>
    </Box>
  );
}





















