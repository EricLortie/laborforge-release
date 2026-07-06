import React from 'react'
import {
  Box,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { Navigate, Route, Routes } from 'react-router-dom'
import { DiscoveryPageHeader } from '../components/common'
import { ContentMobileBottomNav, ContentSidebar } from '../components/content'
import DocumentsTab from '../components/content/DocumentsTab'
import { useEcosystem } from '../components/EcosystemProvider'
import { CategoryManagement } from '../components/file-processing/CategoryManagement'


// Lazy load media tabs to reduce initial bundle
const ImagesTab = React.lazy(() => import('../components/content/ImagesTab'))
const VideosTab = React.lazy(() => import('../components/content/VideosTab'))
const AudioTab = React.lazy(() => import('../components/content/AudioTab'))
const SummariesTab = React.lazy(() => import('../components/content/SummariesTab'))

/**
 * Content management page with sidebar navigation
 *
 * Structure mirrors SettingsPage:
 * - ContentSidebar for desktop navigation
 * - ContentMobileBottomNav for mobile
 * - Nested routes for each content type
 */
export default function ContentPage() {
  const theme = useTheme();
  const { slug: ecosystemSlug } = useEcosystem();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));

  return (
    <Box sx={{ display: 'flex', height: '100vh', overflow: 'hidden' }}>
      {/* Left Sidebar Navigation (Desktop) */}
      <ContentSidebar />

      {/* Main Content Area */}
      <Box
        sx={{
          flex: 1,
          display: 'flex',
          flexDirection: 'column',
          overflow: 'auto',
          bgcolor: 'background.default',
          pb: isMobile ? 17 : 0, // Extra padding on mobile for both navs
        }}
      >
        <React.Suspense fallback={
          <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: 200 }}>
            Loading...
          </Box>
        }>
          <Routes>
            {/* Documents */}
            <Route path="documents" element={<DocumentsTab />} />

            {/* Categories Management */}
            <Route path="categories" element={
              <Box sx={{ p: 3 }}>
                <DiscoveryPageHeader
                  title="Content Categories"
                  description="Organize your content with custom categories and taxonomy."
                  size="sm"
                  marginBottom={2}
                />
                <CategoryManagement />
              </Box>
            } />

            {/* Media */}
            <Route path="images" element={<ImagesTab />} />
            <Route path="videos" element={<VideosTab />} />
            <Route path="audio" element={<AudioTab />} />

            {/* Generated */}
            <Route path="summaries" element={<SummariesTab />} />

            {/* Default redirect to documents */}
            <Route
              path="*"
              element={<Navigate to={`/ecosystem/${ecosystemSlug}/content/documents`} replace />}
            />
          </Routes>
        </React.Suspense>
      </Box>

      {/* Mobile Bottom Navigation */}
      {isMobile && <ContentMobileBottomNav />}
    </Box>
  );
}
