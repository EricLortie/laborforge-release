import React, {
  ReactNode,
  createContext,
  useContext,
  useEffect,
  useRef,
  useState
} from 'react'
import axios from 'axios'
import { api } from '../api'
import { updateAuthCache } from '../webmcp/utils/auth'
import { useLoadingLifecycleStore } from '../stores/loadingLifecycleStore'


interface User {
  id: number;
  email: string;
  username: string;
  first_name?: string;
  last_name?: string;
  is_superuser: boolean;
  is_active: boolean;
  avatar_url?: string;
  bio?: string;
  timezone?: string;
  language_preference?: string;
  ui_theme?: string;
  notification_preferences?: Record<string, any>;
  privacy_settings?: Record<string, any>;
  api_key?: string;
  last_login_at?: string;
  login_count: number;
  created_at: string;
  updated_at: string;
}

interface LoginResult {
  success: boolean;
  mfaRequired?: boolean;
  mfaSessionToken?: string;
  error?: string;
}

interface SessionContextType {
  user: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  loginCookie: (email: string, password: string) => Promise<LoginResult>;
  loginCookieMfa: (mfaSessionToken: string, code: string) => Promise<LoginResult>;
  logout: () => void;
  refreshSession: () => Promise<void>;
  updateUserProfile: (profileData: Partial<User>) => void;
}

const SessionContext = createContext<SessionContextType | undefined>(undefined);

export function useSession(): SessionContextType {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error('useSession must be used within a SessionProvider');
  return ctx;
}

interface SessionProviderProps {
  children: ReactNode;
}

export const SessionProvider: React.FC<SessionProviderProps> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [isLoading, setIsLoading] = useState(true);

  // Keep a ref of auth state so the interceptor can avoid refresh loops on public/unauthenticated pages.
  const isAuthenticatedRef = useRef(false);
  useEffect(() => {
    isAuthenticatedRef.current = isAuthenticated;
    // SEC-008: Sync auth state to global cache for non-React code (WebMCP tools)
    updateAuthCache(isAuthenticated);
  }, [isAuthenticated]);

  // Single-flight refresh to avoid hammering /api/auth/refresh-cookie (which can be rate-limited)
  const refreshInFlight = useRef<Promise<void> | null>(null);

  useEffect(() => {
    // Ensure cookie-based sessions work consistently even for code paths that still use plain axios.
    axios.defaults.withCredentials = true;

    const responseInterceptor = api.interceptors.response.use(
      (response) => response,
      async (error) => {
        const originalRequest = error?.config;
        const status = error?.response?.status;

        if (!originalRequest || status !== 401 || originalRequest._retry) {
          return Promise.reject(error);
        }

        const url: string = String(originalRequest.url || '');
        const isAuthEndpoint =
          url.includes('/api/auth/') ||
          url.includes('/api/sso/');
        const isPublicEndpoint =
          url.includes('/api/public/') ||
          url.includes('/api/social/public/');

        // Never refresh on auth/public endpoints; a 401 there usually means "not signed in".
        if (isAuthEndpoint || isPublicEndpoint || url.includes('/api/auth/me')) {
          return Promise.reject(error);
        }

        // If we are not currently authenticated, don't try refresh-cookie (avoids login-page loops).
        if (!isAuthenticatedRef.current) {
          return Promise.reject(error);
        }

          originalRequest._retry = true;

          try {
          if (!refreshInFlight.current) {
            refreshInFlight.current = api
              .post('/api/auth/refresh-cookie')
              .then(() => {})
              .finally(() => {
                refreshInFlight.current = null;
              });
          }
          await refreshInFlight.current;
          // Drop any stale Authorization header (legacy)
          if (originalRequest?.headers?.Authorization) {
            delete originalRequest.headers.Authorization;
          }
          return api(originalRequest);
        } catch {
          // Refresh failed (401/429/etc). Treat as signed out but do NOT call server logout here (avoid loops).
          setUser(null);
          setIsAuthenticated(false);
        return Promise.reject(error);
        }
      }
    );

    return () => {
      api.interceptors.response.eject(responseInterceptor);
    };
  }, []);

  // Check authentication status on mount
  useEffect(() => {
    checkAuthStatus();
  }, []);

  useEffect(() => {
    if (isLoading) {
      useLoadingLifecycleStore.getState().setRowStatus('session', 'active', { activate: true })
      return
    }
    useLoadingLifecycleStore.getState().completePlatformStep('session')
  }, [isLoading])

  const refreshSession = async () => {
    setIsLoading(true);
    await checkAuthStatus();
  };

  const checkAuthStatus = async () => {
    try {
      // Cookie-session mode: try /api/auth/me (works for cookie auth + local dev bypass)
      const response = await api.get('/api/auth/me');
      setUser(response.data);
      setIsAuthenticated(true);
    } catch (error) {
      // 401 here is the *expected* signed-out state on every public page.
      // Logging it as an error fires twice per mount (React StrictMode) and
      // spams the console for anonymous visitors. Only surface non-401
      // failures — those indicate a real problem (network, server, CORS).
      // 5xx is usually transient; avoid alarming logs during API restarts.
      const status = (error as { response?: { status?: number } })?.response?.status
      if (status !== 401 && status !== 403) {
        if (status != null && status >= 500) {
          if (import.meta.env.DEV) {
            // eslint-disable-next-line no-console
            console.debug('[Session] Auth check server error (treat as signed out):', status)
          }
        } else {
          // eslint-disable-next-line no-console
          console.warn('[Session] Auth check failed:', error)
        }
      }
      // Clear any legacy tokens and treat as signed out
      localStorage.removeItem('access_token');
      localStorage.removeItem('refresh_token');
      setUser(null);
      setIsAuthenticated(false);
    } finally {
      setIsLoading(false);
    }
  };

  const loginCookie = async (email: string, password: string): Promise<LoginResult> => {
    try {
      // Ensure we are not mixing modes
      localStorage.removeItem('access_token');
      localStorage.removeItem('refresh_token');

      const response = await api.post('/api/auth/login-cookie', { email, password });

      // Check if MFA is required
      if (response.data?.mfa_required) {
        return {
          success: false,
          mfaRequired: true,
          mfaSessionToken: response.data.mfa_session_token,
        };
      }

      const userData = response.data?.user ?? null;
      if (!userData) return { success: false, error: 'No user data returned' };

      setUser(userData);
      setIsAuthenticated(true);
      return { success: true };
    } catch (error: any) {
      console.error('[Session] Cookie login failed:', error);
      const detail = error.response?.data?.detail;
      return {
        success: false,
        error: typeof detail === 'string' ? detail : 'Login failed'
      };
    }
  };

  const loginCookieMfa = async (mfaSessionToken: string, code: string): Promise<LoginResult> => {
    try {
      const response = await api.post('/api/auth/login-cookie/mfa', {
        mfa_session_token: mfaSessionToken,
        code,
      });

      const userData = response.data?.user ?? null;
      if (!userData) return { success: false, error: 'No user data returned' };

      setUser(userData);
      setIsAuthenticated(true);
      return { success: true };
    } catch (error: any) {
      console.error('[Session] MFA verification failed:', error);
      const detail = error.response?.data?.detail;
      return {
        success: false,
        error: typeof detail === 'string' ? detail : 'Invalid verification code'
      };
    }
  };

  const logout = () => {
    localStorage.removeItem('access_token');
    localStorage.removeItem('refresh_token');
    // Best-effort server-side revocation + cookie cleanup
    api.post('/api/auth/logout').catch(() => {});
    // Also clear dev-only local auth cookies if present (no-op in prod images)
    api.post('/api/auth/local/logout').catch(() => {});
    setUser(null);
    setIsAuthenticated(false);
  };

  const updateUserProfile = (profileData: Partial<User>) => {
    if (user) {
      setUser({ ...user, ...profileData });
    }
  };

  return (
    <SessionContext.Provider value={{
      user,
      isAuthenticated,
      isLoading,
      loginCookie,
      loginCookieMfa,
      logout,
      refreshSession,
      updateUserProfile
    }}>
      {children}
    </SessionContext.Provider>
  );
}; 