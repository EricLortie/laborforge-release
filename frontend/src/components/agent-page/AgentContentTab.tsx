import React, { useState } from 'react'
import {
  Box
} from '@mui/material'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { api } from '../../api'
import type { PaginatedResult } from '../../api/pagination'
import { PublicEmptyState } from '../common/PublicEmptyState'
import { SkeletonGrid } from '../common'
import { PublicContentCard, type PublicContentCardItem } from '../discovery/PublicContentCard'
import { GamePaginationControls, GameSearchFilterPanel } from '../game'
import { totalPagesOf } from '../discovery/shared/paginationCore'
import { useLocalPagination } from '../discovery/shared/usePagination'
/**
 * AgentContentTab
 *
 * Content tab for PublicAgentPage - displays agent's public content
 * with search and category filtering.
 */


interface AgentContentTabProps {
  agentSlug: string;
  ecosystemSlug: string;
}

type PublicCategoryInfo = {
  id: number;
  slug: string;
  name: string;
  description?: string;
  icon: string;
  content_count: number;
};

export function AgentContentTab({ agentSlug, ecosystemSlug }: AgentContentTabProps) {
  const [contentSearch, setContentSearch] = useState('');
  const [contentCategory, setContentCategory] = useState('');
  const AGENT_CONTENT_PAGE_SIZE = 30;
  const pg = useLocalPagination({ pageSize: AGENT_CONTENT_PAGE_SIZE });

  // Fetch categories
  const { data: categories = [] } = useQuery<PublicCategoryInfo[]>({
    queryKey: ['public-ecosystem-categories', ecosystemSlug],
    queryFn: async () => {
      const response = await api.get(`/api/public/ecosystems/${ecosystemSlug}/categories`);
      return response.data;
    },
    enabled: Boolean(ecosystemSlug),
    staleTime: 60_000,
  });

  // Fetch content
  const { data: contentResp, isLoading } = useQuery({
    queryKey: ['public-agent-content', agentSlug, contentCategory, contentSearch, pg.page],
    queryFn: async () => {
      const response = await api.get(`/api/public/agents/${agentSlug}/content`, {
        params: {
          category: contentCategory || undefined,
          search: contentSearch || undefined,
          limit: pg.limit,
          skip: pg.skip,
        },
      });
      return response.data as PaginatedResult<PublicContentCardItem>;
    },
    enabled: Boolean(agentSlug),
    staleTime: 15_000,
    placeholderData: keepPreviousData,
  });
  const totalPages = totalPagesOf(contentResp?.total ?? 0, AGENT_CONTENT_PAGE_SIZE);

  const handleClearFilters = () => {
    setContentSearch('');
    setContentCategory('');
    pg.reset();
  };

  return (
    <Box>
      {/* Search & Filter */}
      <Box sx={{ mb: 2 }}>
        <GameSearchFilterPanel
          searchValue={contentSearch}
          onSearchChange={(v) => { setContentSearch(v); pg.reset(); }}
          searchPlaceholder="Search content..."
          searchAriaLabel="Search agent content"
          wrapped
          cardSize="sm"
          filters={[
            {
              key: 'category',
              label: 'Category',
              value: contentCategory,
              options: [
                { value: '', label: 'All categories' },
                ...categories.map((category) => ({
                  value: category.slug,
                  label: category.name,
                })),
              ],
              onChange: (v) => { setContentCategory(v); pg.reset(); },
              width: { xs: 12, md: 4 },
            },
          ]}
        />
      </Box>

      {/* Loading */}
      {isLoading && (
        <SkeletonGrid count={6} variant="content" columns={{ xs: 12, md: 6 }} spacing={2} />
      )}

      {/* Empty State */}
      {!isLoading && (contentResp?.results || []).length === 0 && (
        <PublicEmptyState
          title="No public content"
          message="This agent hasn't shared any public content yet."
          actions={(contentSearch || contentCategory)
            ? [{ key: 'clear-filters', label: 'Clear filters', onClick: handleClearFilters, variant: 'outlined' }]
            : []}
        />
      )}

      {/* Content Grid */}
      {!isLoading && (contentResp?.results || []).length > 0 && (
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, gap: 2 }}>
          {(contentResp?.results || []).map((item) => (
            <PublicContentCard
              key={item.id}
              item={item}
              ecosystemSlug={ecosystemSlug}
              showEcosystem={false}
            />
          ))}
        </Box>
      )}

      {totalPages > 1 && (
        <GamePaginationControls
          page={pg.page}
          totalPages={totalPages}
          onPageChange={pg.onPageChange}
          size="sm"
          styledPageInfo
          agentId="agent-content-pagination"
          sx={{ mt: 3 }}
        />
      )}
    </Box>
  );
}

export default AgentContentTab;
