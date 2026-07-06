import React from 'react'
import { Navigate, useLocation } from 'react-router-dom'
/**
 * LegacyEcosystemsRedirect
 *
 * Back-compat redirect:
 * Some users (and older links) may use `/ecosystems/...` (plural) instead of `/ecosystem/...`.
 * This redirects to the canonical ecosystem-scoped route while preserving query params.
 */



export default function LegacyEcosystemsRedirect() {
  const location = useLocation();
  const newPath = location.pathname.replace(/^\/ecosystems\//, '/ecosystem/');
  const to = `${newPath}${location.search || ''}${location.hash || ''}`;
  return <Navigate to={to} replace />;
}


