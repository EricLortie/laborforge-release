import React from 'react'
import DarkModeIcon from '@mui/icons-material/DarkModeOutlined'
import HubIcon from '@mui/icons-material/Hub'
import LightModeIcon from '@mui/icons-material/LightModeOutlined'
import LoginIcon from '@mui/icons-material/Login'
import LogoutIcon from '@mui/icons-material/Logout'
import MenuIcon from '@mui/icons-material/Menu'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import {
  AppBar,
  Box,
  Button,
  IconButton,
  Toolbar,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { useLocation, useNavigate } from 'react-router-dom'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { useSession } from '../SessionManager'
import { GameTooltip } from '../game'

export function PublicHeader(props: { onOpenMenu?: () => void; showMenuButton?: boolean; toggleTheme?: () => void }) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const navigate = useNavigate()
  const location = useLocation()
  const { isAuthenticated, logout } = useSession()

  const isOnDiscover = location.pathname.startsWith('/discover')
  const showMenuButton = props.showMenuButton ?? isMobile

  return (
    <AppBar position="sticky" color="default" elevation={0} sx={{ borderBottom: 1, borderColor: 'divider' }}>
      <Toolbar sx={{ gap: 1 }}>
        {showMenuButton && (
          <IconButton edge="start" onClick={props.onOpenMenu} aria-label="Open menu">
            <MenuIcon />
          </IconButton>
        )}

        <Button
          onClick={() => navigateWithIntent(navigate, '/discover')}
          variant="text"
          sx={{ textTransform: 'none', px: 1 }}
        >
          <Typography variant="h6" sx={{ fontWeight: 800, letterSpacing: -0.2 }}>
            LaborForge
          </Typography>
        </Button>

        <Box sx={{ flex: 1 }} />

        {!isMobile && (
          <>
            <Button
              variant="outlined"
              startIcon={<OpenInNewIcon />}
              onClick={() => navigateWithIntent(navigate, isOnDiscover ? '/discover' : '/discover')}
              sx={{ minWidth: 140 }}
            >
              Discover
            </Button>
            <Button
              variant={location.pathname.startsWith('/discover/mcp-servers') ? 'contained' : 'outlined'}
              startIcon={<HubIcon />}
              onClick={() => navigateWithIntent(navigate, '/discover/mcp-servers')}
              sx={{ minWidth: 150 }}
            >
              MCP Servers
            </Button>
          </>
        )}

        {/* Theme toggle hidden - game UI is dark-only. Will unify theming systems later. */}

        {/* Auth shortcut */}
        {isAuthenticated ? (
          isMobile ? (
            <GameTooltip title="Sign out">
              <IconButton aria-label="Sign out" onClick={() => logout()}>
                <LogoutIcon />
              </IconButton>
            </GameTooltip>
          ) : (
            <Button
              variant="outlined"
              startIcon={<LogoutIcon />}
              onClick={() => logout()}
              sx={{ minWidth: 120 }}
            >
              Sign out
            </Button>
          )
        ) : (
          isMobile ? (
            <GameTooltip title="Sign in">
              <IconButton
                aria-label="Sign in"
                onClick={() => navigateWithIntent(navigate, '/login', { state: { returnTo: location.pathname } })}
              >
                <LoginIcon />
              </IconButton>
            </GameTooltip>
          ) : (
            <Button
              variant="outlined"
              startIcon={<LoginIcon />}
              onClick={() => navigateWithIntent(navigate, '/login', { state: { returnTo: location.pathname } })}
              sx={{ minWidth: 120 }}
            >
              Sign in
            </Button>
          )
        )}
      </Toolbar>
    </AppBar>
  )
}

