import React, {
  ReactNode,
  createContext,
  useContext,
  useEffect,
  useState,
  useMemo
} from 'react'
import { useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import { useNavigate, useParams } from 'react-router-dom'
import { EcosystemAccessError, type EcosystemAccessErrorType } from './common/EcosystemAccessError'
import { LoadingIndicator } from './loading'
import { useSession } from './SessionManager'
import { getEcosystemFromHost, type EcosystemFromHostResult } from '../utils/ecosystemFromHost'
import { logger } from '../utils/logger'


// Type for ecosystem context
export interface EcosystemContextType {
  slug: string;
  id: number;
  name: string;
  primary_agent_id?: number;
  description?: string;
  system_prompt?: string;
  ecosystem_prompt?: string;
  logo_url?: string;
  cover_photo_url?: string;
  website_url?: string;
  contact_email?: string;
  settings?: Record<string, any>;
  content_views?: Record<string, any> | null;
  content_views_source?: string | null;
  content_views_inherited?: boolean | null;
  brand_palette?: Record<string, any> | null;
  brand_palette_source?: string | null;
  brand_palette_inherited?: boolean | null;
  theming?: Record<string, any> | null;
  theming_source?: string | null;
  theming_inherited?: boolean | null;
  is_active?: boolean;
  default_embedding_model?: string;
  default_chunk_size?: number;
  default_chunk_overlap?: number;
  default_vector_collection?: string;
  ga_measurement_id?: string; // Google Analytics 4 Measurement ID
  loading: boolean;
  error: string | null;
  userRole?: string; // 'admin' | 'user' | undefined
  refreshEcosystem: () => Promise<void>; // Add refresh function
}

// Separate interface for ecosystem data without the refresh function
interface EcosystemData {
  slug: string;
  id: number;
  name: string;
  primary_agent_id?: number;
  description?: string;
  system_prompt?: string;
  ecosystem_prompt?: string;
  logo_url?: string;
  cover_photo_url?: string;
  website_url?: string;
  contact_email?: string;
  settings?: Record<string, any>;
  content_views?: Record<string, any> | null;
  content_views_source?: string | null;
  content_views_inherited?: boolean | null;
  brand_palette?: Record<string, any> | null;
  brand_palette_source?: string | null;
  brand_palette_inherited?: boolean | null;
  theming?: Record<string, any> | null;
  theming_source?: string | null;
  theming_inherited?: boolean | null;
  is_active?: boolean;
  default_embedding_model?: string;
  default_chunk_size?: number;
  default_chunk_overlap?: number;
  default_vector_collection?: string;
  ga_measurement_id?: string; // Google Analytics 4 Measurement ID
}

const EcosystemContext = createContext<EcosystemContextType | undefined>(undefined);

// Optional ecosystem hook for public routes (/discover) where no EcosystemProvider is mounted.
// IMPORTANT: This must NOT throw, so leaf components can degrade gracefully.
export function useOptionalEcosystem(): EcosystemContextType | undefined {
  return useContext(EcosystemContext);
}

export function useEcosystem(): EcosystemContextType {
  const ctx = useOptionalEcosystem();
  if (!ctx) throw new Error('useEcosystem must be used within an EcosystemProvider');
  return ctx;
}

interface EcosystemProviderProps {
  children: ReactNode;
}

export const EcosystemProvider: React.FC<EcosystemProviderProps> = ({ children }) => {
  // Get slug from URL params (path-based routing)
  const { slug: pathSlug } = useParams<{ slug: string }>();
  const { isAuthenticated, user } = useSession();
  const queryClient = useQueryClient();
  const [ecosystem, setEcosystem] = useState<EcosystemData | null>(null);
  const [userRole, setUserRole] = useState<string | undefined>(undefined);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [errorType, setErrorType] = useState<EcosystemAccessErrorType>('unknown');
  const [debugContext, setDebugContext] = useState<Record<string, unknown>>({});
  const navigate = useNavigate();

  // Resolve ecosystem slug from hostname (subdomain) or URL params (path)
  // Subdomain routing takes priority in production, path routing is used in development
  const hostInfo = useMemo(() => getEcosystemFromHost(), []);
  const slug = hostInfo.slug ?? pathSlug;

  // Store whether we're using subdomain or path routing for navigation helpers
  const isSubdomainRouting = !hostInfo.usePathRouting && hostInfo.slug !== null;

  useEffect(() => {
    if (!slug) {
      // Check if we're on apex domain (no ecosystem context needed there)
      if (hostInfo.isApex) {
        setError('This is the platform landing page - no ecosystem context');
        setErrorType('not_found');
        setLoading(false);
        return;
      }
      // Check if custom domain needs resolution
      if (hostInfo.customDomain) {
        // TODO: Resolve custom domain via API
        setError(`Custom domain ${hostInfo.customDomain} resolution not yet implemented`);
        setErrorType('not_found');
        setLoading(false);
        return;
      }
      setError('No ecosystem slug in URL or subdomain');
      setLoading(false);
      return;
    }

    // If not authenticated, just load basic ecosystem info for login/register pages
    if (!isAuthenticated) {
      setLoading(true);
      setError(null);

      const loadBasicEcosystem = async () => {
        try {
          // For unauthenticated pages, use public discovery first.
          // If access is restricted (e.g., private ecosystem), fall back to a minimal preview endpoint.
          let ecosystemResponse: any | null = null;
          try {
            ecosystemResponse = await axios.get(`/api/public/ecosystems/${slug}`);
          } catch (err: any) {
            if (err?.response?.status === 403 || err?.response?.status === 404) {
              ecosystemResponse = await axios.get(`/api/ecosystems/preview/${slug}`);
            } else {
              throw err;
            }
          }

          const data = ecosystemResponse.data;
          setEcosystem({
            slug: data.slug,
            id: data.id,
            name: data.name,
            primary_agent_id: data.primary_agent_id,
            description: data.description,
            system_prompt: data.system_prompt,
            ecosystem_prompt: data.ecosystem_prompt,
            logo_url: data.logo_url,
            cover_photo_url: data.cover_photo_url,
            website_url: data.website_url,
            contact_email: data.contact_email,
            // Do not assume settings exist in unauth flows; keep optional
            settings: data.settings,
            content_views: data.content_views ?? null,
            content_views_source: data.content_views_source ?? null,
            content_views_inherited: data.content_views_inherited ?? null,
            brand_palette: data.brand_palette ?? null,
            brand_palette_source: data.brand_palette_source ?? null,
            brand_palette_inherited: data.brand_palette_inherited ?? null,
            theming: data.theming ?? null,
            theming_source: data.theming_source ?? null,
            theming_inherited: data.theming_inherited ?? null,
            is_active: data.is_active,
            default_embedding_model: data.default_embedding_model || data.settings?.model_config?.embedding?.model || data.settings?.capability_models?.embedding,
            default_chunk_size: data.default_chunk_size,
            default_chunk_overlap: data.default_chunk_overlap,
            default_vector_collection: data.default_vector_collection,
          } as any);
          setLoading(false);
        } catch (err: any) {
          console.error('Error loading ecosystem:', err);
          const status = err.response?.status;

          // Check if platform needs setup (no ecosystems exist)
          try {
            const statusResp = await axios.get('/api/public/status');
            if (statusResp.data?.needs_setup) {
              navigate('/');
              return;
            }
          } catch {
            // Ignore status check errors
          }

          if (status === 404) {
            setError('Ecosystem not found');
            setErrorType('not_found');
          } else {
            setError('Failed to load ecosystem');
            setErrorType('loading_failed');
          }
          setLoading(false);
        }
      };

      loadBasicEcosystem();
      return;
    }

    // If authenticated, load full ecosystem data including user role
    setLoading(true);
    setError(null);

    const loadEcosystem = async () => {
      try {
        // Authenticated member-scoped ecosystem lookup by slug.
        const ecosystemResponse = await axios.get(`/api/ecosystems/${slug}`);
        const ecoData = ecosystemResponse.data;

        const ecosystemData = {
          slug: ecoData.slug,
          id: ecoData.id,
          name: ecoData.name,
          primary_agent_id: ecoData.primary_agent_id,
          description: ecoData.description,
          system_prompt: ecoData.system_prompt,
          ecosystem_prompt: ecoData.ecosystem_prompt,
          logo_url: ecoData.logo_url,
          cover_photo_url: ecoData.cover_photo_url,
          website_url: ecoData.website_url,
          contact_email: ecoData.contact_email,
          settings: ecoData.settings,
          content_views: ecoData.content_views ?? null,
          content_views_source: ecoData.content_views_source ?? null,
          content_views_inherited: ecoData.content_views_inherited ?? null,
          brand_palette: ecoData.brand_palette ?? null,
          brand_palette_source: ecoData.brand_palette_source ?? null,
          brand_palette_inherited: ecoData.brand_palette_inherited ?? null,
          theming: ecoData.theming ?? null,
          theming_source: ecoData.theming_source ?? null,
          theming_inherited: ecoData.theming_inherited ?? null,
          is_active: ecoData.is_active,
          default_embedding_model:
            ecoData.default_embedding_model ||
            (ecoData.settings?.model_config?.embedding?.provider && ecoData.settings?.model_config?.embedding?.model
              ? `${ecoData.settings.model_config.embedding.provider}:${ecoData.settings.model_config.embedding.model}`
              : undefined) ||
            ecoData.settings?.capability_models?.embedding,
          default_chunk_size: ecoData.default_chunk_size,
          default_chunk_overlap: ecoData.default_chunk_overlap,
          default_vector_collection: ecoData.default_vector_collection,
          ga_measurement_id: ecoData.ga_measurement_id,
        };
        setEcosystem(ecosystemData);
        setCurrentEcosystemId(ecoData.id);

        // Invalidate all ecosystem-specific queries to ensure clean data
        queryClient.invalidateQueries({ queryKey: ['agents', ecoData.id] });
        queryClient.invalidateQueries({ queryKey: ['settings', ecoData.id] });
        queryClient.invalidateQueries({ queryKey: ['conversations', ecoData.id] });
        queryClient.invalidateQueries({ queryKey: ['tasks', ecoData.id] });
        queryClient.invalidateQueries({ queryKey: ['logStats', ecoData.id] });
        queryClient.invalidateQueries({ queryKey: ['content', ecoData.id] });
        queryClient.invalidateQueries({ queryKey: ['primary-agent', ecoData.id] });

        // Then fetch user role in this ecosystem
        try {
          const roleResponse = await axios.get(`/api/ecosystems/${ecoData.id}/users/me`);
          setUserRole(roleResponse.data?.role || undefined);
        } catch (roleError: any) {
          // Handle role fetching errors
          const status = roleError.response?.status;
          const detail = roleError.response?.data?.detail || '';

          console.warn(
            `[EcosystemProvider] Role fetch failed: status=${status}, detail=${detail}, ` +
            `user.is_superuser=${user?.is_superuser}, ecosystem=${ecoData.slug}`
          );

          if (status === 403 || status === 404) {
            // Collect debug info for troubleshooting
            setDebugContext({
              endpoint: `/api/ecosystems/${ecoData.id}/users/me`,
              status,
              detail,
              userId: user?.id,
              userEmail: user?.email,
              userIsSuperuser: user?.is_superuser,
              ecosystemId: ecoData.id,
              ecosystemSlug: ecoData.slug,
            });

            // If user is superuser, this is unexpected - flag it
            if (user?.is_superuser) {
              setError('Access denied unexpectedly for superuser');
              setErrorType('not_member'); // Will show special superuser message
            } else {
              setError('You are not a member of this ecosystem');
              setErrorType('not_member');
            }
            setUserRole(undefined);
          } else {
            console.error('Error fetching user role:', roleError);
            setUserRole(undefined);
            // Don't set error - user can still view with limited access
          }
        }

        setLoading(false);
      } catch (err: any) {
        console.error('Error loading ecosystem:', err);
        const status = err.response?.status;
        const detail = err.response?.data?.detail || '';

        // Collect debug context
        setDebugContext({
          endpoint: `/api/ecosystems/${slug}`,
          status,
          detail,
          userId: user?.id,
          userEmail: user?.email,
          userIsSuperuser: user?.is_superuser,
          ecosystemSlug: slug,
        });

        if (status === 401) {
          // Authentication error - redirect to login
          const returnUrl = encodeURIComponent(window.location.pathname);
          // Use appropriate routing based on environment
          const loginPath = hostInfo.usePathRouting
            ? `/ecosystem/${slug}/login?returnUrl=${returnUrl}`
            : `/login?returnUrl=${returnUrl}`;
          navigate(loginPath, { replace: true });
          return;
        }

        if (status === 403) {
          // Forbidden - not a member or access denied
          if (user?.is_superuser) {
            setError('Access denied unexpectedly for superuser');
            setErrorType('not_member');
          } else {
            setError('You are not a member of this ecosystem');
            setErrorType('not_member');
          }
          setLoading(false);
          return;
        }

        if (status === 404) {
          setError('Ecosystem not found');
          setErrorType('not_found');
          setLoading(false);
          return;
        }

        // Check if platform needs setup (no ecosystems exist)
        try {
          const statusResp = await axios.get('/api/public/status');
          if (statusResp.data?.needs_setup) {
            navigate('/');
            return;
          }
        } catch {
          // Ignore status check errors
        }

        setError('Failed to load ecosystem');
        setErrorType('loading_failed');
        setLoading(false);
      }
    };

    loadEcosystem();
  }, [slug, navigate, isAuthenticated, hostInfo.isApex, hostInfo.customDomain, hostInfo.usePathRouting]);

  // Create refresh function
  const refreshEcosystem = async () => {
    if (!ecosystem?.id) return;

    try {
      setLoading(true);
      setError(null);

      console.log('Refreshing ecosystem data for ID:', ecosystem.id);
      const ecosystemResponse = await axios.get(`/api/ecosystems/${ecosystem.slug}`);
      console.log('Ecosystem response:', ecosystemResponse.data);

      const eco = ecosystemResponse.data;
      console.log('Found ecosystem:', eco);

      if (!eco) {
        setError('Ecosystem not found');
        setLoading(false);
        return;
      }

      const ecosystemData: EcosystemData = {
        slug: eco.slug,
        id: eco.id,
        name: eco.name,
        primary_agent_id: eco.primary_agent_id,
        description: eco.description,
        ecosystem_prompt: eco.ecosystem_prompt,
        logo_url: eco.logo_url,
        cover_photo_url: eco.cover_photo_url,
        website_url: eco.website_url,
        contact_email: eco.contact_email,
        settings: eco.settings,
        content_views: eco.content_views ?? null,
        content_views_source: eco.content_views_source ?? null,
        content_views_inherited: eco.content_views_inherited ?? null,
        brand_palette: eco.brand_palette ?? null,
        brand_palette_source: eco.brand_palette_source ?? null,
        brand_palette_inherited: eco.brand_palette_inherited ?? null,
        theming: eco.theming ?? null,
        theming_source: eco.theming_source ?? null,
        theming_inherited: eco.theming_inherited ?? null,
        is_active: eco.is_active,
        // Extract embedding model from settings if the column is empty
        default_embedding_model: eco.default_embedding_model ||
                                 eco.settings?.model_config?.embedding?.model ||
                                 eco.settings?.capability_models?.embedding,
        default_chunk_size: eco.default_chunk_size,
        default_chunk_overlap: eco.default_chunk_overlap,
        default_vector_collection: eco.default_vector_collection,
        ga_measurement_id: eco.ga_measurement_id,
      };

      console.log('Setting ecosystem data:', ecosystemData);
      setEcosystem(ecosystemData);
      setLoading(false);
      console.log('Ecosystem data set successfully');
    } catch (err: any) {
      console.error('Error refreshing ecosystem:', err);
      setError('Failed to refresh ecosystem');
      setLoading(false);
    }
  };

  if (loading) {
    return <LoadingIndicator variant="page" message="Loading ecosystem..." />;
  }

  if (error) {
    setCurrentEcosystemId(undefined);
    return (
      <EcosystemAccessError
        errorType={errorType}
        ecosystemSlug={slug}
        ecosystemName={ecosystem?.name}
        isSuperuser={user?.is_superuser ?? false}
        isAuthenticated={isAuthenticated}
        customMessage={error}
        showDebugInfo={user?.is_superuser ?? false}
        debugContext={debugContext}
      />
    );
  }

  if (!ecosystem) {
    setCurrentEcosystemId(undefined);
    return (
      <EcosystemAccessError
        errorType="not_found"
        ecosystemSlug={slug}
        isSuperuser={user?.is_superuser ?? false}
        isAuthenticated={isAuthenticated}
      />
    );
  }

  return (
    <EcosystemContext.Provider value={{ 
      ...ecosystem, 
      loading, 
      error, 
      userRole,
      refreshEcosystem 
    }}>
      {children}
    </EcosystemContext.Provider>
  );
};

// Global variable to store current ecosystem ID
let currentEcosystemId: number | undefined = undefined;

// Function to set the current ecosystem ID (called from within component)
export function setCurrentEcosystemId(id: number | undefined) {
  currentEcosystemId = id;
  if (id) {
    localStorage.setItem('ecosystemId', id.toString());
  } else {
    localStorage.removeItem('ecosystemId');
  }
  logger.debug('setCurrentEcosystemId called', { id });
}

// Utility for API header injection (can be called from anywhere)
export function getCurrentEcosystemId(): number | undefined {
  // Check global variable first, then localStorage as fallback
  const id = currentEcosystemId || (localStorage.getItem('ecosystemId') ? parseInt(localStorage.getItem('ecosystemId')!) : undefined);
  // Removed verbose console logging to reduce noise
  return id;
}

// Expose the function globally for API interceptor access
if (typeof window !== 'undefined') {
  (window as any).getCurrentEcosystemId = getCurrentEcosystemId;
} 