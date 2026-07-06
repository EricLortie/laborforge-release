import React, { useMemo } from 'react'
import { Container } from '@mui/material'
import { DISCOVER_PAGE_CONTAINER_SX } from '../../components/discover'
import { MediaDiscoveryIndex } from '../../components/media'
import { usePublicPageSeo } from '../../hooks/usePublicPageSeo'
import { generateDiscoverHubMeta } from '../../utils/seo'
import { useWebMCP } from '../../webmcp'
/**
 * DiscoverVideosPage
 *
 * Platform-level video discovery page with YouTube-style grid.
 */



export default function DiscoverVideosPage() {
  // WebMCP: Register discovery tools for AI agents
  useWebMCP('discover-media')

  const pageMeta = useMemo(() => generateDiscoverHubMeta({ path: '/discover/videos' }), [])
  usePublicPageSeo(pageMeta)

  return (
    <Container maxWidth="xl" sx={DISCOVER_PAGE_CONTAINER_SX}>
      <MediaDiscoveryIndex
        mediaType="videos"
        showHeader={true}
        gridColumns={{ xs: 12, sm: 6, md: 4, lg: 3, xl: 3 }}
        enablePerPageControl={true}
      />
    </Container>
  )
}
