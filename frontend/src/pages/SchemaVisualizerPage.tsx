import React, { useCallback, useEffect, useState } from 'react'
import RefreshIcon from '@mui/icons-material/Refresh'
import StorageIcon from '@mui/icons-material/Storage'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  Grid,
  Paper,
  Typography,
  alpha
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import SchemaControls from '../components/schema/SchemaControls'
import SchemaDetails from '../components/schema/SchemaDetails'
import SchemaViewer from '../components/schema/SchemaViewer'
import type { DriftResponse, SchemaFilterState, SchemaMetadataResponse, SchemaPublicResponse, SchemaViewMode, TableDetail, TableStatsResponse } from '../types/schema'
import { GameTooltip } from '../components/game'
/**
 * Schema Visualizer Page
 *
 * Main page component for the database schema visualizer.
 * Features:
 * - React Flow canvas with interactive table nodes
 * - Filter and search controls
 * - Table detail sidebar
 * - Row count statistics (admin mode only)
 * - Drift detection (admin mode only)
 */

interface SchemaVisualizerPageProps {
  mode?: SchemaViewMode;
}

export const SchemaVisualizerPage: React.FC<SchemaVisualizerPageProps> = ({
  mode = 'admin',
}) => {
  const isAdmin = mode === 'admin';

  // Filter state
  const [filterState, setFilterState] = useState<SchemaFilterState>({
    showSystemTables: true,
    showEcosystemTables: true,
    searchQuery: '',
    highlightedTable: null,
  });

  // Expanded tables state
  const [expandedTables, setExpandedTables] = useState<Set<string>>(new Set());

  // Selected table state
  const [selectedTable, setSelectedTable] = useState<string | null>(null);

  // Fetch schema metadata
  const {
    data: schema,
    isLoading: schemaLoading,
    error: schemaError,
    refetch: refetchSchema,
  } = useQuery<SchemaMetadataResponse | SchemaPublicResponse>({
    queryKey: ['schema', mode],
    queryFn: async () => {
      if (isAdmin) {
        const response = await api.get<SchemaMetadataResponse>('/api/schema/metadata', {
          params: { include_columns: true },
        });
        return response.data;
      } else {
        const response = await api.get<SchemaPublicResponse>('/api/public/schema');
        return response.data;
      }
    },
    staleTime: 5 * 60 * 1000, // 5 minutes
  });

  // Fetch table stats (admin only)
  const {
    data: stats,
    isLoading: statsLoading,
    refetch: refetchStats,
  } = useQuery<TableStatsResponse>({
    queryKey: ['schema-stats'],
    queryFn: async () => {
      const response = await api.get<TableStatsResponse>('/api/schema/stats');
      return response.data;
    },
    enabled: isAdmin,
    staleTime: 5 * 60 * 1000,
  });

  // Fetch drift detection (admin only)
  const {
    data: drift,
    isLoading: driftLoading,
    refetch: refetchDrift,
  } = useQuery<DriftResponse>({
    queryKey: ['schema-drift'],
    queryFn: async () => {
      const response = await api.get<DriftResponse>('/api/schema/drift');
      return response.data;
    },
    enabled: isAdmin,
    staleTime: 10 * 60 * 1000, // 10 minutes
  });

  // Fetch table details when selected
  const {
    data: tableDetail,
    isLoading: tableDetailLoading,
  } = useQuery<TableDetail>({
    queryKey: ['schema-table', selectedTable],
    queryFn: async () => {
      const response = await api.get<TableDetail>(`/api/schema/tables/${selectedTable}`);
      return response.data;
    },
    enabled: isAdmin && !!selectedTable,
    staleTime: 5 * 60 * 1000,
  });

  // Handlers
  const handleFilterChange = useCallback((updates: Partial<SchemaFilterState>) => {
    setFilterState((prev) => ({ ...prev, ...updates }));
  }, []);

  const handleTableSelect = useCallback((tableName: string) => {
    setSelectedTable(tableName);
    setFilterState((prev) => ({ ...prev, highlightedTable: tableName }));
  }, []);

  const handleTableExpand = useCallback((tableName: string) => {
    setExpandedTables((prev) => {
      const next = new Set(prev);
      if (next.has(tableName)) {
        next.delete(tableName);
      } else {
        next.add(tableName);
      }
      return next;
    });
  }, []);

  const handleCloseDetails = useCallback(() => {
    setSelectedTable(null);
    setFilterState((prev) => ({ ...prev, highlightedTable: null }));
  }, []);

  const handleRefresh = useCallback(() => {
    refetchSchema();
    if (isAdmin) {
      refetchStats();
      refetchDrift();
    }
  }, [refetchSchema, refetchStats, refetchDrift, isAdmin]);

  const errorMessage = schemaError
    ? schemaError instanceof Error
      ? schemaError.message
      : 'Failed to load schema'
    : null;

  return (
    <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      {/* Header */}
      <Box
        sx={{
          p: 2,
          borderBottom: 1,
          borderColor: 'divider',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexShrink: 0,
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <StorageIcon sx={{ color: 'primary.main' }} />
          <Typography variant="h6" sx={{ fontWeight: 600 }}>
            Schema Visualizer
          </Typography>
          {isAdmin && (
            <Typography
              variant="caption"
              sx={{
                px: 1,
                py: 0.25,
                borderRadius: 1,
                bgcolor: alpha('#2196f3', 0.1),
                color: '#2196f3',
                fontWeight: 600,
              }}
            >
              Admin View
            </Typography>
          )}
        </Box>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          {isAdmin && drift?.has_drift && (
            <GameTooltip title="Schema drift detected - models and database may be out of sync">
              <Alert
                severity="warning"
                icon={<WarningIcon sx={{ fontSize: '1rem' }} />}
                sx={{ py: 0, px: 1 }}
              >
                <Typography variant="caption">Drift Detected</Typography>
              </Alert>
            </GameTooltip>
          )}
          <Button
            size="small"
            startIcon={<RefreshIcon />}
            onClick={handleRefresh}
            disabled={schemaLoading}
          >
            Refresh
          </Button>
        </Box>
      </Box>

      {/* Main Content */}
      <Box sx={{ flex: 1, display: 'flex', overflow: 'hidden' }}>
        <Grid container sx={{ height: '100%' }}>
          {/* Left Sidebar - Controls */}
          <Grid
            item
            xs={12}
            md={2.5}
            sx={{
              borderRight: 1,
              borderColor: 'divider',
              p: 2,
              overflow: 'auto',
            }}
          >
            <SchemaControls
              filterState={filterState}
              onFilterChange={handleFilterChange}
              summary={schema?.summary}
              drift={isAdmin ? drift : null}
              showDrift={isAdmin}
            />
          </Grid>

          {/* Center - Schema Viewer */}
          <Grid
            item
            xs={12}
            md={selectedTable && isAdmin ? 6.5 : 9.5}
            sx={{ height: '100%' }}
          >
            <SchemaViewer
              schema={schema || null}
              stats={isAdmin ? stats : null}
              isLoading={schemaLoading}
              error={errorMessage}
              filterState={filterState}
              onTableSelect={handleTableSelect}
              onTableExpand={handleTableExpand}
              expandedTables={expandedTables}
            />
          </Grid>

          {/* Right Sidebar - Table Details (Admin Only) */}
          {isAdmin && selectedTable && (
            <Grid
              item
              xs={12}
              md={3}
              sx={{
                borderLeft: 1,
                borderColor: 'divider',
                p: 2,
                overflow: 'auto',
              }}
            >
              <SchemaDetails
                table={tableDetail || null}
                stats={stats?.tables[selectedTable]}
                isLoading={tableDetailLoading}
                onClose={handleCloseDetails}
                onTableClick={handleTableSelect}
              />
            </Grid>
          )}
        </Grid>
      </Box>
    </Box>
  );
};

export default SchemaVisualizerPage;
