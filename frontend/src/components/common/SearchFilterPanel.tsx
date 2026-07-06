import React from 'react'
import SearchIcon from '@mui/icons-material/Search'
import {
  Box,
  FormControl,
  Grid,
  InputAdornment,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  SelectChangeEvent,
  SxProps,
  TextField,
  Theme
} from '@mui/material'


/**
 * Filter option for dropdown selects
 */
export interface FilterOption {
  value: string;
  label: string;
}

/**
 * Filter definition for the panel
 */
export interface FilterConfig {
  /** Unique key for the filter */
  key: string;
  /** Label shown in the dropdown */
  label: string;
  /** Current value */
  value: string;
  /** Available options */
  options: FilterOption[];
  /** Change handler */
  onChange: (value: string) => void;
  /** Grid column width (xs: 12, sm: 6, md: varies) */
  width?: { xs?: number; sm?: number; md?: number };
}

/**
 * SearchFilterPanel props
 */
export interface SearchFilterPanelProps {
  /** Search field placeholder */
  searchPlaceholder?: string;
  /** Current search value */
  searchValue?: string;
  /** Search change handler */
  onSearchChange?: (value: string) => void;
  /** Whether to show the search field */
  showSearch?: boolean;
  /** Filter configurations */
  filters?: FilterConfig[];
  /** Whether to wrap in Paper */
  wrapped?: boolean;
  /** Paper padding (default: 3) */
  padding?: number;
  /** Custom sx for the root Box */
  sx?: SxProps<Theme>;
  /** Aria label for the search field */
  searchAriaLabel?: string;
}

/**
 * Unified search and filter panel component
 *
 * Provides a consistent UI for search + filter dropdowns across pages.
 * Responsive by default with mobile-first grid layout.
 *
 * @example Basic usage with search and category filter
 * ```tsx
 * <SearchFilterPanel
 *   searchPlaceholder="Search ecosystems..."
 *   searchValue={searchQuery}
 *   onSearchChange={setSearchQuery}
 *   filters={[
 *     {
 *       key: 'category',
 *       label: 'Category',
 *       value: selectedCategory,
 *       options: [
 *         { value: '', label: 'All Categories' },
 *         { value: 'ai', label: 'AI' },
 *         { value: 'business', label: 'Business' },
 *       ],
 *       onChange: setSelectedCategory,
 *     },
 *     {
 *       key: 'sort',
 *       label: 'Sort By',
 *       value: sortBy,
 *       options: [
 *         { value: 'featured', label: 'Featured' },
 *         { value: 'recent', label: 'Recently Added' },
 *       ],
 *       onChange: setSortBy,
 *     },
 *   ]}
 * />
 * ```
 *
 * @example Search only (no filters)
 * ```tsx
 * <SearchFilterPanel
 *   searchPlaceholder="Search conversations..."
 *   searchValue={query}
 *   onSearchChange={setQuery}
 *   wrapped={false}
 * />
 * ```
 *
 * @example Filters only (no search)
 * ```tsx
 * <SearchFilterPanel
 *   showSearch={false}
 *   filters={[...]}
 * />
 * ```
 */
export function SearchFilterPanel({
  searchPlaceholder = 'Search...',
  searchValue = '',
  onSearchChange,
  showSearch = true,
  filters = [],
  wrapped = true,
  padding = 3,
  sx,
  searchAriaLabel,
}: SearchFilterPanelProps) {
  const handleSearchChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    onSearchChange?.(event.target.value);
  };

  const handleFilterChange = (filter: FilterConfig) => (event: SelectChangeEvent) => {
    filter.onChange(event.target.value);
  };

  // Calculate search field width based on number of filters
  const getSearchWidth = () => {
    if (filters.length === 0) return { xs: 12 };
    if (filters.length === 1) return { xs: 12, md: 6 };
    if (filters.length === 2) return { xs: 12, md: 5 };
    return { xs: 12, md: 4 };
  };

  // Calculate default filter width
  const getDefaultFilterWidth = () => {
    if (!showSearch && filters.length === 1) return { xs: 12 };
    if (!showSearch && filters.length === 2) return { xs: 12, sm: 6 };
    if (filters.length === 1) return { xs: 12, sm: 6, md: 6 };
    if (filters.length === 2) return { xs: 12, sm: 6, md: 3 };
    return { xs: 12, sm: 6, md: 3 };
  };

  const content = (
    <Grid container spacing={2} alignItems="center">
      {/* Search Field */}
      {showSearch && onSearchChange && (
        <Grid item {...getSearchWidth()}>
          <TextField
            fullWidth
            placeholder={searchPlaceholder}
            value={searchValue}
            onChange={handleSearchChange}
            size="small"
            InputProps={{
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon color="action" />
                </InputAdornment>
              ),
            }}
            inputProps={{
              'aria-label': searchAriaLabel || searchPlaceholder.replace('...', '')
            }}
          />
        </Grid>
      )}

      {/* Filter Dropdowns */}
      {filters.map((filter) => {
        const width = filter.width || getDefaultFilterWidth();
        return (
          <Grid item key={filter.key} {...width}>
            <FormControl fullWidth size="small">
              <InputLabel>{filter.label}</InputLabel>
              <Select
                value={filter.value}
                onChange={handleFilterChange(filter)}
                label={filter.label}
                inputProps={{ 'aria-label': `Filter by ${filter.label}` }}
              >
                {filter.options.map((option) => (
                  <MenuItem key={option.value} value={option.value}>
                    {option.label}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          </Grid>
        );
      })}
    </Grid>
  );

  if (wrapped) {
    return (
      <Paper sx={{ p: padding, ...sx }}>
        {content}
      </Paper>
    );
  }

  return (
    <Box sx={sx}>
      {content}
    </Box>
  );
}

export default SearchFilterPanel;
