import React, { useMemo } from 'react'
import { Container } from '@mui/material'
import { DISCOVER_PAGE_CONTAINER_SX } from '../../components/discover'
import { MediaDiscoveryIndex } from '../../components/media'
import { usePublicPageSeo } from '../../hooks/usePublicPageSeo'
import { generateDiscoverHubMeta } from '../../utils/seo'
import { useWebMCP } from '../../webmcp'
/**
 * DiscoverImagesPage
 *
 * Platform-level image discovery page with Pinterest-style grid.
 */



export default function DiscoverImagesPage() {
  // WebMCP: Register discovery tools for AI agents
  useWebMCP('discover-media')

  const pageMeta = useMemo(() => generateDiscoverHubMeta({ path: '/discover/images' }), [])
  usePublicPageSeo(pageMeta)

  return (
    <Container maxWidth="xl" sx={DISCOVER_PAGE_CONTAINER_SX}>
      <MediaDiscoveryIndex
        mediaType="images"
        showHeader={true}
        gridColumns={{ xs: 6, sm: 4, md: 3, lg: 2.4, xl: 2 }}
        enablePerPageControl={true}
        enableImageDisplayControls={true}
      />
    </Container>
  )
}
