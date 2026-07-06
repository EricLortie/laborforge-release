# Test Data for LaborForge Analytics

This directory contains CSV files with test data for dashboard calculations and analytics.

## Purpose

These files provide realistic test data to populate dashboards and analytics calculations
without requiring real user interactions. All data is clearly labeled as test data.

## Files

### conversations.csv
- Test conversations across all ecosystems
- Includes titles, status, message counts, token counts
- Used for conversation analytics and dashboard metrics

### messages.csv  
- Test messages for all conversations
- Includes sender, content, tokens, response times, models used
- Used for message analytics and cost calculations

### tasks.csv
- Test tasks across ecosystems
- Includes status, completion rates, efficiency metrics
- Used for task dashboard metrics

### conversation_analytics.csv
- Pre-calculated analytics for conversations
- Includes sentiment, complexity, engagement metrics
- Used for conversation insights and dashboard data

### platform_analytics.csv
- Platform-wide analytics data
- Includes daily metrics, growth trends, cost data
- Used for admin dashboard and analytics pages

### ecosystem_analytics.csv
- Ecosystem-specific analytics data
- Includes per-ecosystem metrics and trends
- Used for ecosystem dashboard calculations

## Usage

Test data is only loaded when the `--test-data` flag is used with the reset script:

```bash
python scripts/complete_reset.py --test-data
```

Without the flag, the database will be seeded with only the basic ecosystem structure,
requiring real user interactions to populate analytics.

## Data Characteristics

- **Realistic but clearly test data** - All content marked as test
- **Varied scenarios** - Different conversation types, costs, performance levels
- **Time-series data** - Spread across multiple days for trend analysis
- **Cross-ecosystem** - Data from all ecosystems for comparison
- **Performance metrics** - Response times, error rates, success rates
- **Cost data** - Realistic token counts and cost calculations 