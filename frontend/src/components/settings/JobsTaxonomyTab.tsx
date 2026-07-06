import React, { useMemo, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Divider,
  Paper,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { GameChip } from '../game'

type JobTaxonomyResponse = {
  categories: string[];
  suggested_categories: string[];
  is_override: boolean;
  inherited_from_ecosystem_id: number | null;
};

function normalizeList(values: string[]): string[] {
  return Array.from(
    new Set(values.map((v) => v.trim()).filter(Boolean))
  ).sort((a, b) => a.localeCompare(b));
}

export default function JobsTaxonomyTab() {
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ['jobs-taxonomy'],
    queryFn: async () => {
      const res = await api.get<JobTaxonomyResponse>('/api/jobs/taxonomy');
      return res.data;
    },
  });

  const [categoryInput, setCategoryInput] = useState('');

  const categories = data?.categories || [];
  const suggestedCategories = data?.suggested_categories || [];

  const updateMutation = useMutation({
    mutationFn: async (payload: { categories: string[] }) => {
      await api.put('/api/jobs/taxonomy', payload);
    },
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['jobs-taxonomy'] });
      await qc.invalidateQueries({ queryKey: ['jobs-catalog'] });
      setError(null);
    },
    onError: (e: any) => {
      setError(e?.response?.data?.detail || 'Failed to update Jobs taxonomy');
    },
  });

  const clearOverrideMutation = useMutation({
    mutationFn: async () => {
      await api.delete('/api/jobs/taxonomy');
    },
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['jobs-taxonomy'] });
      await qc.invalidateQueries({ queryKey: ['jobs-catalog'] });
      setError(null);
    },
    onError: (e: any) => {
      setError(e?.response?.data?.detail || 'Failed to clear Jobs taxonomy override');
    },
  });

  const statusLine = useMemo(() => {
    if (!data) return null;
    if (data.is_override) return 'Override enabled for this ecosystem.';
    if (data.inherited_from_ecosystem_id) return `Inherited from ecosystem ${data.inherited_from_ecosystem_id}.`;
    return 'No configured taxonomy found. Using derived suggestions.';
  }, [data]);

  const save = async (nextCategories: string[]) => {
    await updateMutation.mutateAsync({
      categories: normalizeList(nextCategories),
    });
  };

  const addCategory = async (value: string) => {
    const v = value.trim();
    if (!v) return;
    setCategoryInput('');
    await save([...categories, v]);
  };

  if (isLoading) {
    return (
      <Box sx={{ maxWidth: 1100 }}>
        <Typography variant="h5" fontWeight={800} sx={{ mb: 1 }}>
          Jobs Taxonomy
        </Typography>
        <Typography variant="body2" color="text.secondary">
          Loading…
        </Typography>
      </Box>
    );
  }

  return (
    <Box sx={{ maxWidth: 1100, display: 'grid', gap: 2 }}>
      <Box>
        <Typography variant="h5" fontWeight={800}>
          Jobs Taxonomy
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
          Controlled vocabulary for job categories.
        </Typography>
      </Box>

      {statusLine ? (
        <Alert severity="info">{statusLine}</Alert>
      ) : null}

      {error ? (
        <Alert severity="error">{error}</Alert>
      ) : null}

      <Paper sx={{ p: 2, borderRadius: 2 }}>
        <Typography variant="subtitle1" fontWeight={800} sx={{ mb: 1 }}>
          Categories
        </Typography>

        <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap', mb: 1 }}>
          <TextField
            label="Add category"
            size="small"
            value={categoryInput}
            onChange={(e) => setCategoryInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') addCategory(categoryInput);
            }}
          />
          <Button
            variant="contained"
            onClick={() => addCategory(categoryInput)}
            disabled={updateMutation.isPending}
          >
            Add
          </Button>
        </Box>

        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
          {categories.length === 0 ? (
            <Typography variant="body2" color="text.secondary">
              None configured.
            </Typography>
          ) : (
            categories.map((c) => (
              <GameChip
                key={c}
                label={c}
                onDelete={() => save(categories.filter((x) => x !== c))}
              />
            ))
          )}
        </Box>

        {suggestedCategories.length > 0 ? (
          <>
            <Divider sx={{ my: 2 }} />
            <Typography variant="subtitle2" fontWeight={700} sx={{ mb: 1 }}>
              Suggested from existing jobs
            </Typography>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
              {suggestedCategories.map((c) => (
                <GameChip
                  key={c}
                  label={c}
                  variant="outlined"
                  onClick={() => save([...categories, c])}
                />
              ))}
            </Box>
          </>
        ) : null}
      </Paper>

      <Paper sx={{ p: 2, borderRadius: 2, display: 'flex', justifyContent: 'space-between', gap: 2 }}>
        <Box>
          <Typography variant="subtitle2" fontWeight={800}>
            Override control
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Clear override to fall back to system defaults.
          </Typography>
        </Box>
        <Button
          variant="outlined"
          color="inherit"
          onClick={() => clearOverrideMutation.mutate()}
          disabled={clearOverrideMutation.isPending}
        >
          Clear override
        </Button>
      </Paper>
    </Box>
  );
}

