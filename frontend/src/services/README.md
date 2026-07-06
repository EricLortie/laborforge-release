# Analytics Service

This service provides reusable analytics data that can be used throughout the application for reporting, dashboards, and monitoring.

## Overview

The analytics service centralizes data fetching and calculation logic for:
- Vector database metrics
- Content processing statistics  
- System health and performance
- Dashboard summaries

## Usage

### 1. Direct Service Usage

```typescript
import AnalyticsService from '../services/analyticsService';

// Get vector DB analytics
const analytics = await AnalyticsService.getVectorDBAnalytics();
console.log(`Total documents: ${analytics.totalDocuments}`);

// Get system health
const system = await AnalyticsService.getSystemAnalytics();
console.log(`Vector DB health: ${system.vectorDBHealth}`);

// Get dashboard summary
const summary = await AnalyticsService.getDashboardSummary();
```

### 2. Using React Hooks

```typescript
import { useVectorAnalytics, useSystemAnalytics } from '../hooks/useVectorAnalytics';

function MyComponent() {
  const { totalDocuments, completedDocuments, isLoading } = useVectorAnalytics();
  const { vectorDBHealth, processingQueue } = useSystemAnalytics();

  if (isLoading) return <div>Loading...</div>;

  return (
    <div>
      <h3>Vector Database Status</h3>
      <p>Total Documents: {totalDocuments}</p>
      <p>Completed: {completedDocuments}</p>
      <p>Health: {vectorDBHealth}</p>
      <p>Processing: {processingQueue.processing}</p>
    </div>
  );
}
```

### 3. Using the Widget Component

```typescript
import VectorAnalyticsWidget from '../components/VectorAnalyticsWidget';

function DashboardPage() {
  return (
    <div>
      <h1>Dashboard</h1>
      
      {/* Full analytics widget */}
      <VectorAnalyticsWidget 
        title="Vector Database Overview"
        showRefreshButton={true}
      />
      
      {/* Compact widget for embedding */}
      <VectorAnalyticsWidget 
        title="Quick Stats"
        compact={true}
        showRefreshButton={false}
      />
    </div>
  );
}
```

## Available Analytics

### VectorDBAnalytics
- `totalDocuments`: Total number of documents
- `completedDocuments`: Successfully processed documents
- `processingDocuments`: Currently processing documents
- `failedDocuments`: Failed processing documents
- `totalCollections`: Number of vector collections
- `totalChunks`: Total number of chunks created
- `totalTokens`: Total tokens across all documents
- `processingStatus`: Detailed processing queue status
- `collectionStats`: Per-collection statistics
- `recentActivity`: Recent document activity

### SystemAnalytics
- `vectorDBHealth`: Overall system health status
- `providerHealth`: Individual provider statuses
- `processingQueue`: Current processing queue status
- `storageUsage`: Storage utilization metrics

### ContentAnalytics
- `totalContent`: Total content items
- `processedContent`: Successfully processed content
- `processingContent`: Currently processing content
- `failedContent`: Failed processing content
- `totalFileSize`: Total file size across all content
- `contentTypeBreakdown`: Breakdown by file type
- `uploadTrends`: Upload activity over time

## Integration Examples

### Dashboard Integration
```typescript
// In DashboardPage.tsx
const { summary, isLoading } = useDashboardSummary();

if (isLoading) return <LoadingSpinner />;

return (
  <Grid container spacing={3}>
    <Grid item xs={12} md={6}>
      <VectorAnalyticsWidget compact={true} />
    </Grid>
    <Grid item xs={12} md={6}>
      <SystemHealthCard health={summary.system.health} />
    </Grid>
  </Grid>
);
```

### Content Page Integration
```typescript
// In ContentPage.tsx
const { totalContent, processedContent } = useVectorAnalytics();

return (
  <Box>
    <Typography variant="h4">
      Content Management ({totalContent} total, {processedContent} processed)
    </Typography>
    {/* Rest of content management UI */}
  </Box>
);
```

### Agent Tools Integration
```typescript
// In agent tools
const analytics = await AnalyticsService.getVectorDBAnalytics();
return {
  success: true,
  data: {
    total_documents: analytics.totalDocuments,
    processing_status: analytics.processingStatus,
    collections: analytics.collectionStats
  }
};
```

## Performance Considerations

- Analytics data is cached for 5 minutes by default
- Use `refetch()` to manually refresh data when needed
- The service fetches data in parallel for optimal performance
- Consider using compact widgets for high-traffic areas

## Error Handling

The service includes comprehensive error handling:
- Failed API calls are logged and re-thrown
- Components should handle loading and error states
- Use try-catch blocks when calling service methods directly

## Future Enhancements

- Real-time updates via WebSocket
- Historical analytics and trends
- Custom date range filtering
- Export functionality for reports
- Integration with external monitoring tools 