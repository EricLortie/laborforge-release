import React, { useMemo } from 'react'
import { Container } from '@mui/material'
import { DISCOVER_PAGE_CONTAINER_SX } from '../../components/discover'
import { MediaDiscoveryIndex } from '../../components/media'
import { usePublicPageSeo } from '../../hooks/usePublicPageSeo'
import { generateDiscoverHubMeta } from '../../utils/seo'
import { useWebMCP } from '../../webmcp'
/**
 * DiscoverAudioPage
 *
 * Platform-level audio discovery page with SoundCloud-style list.
 */



export default function DiscoverAudioPage() {
  // WebMCP: Register discovery tools for AI agents
  useWebMCP('discover-media')

  const pageMeta = useMemo(() => generateDiscoverHubMeta({ path: '/discover/audio' }), [])
  usePublicPageSeo(pageMeta)

  return (
    <Container maxWidth="xl" sx={DISCOVER_PAGE_CONTAINER_SX}>
      <MediaDiscoveryIndex
        mediaType="audio"
        showHeader={true}
        gridColumns={{ xs: 12, sm: 12, md: 6, lg: 6, xl: 4 }}
        enablePerPageControl={true}
      />
    </Container>
  )
}
