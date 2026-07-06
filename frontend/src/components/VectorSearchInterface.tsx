import React, { useState } from 'react'
import FilterList from '@mui/icons-material/FilterList'
import Search from '@mui/icons-material/Search'
import Tune from '@mui/icons-material/Tune'
import {
  AccordionDetails,
  AccordionSummary,
  Box,
  Button,
  Card,
  CardContent,
  Divider,
  FormControl,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Slider,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery } from '@tanstack/react-query'
import { SearchResult, vectorDbApi } from '../api/vectorDb'
import { formatDate } from '../utils/dateUtils'
import { truncateText } from '../utils/textUtils'
import { SimilarityChip } from './common/MetadataChips'
import { SearchResultCard } from './search/SearchResultCard'
import { GameAccordion, GameChip, GameTooltip } from './game'

interface VectorSearchInterfaceProps {
  collections?: Array<{ name: string; description?: string }>;
  onResultSelect?: (result: SearchResult) => void;
}

interface SearchFilters {
  collection_name?: string;
  top_k: number;
  similarity_threshold: number;
  filters?: Record<string, any>;
}

export default function VectorSearchInterface({ 
  collections = [], 
  onResultSelect 
}: VectorSearchInterfaceProps) {
  const [query, setQuery] = useState('');
  const [filters, setFilters] = useState<SearchFilters>({
    top_k: 5,
    similarity_threshold: 0.3  // Lower default threshold
  });
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [searchGuidance, setSearchGuidance] = useState<any>(null);

  // Get search guidance on component mount
  const { data: guidanceData } = useQuery({
    queryKey: ['search-guidance'],
    queryFn: vectorDbApi.getSearchGuidance,
    onSuccess: (data) => {
      setSearchGuidance(data);
      // Update default threshold based on guidance
      if (data.fair) {
        setFilters(prev => ({ ...prev, similarity_threshold: data.fair }));
      }
    }
  });

  const searchMutation = useMutation({
    mutationFn: vectorDbApi.searchDocuments,
    onError: (error) => {
      console.error('Search failed:', error);
    }
  });

  const handleSearch = () => {
    if (!query.trim()) return;
    
    searchMutation.mutate({
      query: query.trim(),
      collection_name: filters.collection_name,
      top_k: filters.top_k,
      similarity_threshold: filters.similarity_threshold,
      filters: filters.filters
    });
  };

  const handleKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') {
      handleSearch();
    }
  };

  // Using imported utilities instead of local functions

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
  };

  // Using imported utilities instead of local functions

  return (
    <Box>
      {/* Search Input */}
      <Card sx={{ mb: 3 }}>
        <CardContent>
          <Grid container spacing={2} alignItems="center">
            <Grid item xs={12} md={8}>
              <TextField
                fullWidth
                label="Search documents..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyPress={handleKeyPress}
                placeholder="Enter your search query..."
                InputProps={{
                  endAdornment: (
                    <IconButton onClick={handleSearch} disabled={!query.trim()}>
                      <Search />
                    </IconButton>
                  )
                }}
              />
            </Grid>
            <Grid item xs={12} md={4}>
              <Button
                fullWidth
                variant="outlined"
                onClick={() => setShowAdvanced(!showAdvanced)}
                startIcon={<Tune />}
              >
                Advanced Filters
              </Button>
            </Grid>
          </Grid>

          {/* Advanced Filters */}
          {showAdvanced && (
            <Box sx={{ mt: 2 }}>
              {/* Search Guidance */}
              {searchGuidance && (
                <Box sx={{ mb: 2, p: 2, bgcolor: 'background.paper', borderRadius: 1, border: '1px solid', borderColor: 'divider' }}>
                  <Typography variant="subtitle2" color="primary" gutterBottom>
                    Search Guidance
                  </Typography>
                  <Typography variant="body2" color="textSecondary" gutterBottom>
                    {searchGuidance.description}
                  </Typography>
                  <Box display="flex" gap={2} flexWrap="wrap" mt={1}>
                    <GameChip 
                      label={`Excellent: ${(searchGuidance.excellent * 100).toFixed(0)}%`} 
                      color="success" 
                      size="small" 
                      variant="outlined"
                    />
                    <GameChip 
                      label={`Good: ${(searchGuidance.good * 100).toFixed(0)}%`} 
                      color="primary" 
                      size="small" 
                      variant="outlined"
                    />
                    <GameChip 
                      label={`Fair: ${(searchGuidance.fair * 100).toFixed(0)}%`} 
                      color="warning" 
                      size="small" 
                      variant="outlined"
                    />
                    <GameChip 
                      label={`Poor: ${(searchGuidance.poor * 100).toFixed(0)}%`} 
                      color="error" 
                      size="small" 
                      variant="outlined"
                    />
                  </Box>
                  <Typography variant="caption" color="textSecondary" sx={{ mt: 1, display: 'block' }}>
                    Using {searchGuidance.distance_metric} distance metric from {searchGuidance.provider} provider
                  </Typography>
                </Box>
              )}
              
              <Grid container spacing={2}>
                <Grid item xs={12} md={4}>
                  <FormControl fullWidth>
                    <InputLabel>Collection</InputLabel>
                    <Select
                      value={filters.collection_name || ''}
                      onChange={(e) => setFilters(prev => ({ 
                        ...prev, 
                        collection_name: e.target.value || undefined 
                      }))}
                      label="Collection"
                    >
                      <MenuItem value="">All Collections</MenuItem>
                      {collections.map((collection) => (
                        <MenuItem key={collection.name} value={collection.name}>
                          {collection.name}
                        </MenuItem>
                      ))}
                    </Select>
                  </FormControl>
                </Grid>
                <Grid item xs={12} md={4}>
                  <Typography gutterBottom>Results (Top K)</Typography>
                  <Slider
                    value={filters.top_k}
                    onChange={(_, value) => setFilters(prev => ({ 
                      ...prev, 
                      top_k: value as number 
                    }))}
                    min={1}
                    max={20}
                    marks
                    valueLabelDisplay="auto"
                  />
                </Grid>
                <Grid item xs={12} md={4}>
                  <Typography gutterBottom>Similarity Threshold</Typography>
                  <Slider
                    value={filters.similarity_threshold}
                    onChange={(_, value) => setFilters(prev => ({ 
                      ...prev, 
                      similarity_threshold: value as number 
                    }))}
                    min={0}
                    max={1}
                    step={0.1}
                    marks
                    valueLabelDisplay="auto"
                  />
                </Grid>
              </Grid>
            </Box>
          )}
        </CardContent>
      </Card>

      {/* Search Results */}
      {searchMutation.data && (
        <Card>
          <CardContent>
            <Box display="flex" alignItems="center" justifyContent="space-between" mb={2}>
              <Typography variant="h6">
                Search Results ({searchMutation.data.total_results})
              </Typography>
              <GameChip 
                label={`${searchMutation.data.search_time_ms.toFixed(0)}ms`}
                color="info"
                size="small"
              />
            </Box>

            {searchMutation.data.results.length === 0 ? (
              <Box textAlign="center" py={4}>
                <Typography color="textSecondary">
                  No results found for "{searchMutation.data.query}"
                </Typography>
              </Box>
            ) : (
              <Grid container spacing={3}>
                {searchMutation.data.results.map((result, index) => (
                  <SearchResultCard
                    key={`${result.document_id}-${result.chunk_id}`}
                    result={result}
                    index={index}
                    onViewDocument={onResultSelect ? () => onResultSelect(result) : undefined}
                    onViewChunks={onResultSelect ? () => onResultSelect(result) : undefined}
                    onViewChunk={onResultSelect ? () => onResultSelect(result) : undefined}
                    onCopyContent={copyToClipboard}
                    onSelectResult={onResultSelect}
                  />
                ))}
              </Grid>
            )}
          </CardContent>
        </Card>
      )}

      {/* Loading State */}
      {searchMutation.isPending && (
        <Card>
          <CardContent>
            <Box display="flex" alignItems="center" gap={2}>
              <Typography>Searching...</Typography>
            </Box>
          </CardContent>
        </Card>
      )}

      {/* Error State */}
      {searchMutation.isError && (
        <Card>
          <CardContent>
            <Typography color="error">
              Search failed. Please try again.
            </Typography>
          </CardContent>
        </Card>
      )}
    </Box>
  );
} 