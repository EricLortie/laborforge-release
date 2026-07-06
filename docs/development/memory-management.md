# Memory Management Guide

## Current Memory System Status

Our system uses a hybrid memory approach combining LangGraph's state management with our existing memory infrastructure. This document outlines our current memory architecture and optimization strategies.

## 🏗️ Current Memory Architecture

### 1. **Multi-Layer Memory System**

```
┌─────────────────────────────────────────────────────────────┐
│                    User Interface Layer                     │
├─────────────────────────────────────────────────────────────┤
│                 Conversation Management                     │
├─────────────────────────────────────────────────────────────┤
│              LangGraph State Management                    │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────┐ │
│  │   Agent State   │  │  Tool State     │  │  User State │ │
│  │                 │  │                 │  │             │ │
│  │ • Messages      │  │ • Tool Results  │  │ • Preferences│ │
│  │ • Instructions  │  │ • Execution     │  │ • History   │ │
│  │ • Persona       │  │ • Status        │  │ • Settings  │ │
│  └─────────────────┘  └─────────────────┘  └─────────────┘ │
├─────────────────────────────────────────────────────────────┤
│              Persistent Memory Storage                     │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────┐ │
│  │  Database       │  │  Vector Store   │  │  File Cache │ │
│  │  (PostgreSQL)   │  │  (Chroma/Pinecone)│  (Local)    │ │
│  └─────────────────┘  └─────────────────┘  └─────────────┘ │
└─────────────────────────────────────────────────────────────┘
```

### 2. **Memory Types and Lifespan**

#### **Short-Term Memory (Conversation Context)**
- **Storage**: LangGraph state objects
- **Lifespan**: Single conversation thread
- **Size**: 5-15MB per conversation
- **Purpose**: Immediate context and tool execution state

#### **Medium-Term Memory (Session Memory)**
- **Storage**: Database checkpoints
- **Lifespan**: User session (can be resumed)
- **Size**: 10-50MB per session
- **Purpose**: Conversation continuity and state persistence

#### **Long-Term Memory (Persistent Knowledge)**
- **Storage**: Vector databases and structured storage
- **Lifespan**: Indefinite (until manually deleted)
- **Size**: Variable (depends on content)
- **Purpose**: User preferences, learned information, tool results

## 🔧 Current Memory Implementation

### 1. **LangGraph State Management**

#### **State Structure**
```python
class AgentState(TypedDict):
    """Current conversation state managed by LangGraph"""
    input: str                    # Current user input
    messages: List[Dict]          # Conversation history
    iteration_count: int          # Current iteration (prevents loops)
    max_iterations: int           # Maximum allowed iterations
    needs_tools: bool             # Whether tools are needed
    tool_request: str             # Tool execution request
    output: str                   # Agent response
    ecosystem_id: int             # Current ecosystem
    agent_id: int                 # Current agent
    conversation_id: int          # Conversation identifier
    user_id: int                 # User identifier
```

#### **State Lifecycle**
```python
def _create_initial_state(self, message: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Create initial state for conversation"""
    return {
        "input": message,
        "messages": context.get("messages", []),
        "iteration_count": 0,
        "max_iterations": 3,  # Critical for loop prevention
        "needs_tools": False,
        "tool_request": "",
        "output": "",
        "ecosystem_id": self.ecosystem_id,
        "agent_id": self.agent_id,
        "conversation_id": context.get("conversation_id", 0),
        "user_id": context.get("user_id", 0)
    }
```

### 2. **Existing Memory System Integration**

#### **LangGraphMemory Class**
```python
class LangGraphMemory:
    """Integration layer between LangGraph and existing memory system"""
    
    def __init__(self, agent_config: Dict[str, Any]):
        self.agent_config = agent_config
        self.conversation_manager = self._get_conversation_manager()
        self.vector_store = self._get_vector_store()
    
    def add_message(self, message: BaseMessage):
        """Add message to conversation history"""
        # Store in existing conversation system
        self.conversation_manager.add_message(message)
        
        # Also store in vector store for semantic search
        if hasattr(message, 'content') and message.content:
            self._store_in_vector_store(message.content)
    
    def get_recent_messages(self, limit: int = 10) -> List[BaseMessage]:
        """Get recent conversation messages"""
        return self.conversation_manager.get_recent_messages(limit)
    
    def get_memory_summary(self) -> str:
        """Get conversation memory summary"""
        return self.conversation_manager.get_memory_summary()
    
    def clear_memory(self):
        """Clear conversation memory"""
        self.conversation_manager.clear_memory()
    
    def _store_in_vector_store(self, content: str):
        """Store content in vector store for long-term memory"""
        try:
            # Use existing vector store integration
            self.vector_store.add_texts(
                texts=[content],
                metadatas=[{"type": "conversation", "timestamp": datetime.utcnow().isoformat()}]
            )
        except Exception as e:
            logger.warning(f"Failed to store in vector store: {e}")
```

## 🚨 Memory Management Challenges

### 1. **State Bloat Prevention**

#### **Current Safeguards**
- **Iteration limits**: Maximum 3 iterations per conversation
- **State validation**: Ensure state objects are serializable
- **Memory cleanup**: Remove large objects after processing

#### **Additional Strategies Needed**
```python
def prevent_state_bloat(state: Dict[str, Any]) -> Dict[str, Any]:
    """Prevent state objects from growing too large"""
    max_state_size = 10 * 1024 * 1024  # 10MB limit
    current_size = estimate_state_size(state)
    
    if current_size > max_state_size:
        return compress_state(state)
    
    return state

def estimate_state_size(state: Dict[str, Any]) -> int:
    """Estimate memory usage of state object"""
    import sys
    return sys.getsizeof(str(state))

def compress_state(state: Dict[str, Any]) -> Dict[str, Any]:
    """Compress state to reduce memory usage"""
    compressed_state = state.copy()
    
    # Compress message history
    if "messages" in compressed_state:
        messages = compressed_state["messages"]
        if len(messages) > 20:
            # Keep recent messages, summarize older ones
            recent_messages = messages[-10:]
            older_messages = messages[:-10]
            
            summary = create_message_summary(older_messages)
            compressed_state["messages"] = [
                {"role": "system", "content": f"Previous messages summary: {summary}"},
                *recent_messages
            ]
    
    # Remove large temporary objects
    for key in ["raw_documents", "intermediate_results", "debug_info"]:
        if key in compressed_state:
            del compressed_state[key]
    
    return compressed_state
```

### 2. **Memory Leak Prevention**

#### **Checkpoint Management**
```python
class MemoryManager:
    def __init__(self, max_checkpoints_per_thread=10, cleanup_interval=3600):
        self.max_checkpoints_per_thread = max_checkpoints_per_thread
        self.cleanup_interval = cleanup_interval
        self.last_cleanup = time.time()
    
    def manage_checkpoints(self, thread_id: str, current_state: Dict[str, Any]):
        """Manage checkpoints to prevent memory leaks"""
        # Check if cleanup is needed
        if time.time() - self.last_cleanup > self.cleanup_interval:
            self._cleanup_old_checkpoints()
            self.last_cleanup = time.time()
        
        # Limit checkpoints per thread
        self._limit_checkpoints_per_thread(thread_id)
    
    def _cleanup_old_checkpoints(self):
        """Remove old checkpoints to free memory"""
        cutoff_time = datetime.utcnow() - timedelta(hours=24)
        
        # Clean up checkpoints older than 24 hours
        # Implementation depends on your checkpointing system
        pass
    
    def _limit_checkpoints_per_thread(self, thread_id: str):
        """Limit number of checkpoints per thread"""
        # Keep only the most recent checkpoints
        # Implementation depends on your checkpointing system
        pass
```

## 🚀 Memory Optimization Strategies

### 1. **Conversation Summarization**

#### **Automatic Summarization**
```python
class ConversationSummarizer:
    def __init__(self, llm_provider, max_messages_before_summary=50):
        self.llm_provider = llm_provider
        self.max_messages_before_summary = max_messages_before_summary
    
    def should_summarize(self, messages: List[Dict]) -> bool:
        """Determine if conversation should be summarized"""
        return len(messages) > self.max_messages_before_summary
    
    def create_summary(self, messages: List[Dict]) -> str:
        """Create summary of conversation history"""
        if not messages:
            return "No conversation history."
        
        # Extract key information from messages
        conversation_text = "\n".join([
            f"{msg.get('role', 'unknown')}: {msg.get('content', '')}"
            for msg in messages
        ])
        
        # Use LLM to create summary
        summary_prompt = f"""
        Please create a concise summary of the following conversation, 
        highlighting the key points, decisions made, and important information:
        
        {conversation_text}
        
        Summary:
        """
        
        try:
            response = self.llm_provider.invoke(summary_prompt)
            return response.content if hasattr(response, 'content') else str(response)
        except Exception as e:
            logger.warning(f"Failed to create summary: {e}")
            return "Conversation summary unavailable."
    
    def summarize_conversation(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """Summarize conversation and update state"""
        messages = state.get("messages", [])
        
        if self.should_summarize(messages):
            summary = self.create_summary(messages)
            
            # Replace old messages with summary and recent ones
            recent_messages = messages[-10:]  # Keep last 10 messages
            
            updated_state = state.copy()
            updated_state["messages"] = [
                {"role": "system", "content": f"Conversation summary: {summary}"},
                *recent_messages
            ]
            
            return updated_state
        
        return state
```

### 2. **Intelligent Memory Retention**

#### **Memory Importance Scoring**
```python
class MemoryScorer:
    def __init__(self):
        self.importance_factors = {
            "user_preference": 10,      # User explicitly stated preferences
            "tool_result": 8,           # Results from tool execution
            "decision_point": 7,        # Important decisions made
            "factual_information": 6,   # Factual data shared
            "casual_conversation": 2,   # General chat
            "greeting": 1               # Basic greetings
        }
    
    def score_message_importance(self, message: Dict[str, Any]) -> float:
        """Score message importance for memory retention"""
        content = message.get("content", "").lower()
        role = message.get("role", "unknown")
        
        # Base score from role
        base_score = self.importance_factors.get(role, 1)
        
        # Adjust based on content analysis
        if "prefer" in content or "like" in content or "don't like" in content:
            base_score *= 2  # User preferences are important
        
        if "remember" in content or "save" in content:
            base_score *= 3  # Explicit memory requests
        
        if "decision" in content or "choose" in content:
            base_score *= 1.5  # Decision points
        
        return min(base_score, 10)  # Cap at 10
    
    def filter_important_messages(self, messages: List[Dict], threshold: float = 5.0) -> List[Dict]:
        """Filter messages to keep only important ones"""
        important_messages = []
        
        for message in messages:
            importance = self.score_message_importance(message)
            if importance >= threshold:
                important_messages.append(message)
        
        return important_messages
```

### 3. **Vector Store Optimization**

#### **Efficient Storage and Retrieval**
```python
class VectorStoreManager:
    def __init__(self, vector_store, embedding_model):
        self.vector_store = vector_store
        self.embedding_model = embedding_model
        self.cache = {}  # Simple in-memory cache
    
    def store_conversation_memory(self, content: str, metadata: Dict[str, Any]):
        """Store conversation content in vector store"""
        try:
            # Generate embedding
            embedding = self.embedding_model.embed_query(content)
            
            # Store with metadata
            self.vector_store.add_embeddings(
                embeddings=[embedding],
                metadatas=[metadata],
                texts=[content]
            )
            
            # Cache for quick access
            cache_key = hash(content)
            self.cache[cache_key] = {
                "content": content,
                "metadata": metadata,
                "timestamp": datetime.utcnow()
            }
            
        except Exception as e:
            logger.error(f"Failed to store in vector store: {e}")
    
    def retrieve_relevant_memories(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        """Retrieve relevant memories based on query"""
        try:
            # Generate query embedding
            query_embedding = self.embedding_model.embed_query(query)
            
            # Search vector store
            results = self.vector_store.similarity_search_by_vector(
                query_embedding,
                k=limit
            )
            
            return [
                {
                    "content": result.page_content,
                    "metadata": result.metadata,
                    "score": result.score if hasattr(result, 'score') else None
                }
                for result in results
            ]
            
        except Exception as e:
            logger.error(f"Failed to retrieve from vector store: {e}")
            return []
    
    def cleanup_old_memories(self, days_to_keep: int = 30):
        """Clean up old memories to prevent bloat"""
        cutoff_date = datetime.utcnow() - timedelta(days=days_to_keep)
        
        # Implementation depends on your vector store
        # This is a placeholder for the cleanup logic
        pass
```

## 📊 Memory Performance Metrics

### **Key Metrics to Monitor**
```python
memory_metrics = {
    "state_size": {
        "measurement": "Average state size per conversation",
        "target": "< 10MB",
        "alert_threshold": "> 20MB",
        "optimization": "State compression, summarization"
    },
    "memory_usage": {
        "measurement": "Total memory usage across all conversations",
        "target": "< 1GB",
        "alert_threshold": "> 2GB",
        "optimization": "Memory cleanup, checkpoint management"
    },
    "conversation_length": {
        "measurement": "Average messages per conversation",
        "target": "< 50 messages",
        "alert_threshold": "> 100 messages",
        "optimization": "Automatic summarization"
    },
    "vector_store_size": {
        "measurement": "Total vector store size",
        "target": "< 5GB",
        "alert_threshold": "> 10GB",
        "optimization": "Memory cleanup, importance filtering"
    }
}
```

### **Memory Monitoring Dashboard**
```python
class MemoryMonitor:
    def __init__(self):
        self.metrics_history = []
    
    def collect_memory_metrics(self):
        """Collect current memory usage metrics"""
        import psutil
        import os
        
        # System memory usage
        system_memory = psutil.virtual_memory()
        
        # Process memory usage
        process = psutil.Process(os.getpid())
        process_memory = process.memory_info()
        
        # Database memory usage (if applicable)
        db_memory = self._get_database_memory_usage()
        
        # Vector store memory usage
        vector_store_memory = self._get_vector_store_memory_usage()
        
        metrics = {
            "timestamp": datetime.utcnow().isoformat(),
            "system_memory_percent": system_memory.percent,
            "system_memory_available_gb": system_memory.available / (1024**3),
            "process_memory_mb": process_memory.rss / (1024**2),
            "database_memory_mb": db_memory,
            "vector_store_memory_mb": vector_store_memory,
            "total_memory_mb": (process_memory.rss + db_memory + vector_store_memory) / (1024**2)
        }
        
        self.metrics_history.append(metrics)
        
        # Keep only last 1000 metrics
        if len(self.metrics_history) > 1000:
            self.metrics_history = self.metrics_history[-1000:]
        
        return metrics
    
    def get_memory_trends(self, hours: int = 24) -> Dict[str, Any]:
        """Analyze memory usage trends"""
        cutoff_time = datetime.utcnow() - timedelta(hours=hours)
        
        recent_metrics = [
            m for m in self.metrics_history
            if datetime.fromisoformat(m["timestamp"]) >= cutoff_time
        ]
        
        if not recent_metrics:
            return {"error": "No metrics available for specified time period"}
        
        # Calculate trends
        total_memory_values = [m["total_memory_mb"] for m in recent_metrics]
        
        return {
            "time_period": f"Last {hours} hours",
            "average_memory_mb": sum(total_memory_values) / len(total_memory_values),
            "peak_memory_mb": max(total_memory_values),
            "memory_growth_rate": self._calculate_growth_rate(total_memory_values),
            "recommendations": self._generate_recommendations(recent_metrics)
        }
    
    def _calculate_growth_rate(self, values: List[float]) -> float:
        """Calculate memory growth rate over time"""
        if len(values) < 2:
            return 0.0
        
        # Simple linear regression
        x = list(range(len(values)))
        y = values
        
        n = len(values)
        sum_x = sum(x)
        sum_y = sum(y)
        sum_xy = sum(x[i] * y[i] for i in range(n))
        sum_x2 = sum(x[i] ** 2 for i in range(n))
        
        slope = (n * sum_xy - sum_x * sum_y) / (n * sum_x2 - sum_x ** 2)
        return slope
    
    def _generate_recommendations(self, metrics: List[Dict[str, Any]]) -> List[str]:
        """Generate memory optimization recommendations"""
        recommendations = []
        
        # Check for memory bloat
        total_memory_values = [m["total_memory_mb"] for m in metrics]
        if max(total_memory_values) > 1000:  # 1GB threshold
            recommendations.append("Memory usage is high. Consider implementing state compression.")
        
        # Check for memory growth
        growth_rate = self._calculate_growth_rate(total_memory_values)
        if growth_rate > 10:  # 10MB per hour growth
            recommendations.append("Memory is growing rapidly. Check for memory leaks.")
        
        # Check system memory
        system_memory_percent = [m["system_memory_percent"] for m in metrics]
        if max(system_memory_percent) > 80:
            recommendations.append("System memory usage is high. Consider scaling up resources.")
        
        return recommendations
```

## 🚀 Implementation Roadmap

### **Phase 1: Foundation (Week 1)**
- Implement state compression and cleanup
- Add memory monitoring and metrics
- Set up basic memory optimization

### **Phase 2: Intelligence (Week 2)**
- Implement conversation summarization
- Add memory importance scoring
- Optimize vector store operations

### **Phase 3: Monitoring (Week 3)**
- Set up memory monitoring dashboard
- Implement memory alerts
- Add performance optimization

### **Phase 4: Optimization (Week 4)**
- Analyze memory usage patterns
- Implement predictive memory management
- Document memory optimization procedures

## Summary

Our current memory system provides a solid foundation with LangGraph integration. To achieve optimal performance, we need to implement:

1. **State compression**: Prevent memory bloat in conversations
2. **Intelligent retention**: Keep important information, summarize the rest
3. **Memory monitoring**: Track usage patterns and optimize accordingly
4. **Vector store optimization**: Efficient storage and retrieval of long-term memory

The enhanced memory management will make our system more efficient, scalable, and user-friendly while maintaining all existing functionality. 