# RLHF Signals API

## Overview

The RLHF (Reinforcement Learning from Human Feedback) Signals API provides functionality for collecting, managing, and analyzing human feedback signals for agent training and improvement. This module enables the collection of approval/disapproval signals for agent responses, supporting the continuous improvement of AI agent performance.

## Key Features

- **Signal Collection**: Collect approval/disapproval signals for agent responses
- **Multi-Tenant Support**: Ecosystem-isolated signal collection
- **Signal Analysis**: Analyze feedback patterns and trends
- **Agent Performance Tracking**: Track agent performance based on feedback
- **Data Export**: Export signals for analysis and training
- **File-Based Storage**: Persistent storage of signals in JSON format

## API Endpoints

### Signal Management

#### `POST /signals`
Submit a new RLHF signal.

**Request Body:**
```json
{
  "agent_id": "agent_123",
  "task_type": "customer_support",
  "approved": true,
  "ecosystem_id": 1
}
```

**Response:**
```json
{
  "id": 1,
  "agent_id": "agent_123",
  "task_type": "customer_support",
  "approved": true,
  "ecosystem_id": 1,
  "timestamp": "2024-01-01T10:00:00Z"
}
```

#### `GET /signals`
Retrieve RLHF signals with filtering and pagination.

**Query Parameters:**
- `agent_id` (str, optional): Filter by agent ID
- `task_type` (str, optional): Filter by task type
- `approved` (bool, optional): Filter by approval status
- `ecosystem_id` (int, optional): Filter by ecosystem
- `start_date` (datetime, optional): Start date filter
- `end_date` (datetime, optional): End date filter
- `limit` (int, default=100): Number of signals to return
- `offset` (int, default=0): Pagination offset

**Response:**
```json
{
  "signals": [
    {
      "id": 1,
      "agent_id": "agent_123",
      "task_type": "customer_support",
      "approved": true,
      "ecosystem_id": 1,
      "timestamp": "2024-01-01T10:00:00Z"
    },
    {
      "id": 2,
      "agent_id": "agent_123",
      "task_type": "customer_support",
      "approved": false,
      "ecosystem_id": 1,
      "timestamp": "2024-01-01T10:05:00Z"
    }
  ],
  "total": 2,
  "limit": 100,
  "offset": 0
}
```

#### `GET /signals/{signal_id}`
Get detailed information about a specific signal.

**Parameters:**
- `signal_id` (path): Unique identifier for the signal

**Response:**
```json
{
  "id": 1,
  "agent_id": "agent_123",
  "task_type": "customer_support",
  "approved": true,
  "ecosystem_id": 1,
  "timestamp": "2024-01-01T10:00:00Z",
  "metadata": {
    "user_id": "user_456",
    "conversation_id": "conv_789",
    "response_id": "resp_101"
  }
}
```

### Signal Analysis

#### `GET /signals/analytics/summary`
Get summary analytics for RLHF signals.

**Query Parameters:**
- `ecosystem_id` (int, optional): Filter by ecosystem
- `agent_id` (str, optional): Filter by agent
- `task_type` (str, optional): Filter by task type
- `start_date` (datetime, optional): Start date filter
- `end_date` (datetime, optional): End date filter

**Response:**
```json
{
  "total_signals": 150,
  "approval_rate": 0.85,
  "signals_by_agent": {
    "agent_123": {
      "total": 50,
      "approved": 45,
      "disapproved": 5,
      "approval_rate": 0.90
    },
    "agent_456": {
      "total": 100,
      "approved": 80,
      "disapproved": 20,
      "approval_rate": 0.80
    }
  },
  "signals_by_task_type": {
    "customer_support": {
      "total": 100,
      "approved": 85,
      "disapproved": 15,
      "approval_rate": 0.85
    },
    "content_generation": {
      "total": 50,
      "approved": 40,
      "disapproved": 10,
      "approval_rate": 0.80
    }
  },
  "trends": {
    "daily_approval_rate": [
      {"date": "2024-01-01", "rate": 0.85},
      {"date": "2024-01-02", "rate": 0.87}
    ]
  }
}
```

#### `GET /signals/analytics/trends`
Get trend analysis for RLHF signals over time.

**Query Parameters:**
- `ecosystem_id` (int, optional): Filter by ecosystem
- `agent_id` (str, optional): Filter by agent
- `task_type` (str, optional): Filter by task type
- `period` (str): Time period (hour, day, week, month)
- `start_date` (datetime, optional): Start date filter
- `end_date` (datetime, optional): End date filter

**Response:**
```json
{
  "trends": [
    {
      "timestamp": "2024-01-01T00:00:00Z",
      "total_signals": 10,
      "approved": 8,
      "disapproved": 2,
      "approval_rate": 0.80
    },
    {
      "timestamp": "2024-01-01T01:00:00Z",
      "total_signals": 15,
      "approved": 13,
      "disapproved": 2,
      "approval_rate": 0.87
    }
  ],
  "summary": {
    "total_periods": 24,
    "average_approval_rate": 0.85,
    "trend_direction": "improving",
    "peak_approval_time": "2024-01-01T14:00:00Z"
  }
}
```

### Data Export

#### `GET /signals/export`
Export RLHF signals for analysis and training.

**Query Parameters:**
- `format` (str): Export format (json, csv)
- `ecosystem_id` (int, optional): Filter by ecosystem
- `agent_id` (str, optional): Filter by agent
- `task_type` (str, optional): Filter by task type
- `start_date` (datetime, optional): Start date filter
- `end_date` (datetime, optional): End date filter

**Response:**
```json
{
  "success": true,
  "export_id": "export_12345",
  "file_path": "/exports/rlhf_signals_export_12345.json",
  "record_count": 150,
  "file_size": "2.5MB",
  "download_url": "/exports/download/export_12345"
}
```

## Data Models

### SignalIn
Request model for submitting a new RLHF signal.

**Fields:**
- `agent_id` (str): Identifier for the agent
- `task_type` (str): Type of task being evaluated
- `approved` (bool): Whether the agent response was approved
- `ecosystem_id` (Optional[int]): Associated ecosystem ID

### SignalOut
Response model for RLHF signal data.

**Fields:**
- `id` (int): Unique identifier for the signal
- `agent_id` (str): Agent identifier
- `task_type` (str): Task type
- `approved` (bool): Approval status
- `ecosystem_id` (Optional[int]): Ecosystem ID
- `timestamp` (str): Signal timestamp

### SignalAnalytics
Analytics data for RLHF signals.

**Fields:**
- `total_signals` (int): Total number of signals
- `approval_rate` (float): Overall approval rate
- `signals_by_agent` (Dict[str, Dict]): Signals grouped by agent
- `signals_by_task_type` (Dict[str, Dict]): Signals grouped by task type
- `trends` (Dict[str, List]): Trend data over time

## Task Types

### Supported Task Types
- `customer_support`: Customer support interactions
- `content_generation`: Content creation tasks
- `data_analysis`: Data analysis and insights
- `code_generation`: Code writing and debugging
- `translation`: Language translation tasks
- `summarization`: Text summarization tasks
- `question_answering`: Q&A interactions
- `creative_writing`: Creative content generation

### Task Type Configuration
Task types can be configured with specific parameters:

```json
{
  "task_type": "customer_support",
  "parameters": {
    "response_time_threshold": 30,
    "satisfaction_criteria": ["helpful", "accurate", "polite"],
    "context_requirements": ["conversation_history", "user_profile"]
  }
}
```

## Signal Collection Process

### Signal Submission Flow
1. **Agent Response**: Agent generates a response to a user query
2. **Human Evaluation**: Human evaluator reviews the response
3. **Signal Submission**: Evaluator submits approval/disapproval signal
4. **Data Storage**: Signal is stored with metadata and context
5. **Analysis**: Signal is included in analytics and trend analysis

### Signal Validation
- **Agent ID Validation**: Ensures agent exists and is accessible
- **Task Type Validation**: Validates task type against supported types
- **Ecosystem Validation**: Ensures signal is for correct ecosystem
- **Timestamp Validation**: Ensures timestamp is valid and recent

## Usage Examples

### Submit a Signal
```python
import requests

# Submit approval signal
signal_data = {
    "agent_id": "agent_123",
    "task_type": "customer_support",
    "approved": True,
    "ecosystem_id": 1
}

response = requests.post("/signals", json=signal_data)
signal = response.json()
print(f"Signal submitted: {signal['id']}")
```

### Get Signal Analytics
```python
import requests

# Get approval rate analytics
response = requests.get("/signals/analytics/summary", params={
    "ecosystem_id": 1,
    "start_date": "2024-01-01T00:00:00Z",
    "end_date": "2024-01-31T23:59:59Z"
})

analytics = response.json()
print(f"Overall approval rate: {analytics['approval_rate']:.2%}")
print(f"Total signals: {analytics['total_signals']}")
```

### Export Signals for Training
```python
import requests

# Export signals for model training
response = requests.get("/signals/export", params={
    "format": "json",
    "ecosystem_id": 1,
    "task_type": "customer_support",
    "start_date": "2024-01-01T00:00:00Z",
    "end_date": "2024-01-31T23:59:59Z"
})

export_info = response.json()
print(f"Export created: {export_info['file_path']}")
print(f"Records: {export_info['record_count']}")
```

## Security and Access Control

### Authentication
- All endpoints require valid user authentication
- Users must be authenticated to submit or view signals

### Authorization
- Users can only access signals from their ecosystem
- Signal submission is restricted to ecosystem members
- Analytics access is controlled by ecosystem permissions

### Data Privacy
- Signal data is isolated by ecosystem
- Personal information is not stored with signals
- Export functionality respects data privacy requirements

## Error Handling

### Common Error Scenarios

**Invalid Agent ID:**
```json
{
  "detail": "Invalid agent ID"
}
```

**Invalid Task Type:**
```json
{
  "detail": "Unsupported task type"
}
```

**Ecosystem Access Denied:**
```json
{
  "detail": "Access denied to ecosystem signals"
}
```

**Export Failed:**
```json
{
  "detail": "Export generation failed",
  "error": "Insufficient data for export"
}
```

## Performance Considerations

### Data Storage
- Signals are stored in JSON files for persistence
- File-based storage provides good performance for read operations
- Automatic file management and cleanup

### Analytics Performance
- Analytics are computed on-demand
- Caching is used for frequently accessed analytics
- Pagination is used for large result sets

### Export Performance
- Large exports are processed asynchronously
- Export files are compressed to reduce size
- Download links are provided for large exports

## Dependencies

- `modules.database.get_db`: Database session dependency
- `modules.models.RLHFSignal`: RLHF signal model
- `modules.models.User`: User model for authentication
- `modules.models.UserEcosystemMembership`: Ecosystem membership model
- `modules.api.auth.current_active_user`: Authentication dependency
- `modules.api.utils.get_current_ecosystem_id_dependency`: Ecosystem context
- `modules.api.utils.require_ecosystem_membership`: Ecosystem membership validation
