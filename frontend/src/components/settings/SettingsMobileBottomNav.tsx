import React, { useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import {
  BottomNavigation,
  BottomNavigationAction,
  Box,
  Grid,
  IconButton,
  Paper,
  SwipeableDrawer,
  Typography,
  useTheme
} from '@mui/material'
import { useLocation, useNavigate } from 'react-router-dom'
import { useEcosystem } from '../EcosystemProvider'
import { BlockMenuItem } from '../layout/BlockMenu/BlockMenuItem'
import { useSession } from '../SessionManager'
import { getSettingsBlockMenuSections } from './SettingsSidebar'


interface SettingsMobileBottomNavProps {
  canAccessSystemSettings: boolean;
  canAccessEcosystemSettings: boolean;
}

/**
 * Mobile bottom navigation for settings page
 * Shows top-level groups, tapping opens drawer with subitems
 */
export default function SettingsMobileBottomNav({
  canAccessSystemSettings,
  canAccessEcosystemSettings
}: SettingsMobileBottomNavProps) {
  const theme = useTheme();
  const navigate = useNavigate();
  const location = useLocation();
  const { slug, userRole } = useEcosystem();
  const { user } = useSession();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [selectedGroup, setSelectedGroup] = useState<number | null>(null);
  const isSuperuser = user?.is_superuser ?? false;

  // Get menu sections (BlockMenu format)
  const menuSections = getSettingsBlockMenuSections(
    slug,
    canAccessSystemSettings,
    canAccessEcosystemSettings,
    userRole || 'member',
    isSuperuser
  );

  // Determine which section is currently active based on route
  const getActiveSection = (): number => {
    const path = location.pathname;
    for (let i = 0; i < menuSections.length; i++) {
      const section = menuSections[i];
      if (section.items.some(item => path === item.path)) {
        return i;
      }
    }
    return 0; // Default to first section
  };

  const activeSection = getActiveSection();

  /**
   * Handle section tab click
   * Opens drawer with section's items
   */
  const handleSectionClick = (index: number) => {
    setSelectedGroup(index);
    setDrawerOpen(true);
  };

  /**
   * Handle item click in drawer
   * Navigate to item and close drawer
   */
  const handleItemClick = (path: string) => {
    navigate(path);
    setDrawerOpen(false);
  };

  return (
    <>
      {/* Bottom Navigation Bar - positioned above main site nav with safe-area */}
      <Paper
        sx={{
          position: 'fixed',
          // Position above main site nav (which is 64px + safe-area tall)
          bottom: 'calc(64px + max(0px, var(--safe-area-inset-bottom)))',
          left: 0,
          right: 0,
          zIndex: theme.zIndex.appBar + 1, // Higher than main nav
          borderTop: 1,
          borderColor: 'divider',
        }}
        elevation={3}
      >
        <BottomNavigation
          value={activeSection}
          onChange={(event, newValue) => handleSectionClick(newValue)}
          showLabels
          sx={{
            height: 56, // Slightly shorter than main nav for visual hierarchy
            backdropFilter: 'saturate(180%) blur(12px)', // iOS-style translucency
            '& .MuiBottomNavigationAction-root': {
              minWidth: 'auto',
              padding: '4px 8px',
            },
            '& .MuiBottomNavigationAction-label': {
              fontSize: '0.65rem',
              marginTop: '2px',
            },
          }}
        >
          {menuSections.map((section, index) => (
            <BottomNavigationAction
              key={section.id}
              label={section.title}
              icon={section.icon}
              data-lf-dock={section.id} // Agent-friendly selector
              sx={{
                '& .MuiSvgIcon-root': {
                  fontSize: 20,
                },
              }}
            />
          ))}
        </BottomNavigation>
      </Paper>

      {/* Drawer for Section Items - Swipeable with safe-area */}
      <SwipeableDrawer
        anchor="bottom"
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        onOpen={() => {}} // Required for SwipeableDrawer
        disableSwipeToOpen // Only allow swipe to close
        sx={{
          '& .MuiDrawer-paper': {
            height: { xs: '100dvh', sm: '70vh' }, // Full height on phones, 70% on tablets
            maxHeight: '100dvh',
            borderTopLeftRadius: 16,
            borderTopRightRadius: 16,
            // Safe-area support
            pb: 'max(16px, var(--safe-area-inset-bottom))',
          },
        }}
      >
        {selectedGroup !== null && menuSections[selectedGroup] && (
          <Box>
            {/* Swipe indicator */}
            <Box
              sx={{
                position: 'absolute',
                top: 8,
                left: '50%',
                transform: 'translateX(-50%)',
                width: 40,
                height: 4,
                bgcolor: 'divider',
                borderRadius: 2,
                zIndex: 1,
              }}
            />

            {/* Drawer Header */}
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                p: 2,
                borderBottom: 1,
                borderColor: 'divider',
              }}
            >
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
                <Box sx={{ color: 'primary.main', display: 'flex', alignItems: 'center' }}>
                  {menuSections[selectedGroup].icon}
                </Box>
                <Typography component="h3" variant="h6" fontWeight={600}>
                  {menuSections[selectedGroup].title}
                </Typography>
              </Box>
              <IconButton
                onClick={() => setDrawerOpen(false)}
                size="small"
              >
                <CloseIcon />
              </IconButton>
            </Box>

            {/* Drawer Items - Grid of BlockMenuItem buttons */}
            <Box sx={{ p: 2, overflow: 'auto', flex: 1 }}>
              <Grid container spacing={2}>
                {menuSections[selectedGroup].items.map((item) => (
                  <Grid item xs={6} sm={4} key={item.itemKey}>
                    <BlockMenuItem
                      itemKey={item.itemKey}
                      label={item.label}
                      icon={item.icon}
                      path={item.path}
                      active={location.pathname === item.path}
                      onClick={() => item.path && handleItemClick(item.path)}
                      size="normal"
                    />
                  </Grid>
                ))}
              </Grid>
            </Box>
          </Box>
        )}
      </SwipeableDrawer>
    </>
  );
}

