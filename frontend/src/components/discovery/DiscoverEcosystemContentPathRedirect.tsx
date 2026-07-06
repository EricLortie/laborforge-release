import React, { useEffect } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

/**
 * React Router does not match `/discover/ecosystem/:slug/content/:cat/:id` when the
 * category segment is missing (`content//slug`), which leaves the nested outlet blank.
 * Normalize legacy/bad URLs to use the uncategorized segment (`_`).
 */
export function DiscoverEcosystemContentPathRedirect() {
  const location = useLocation()
  const navigate = useNavigate()

  useEffect(() => {
    const { pathname, search, hash } = location
    // `/discover/ecosystem/<slug>/content//...` or `content///...`
    const fixed = pathname.replace(
      /(\/discover\/ecosystem\/[^/]+\/content)\/{2,}(?=[^/])/,
      '$1/_/',
    )
    if (fixed !== pathname) {
      navigate({ pathname: fixed, search, hash }, { replace: true })
    }
  }, [location, navigate])

  return null
}
