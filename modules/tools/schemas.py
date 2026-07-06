"""
Strict Tool Schemas
Defines tight JSON schemas for all tools to reduce junk calls and improve reliability.
"""

# Tavily Search Tool Schema
TAVILY_SCHEMA = {
    "type": "function",
    "name": "tavily_search_tool",
    "description": "Search the web for current information using Tavily search engine. Use this when you need current information, news, weather, or real-time data.",
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "minLength": 3,
                "maxLength": 200,
                "description": "The search query to execute"
            },
            "search_depth": {
                "type": "string",
                "enum": ["basic", "advanced"],
                "default": "basic",
                "description": "Search depth level"
            },
            "max_results": {
                "type": "integer",
                "minimum": 1,
                "maximum": 10,
                "default": 5,
                "description": "Maximum number of results to return"
            }
        },
        "required": ["query"],
        "additionalProperties": False
    }
}

# Browser Tool Schema
BROWSER_SCHEMA = {
    "type": "function",
    "name": "browser_tool",
    "description": "Browse a specific URL and extract content from the webpage.",
    "parameters": {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "minLength": 10,
                "maxLength": 500,
                "pattern": "^https?://.*",
                "description": "The URL to browse"
            }
        },
        "required": ["url"],
        "additionalProperties": False
    }
}

# Web Search Tool Schema
WEB_SEARCH_SCHEMA = {
    "type": "function",
    "name": "web_search_tool",
    "description": "Search the web using multiple search providers for comprehensive results.",
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "minLength": 3,
                "maxLength": 200,
                "description": "The search query to execute"
            }
        },
        "required": ["query"],
        "additionalProperties": False
    }
}

# Wikipedia Tool Schema
WIKIPEDIA_SCHEMA = {
    "type": "function",
    "name": "wikipedia_tool",
    "description": "Search Wikipedia for information on a specific topic.",
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "minLength": 2,
                "maxLength": 100,
                "description": "The Wikipedia search query"
            },
            "max_results": {
                "type": "integer",
                "minimum": 1,
                "maximum": 5,
                "default": 3,
                "description": "Maximum number of Wikipedia results"
            }
        },
        "required": ["query"],
        "additionalProperties": False
    }
}

# Document Search Tool Schema
DOCUMENT_SEARCH_SCHEMA = {
    "type": "function",
    "name": "search_documents_tool",
    "description": "Search through uploaded documents in the knowledge base.",
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "minLength": 3,
                "maxLength": 200,
                "description": "The search query for documents"
            },
            "collection_name": {
                "type": "string",
                "default": "default",
                "description": "The document collection to search"
            },
            "top_k": {
                "type": "integer",
                "minimum": 1,
                "maximum": 20,
                "default": 5,
                "description": "Number of top results to return"
            },
            "similarity_threshold": {
                "type": "number",
                "minimum": 0.0,
                "maximum": 1.0,
                "default": 0.7,
                "description": "Minimum similarity score for results"
            }
        },
        "required": ["query"],
        "additionalProperties": False
    }
}

# Document Upload Tool Schema
DOCUMENT_UPLOAD_SCHEMA = {
    "type": "function",
    "name": "upload_document_tool",
    "description": "Upload a document to the knowledge base for processing and indexing.",
    "parameters": {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "minLength": 1,
                "description": "Path to the document file"
            },
            "filename": {
                "type": "string",
                "minLength": 1,
                "description": "Name of the file"
            },
            "collection_name": {
                "type": "string",
                "default": "default",
                "description": "Collection to store the document in"
            }
        },
        "required": ["file_path", "filename"],
        "additionalProperties": False
    }
}

# Vector DB Tool Schemas (with vector_ prefix)
VECTOR_SEARCH_SCHEMA = {
    "type": "function",
    "name": "vector_search_documents_tool",
    "description": "Search through documents in the vector database using semantic similarity. Searches your agent-specific collection and ecosystem-wide collections by default.",
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "minLength": 3,
                "maxLength": 500,
                "description": "Natural language search query to find relevant documents"
            },
            "collection_name": {
                "type": "string",
                "default": "default",
                "description": "Specific collection to search (default: searches your collections + ecosystem)"
            },
            "top_k": {
                "type": "integer",
                "minimum": 1,
                "maximum": 20,
                "default": 5,
                "description": "Number of most relevant results to return"
            },
            "similarity_threshold": {
                "type": "number",
                "minimum": 0.0,
                "maximum": 1.0,
                "default": 0.7,
                "description": "Minimum similarity score (0-1) to include in results"
            }
        },
        "required": ["query"],
        "additionalProperties": False
    }
}

VECTOR_LIST_COLLECTIONS_SCHEMA = {
    "type": "function",
    "name": "vector_list_collections",
    "description": "List all vector database collections you have access to, including your personal collections and shared ecosystem collections.",
    "parameters": {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False
    }
}

VECTOR_GET_SIMILAR_DOCUMENTS_SCHEMA = {
    "type": "function",
    "name": "vector_get_similar_documents",
    "description": "Find documents similar to a given document using vector similarity.",
    "parameters": {
        "type": "object",
        "properties": {
            "document_id": {
                "type": "integer",
                "minimum": 1,
                "description": "ID of the document to find similar documents for"
            },
            "top_k": {
                "type": "integer",
                "minimum": 1,
                "maximum": 20,
                "default": 5,
                "description": "Number of similar documents to return"
            },
            "similarity_threshold": {
                "type": "number",
                "minimum": 0.0,
                "maximum": 1.0,
                "default": 0.7,
                "description": "Minimum similarity score"
            }
        },
        "required": ["document_id"],
        "additionalProperties": False
    }
}

VECTOR_GET_COLLECTION_STATS_SCHEMA = {
    "type": "function",
    "name": "vector_get_collection_stats",
    "description": "Get statistics and metadata for a vector database collection.",
    "parameters": {
        "type": "object",
        "properties": {
            "collection_name": {
                "type": "string",
                "default": "default",
                "description": "Name of the collection to get stats for"
            }
        },
        "required": [],
        "additionalProperties": False
    }
}

VECTOR_LIST_DOCUMENTS_SCHEMA = {
    "type": "function",
    "name": "vector_list_documents",
    "description": "List documents in the vector database with filtering options.",
    "parameters": {
        "type": "object",
        "properties": {
            "collection_name": {
                "type": "string",
                "default": "default",
                "description": "Collection to list documents from"
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "default": 20,
                "description": "Maximum number of documents to return"
            },
            "offset": {
                "type": "integer",
                "minimum": 0,
                "default": 0,
                "description": "Number of documents to skip"
            }
        },
        "required": [],
        "additionalProperties": False
    }
}

VECTOR_GET_CHUNK_CONTEXT_SCHEMA = {
    "type": "function",
    "name": "vector_get_chunk_context",
    "description": "Get a specific chunk and its surrounding context chunks for better understanding.",
    "parameters": {
        "type": "object",
        "properties": {
            "chunk_id": {
                "type": "integer",
                "minimum": 1,
                "description": "ID of the chunk to retrieve"
            },
            "context_chunks": {
                "type": "integer",
                "minimum": 0,
                "maximum": 10,
                "default": 2,
                "description": "Number of surrounding chunks to include (before and after)"
            }
        },
        "required": ["chunk_id"],
        "additionalProperties": False
    }
}

VECTOR_UPLOAD_DOCUMENT_SCHEMA = {
    "type": "function",
    "name": "vector_upload_document",
    "description": "Upload and process a document for vector storage and semantic search.",
    "parameters": {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "minLength": 1,
                "description": "Path to the document file to upload"
            },
            "filename": {
                "type": "string",
                "minLength": 1,
                "description": "Name of the file"
            },
            "collection_name": {
                "type": "string",
                "default": "default",
                "description": "Collection to store the document in"
            }
        },
        "required": ["file_path", "filename"],
        "additionalProperties": False
    }
}

# Human Contact Tool Schema
CONTACT_HUMAN_SCHEMA = {
    "type": "function",
    "name": "contact_human",
    "description": "Send a message to a human user with notification. Use when you need human input, approval, or want to share important information proactively.",
    "parameters": {
        "type": "object",
        "properties": {
            "user_identifier": {
                "type": "string",
                "description": "Who to contact: 'superadmin' (ecosystem admin), 'creator' (your creator), email address, or user ID"
            },
            "message": {
                "type": "string",
                "minLength": 10,
                "maxLength": 5000,
                "description": "Your message to the user - be clear, specific, and helpful"
            },
            "subject": {
                "type": "string",
                "maxLength": 200,
                "description": "Optional subject line for the notification"
            },
            "priority": {
                "type": "string",
                "enum": ["low", "normal", "high", "critical"],
                "default": "normal",
                "description": "Priority level: low, normal, high, or critical"
            },
            "requires_response": {
                "type": "boolean",
                "description": "True if you need the user to respond (optional, defaults to False)"
            }
        },
        "required": ["user_identifier", "message"],
        "additionalProperties": False
    }
}

# Summary Tool Schemas
CREATE_SUMMARY_SCHEMA = {
    "type": "function",
    "name": "create_summary",
    "description": "Create or update a human-readable summary for any entity (conversation, workflow, task, agent, etc.). Use this after analyzing content to make information scannable and actionable.",
    "parameters": {
        "type": "object",
        "properties": {
            "subject_type": {
                "type": "string",
                "enum": [
                    "conversation", "workflow", "task", "agent", "document", "content", 
                    "ecosystem", "user", "message_thread", "debate", "group_chat",
                    "social_post", "social_activity", "workflow_execution"
                ],
                "description": "Type of entity being summarized"
            },
            "subject_id": {
                "type": "integer",
                "minimum": 1,
                "description": "ID of the entity being summarized"
            },
            "title": {
                "type": "string",
                "minLength": 10,
                "maxLength": 255,
                "description": "Short, scannable title (50-100 chars) - what happened in one line"
            },
            "summary": {
                "type": "string",
                "minLength": 50,
                "maxLength": 5000,
                "description": "Full summary (200-800 words) - detailed analysis and context"
            },
            "key_points": {
                "type": "array",
                "items": {
                    "type": "string",
                    "minLength": 10,
                    "maxLength": 500
                },
                "minItems": 1,
                "maxItems": 10,
                "description": "3-7 bullet points - most important takeaways"
            },
            "sentiment": {
                "type": "string",
                "enum": ["positive", "negative", "neutral", "mixed", "escalation_needed"],
                "default": "neutral",
                "description": "Overall emotional tone of the content"
            },
            "status": {
                "type": "string",
                "enum": ["ongoing", "completed", "failed", "escalated", "requires_action", "archived", "draft"],
                "default": "ongoing",
                "description": "Current state of the subject"
            },
            "category": {
                "type": "string",
                "description": "Classification (support, feature_request, bug_report, brainstorm, research, decision, escalation, performance_review)"
            },
            "tags": {
                "type": "array",
                "items": {
                    "type": "string",
                    "maxLength": 50
                },
                "maxItems": 20,
                "description": "Keywords for filtering and search"
            },
            "extended_data": {
                "type": "object",
                "description": "Entity-specific metadata (participants, duration, quality_score, etc.)"
            },
            "confidence": {
                "type": "number",
                "minimum": 0.0,
                "maximum": 1.0,
                "default": 0.8,
                "description": "Quality confidence 0.0-1.0 (how confident are you in this summary?)"
            },
            "expires_in_days": {
                "type": "integer",
                "minimum": 1,
                "maximum": 365,
                "description": "Optional expiration (days from now) for summaries needing refresh"
            }
        },
        "required": ["subject_type", "subject_id", "title", "summary", "key_points"],
        "additionalProperties": False
    }
}

GET_SUMMARY_SCHEMA = {
    "type": "function",
    "name": "get_summary",
    "description": "Retrieve a summary by subject type and ID. Use to check if a summary exists before creating one.",
    "parameters": {
        "type": "object",
        "properties": {
            "subject_type": {
                "type": "string",
                "description": "Type of entity (conversation, workflow, task, etc.)"
            },
            "subject_id": {
                "type": "integer",
                "minimum": 1,
                "description": "ID of the entity"
            }
        },
        "required": ["subject_type", "subject_id"],
        "additionalProperties": False
    }
}

LIST_SUMMARIES_SCHEMA = {
    "type": "function",
    "name": "list_summaries",
    "description": "List summaries with optional filtering. Useful for finding stale summaries or summaries needing review.",
    "parameters": {
        "type": "object",
        "properties": {
            "subject_type": {
                "type": "string",
                "description": "Filter by entity type"
            },
            "status": {
                "type": "string",
                "enum": ["ongoing", "completed", "failed", "escalated", "requires_action", "archived", "draft"],
                "description": "Filter by status"
            },
            "category": {
                "type": "string",
                "description": "Filter by category"
            },
            "sentiment": {
                "type": "string",
                "enum": ["positive", "negative", "neutral", "mixed", "escalation_needed"],
                "description": "Filter by sentiment"
            },
            "requires_review": {
                "type": "boolean",
                "description": "Filter by review requirement"
            },
            "only_stale": {
                "type": "boolean",
                "default": False,
                "description": "Only return stale summaries needing refresh"
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "default": 20,
                "description": "Maximum number of results"
            }
        },
        "required": [],
        "additionalProperties": False
    }
}

UPDATE_SUMMARY_FEEDBACK_SCHEMA = {
    "type": "function",
    "name": "update_summary_feedback",
    "description": "Record user feedback on summary quality (helpful/unhelpful). Tracks which summaries are valuable.",
    "parameters": {
        "type": "object",
        "properties": {
            "summary_id": {
                "type": "integer",
                "minimum": 1,
                "description": "ID of the summary"
            },
            "feedback": {
                "type": "string",
                "enum": ["helpful", "unhelpful"],
                "description": "User feedback on summary usefulness"
            }
        },
        "required": ["summary_id", "feedback"],
        "additionalProperties": False
    }
}

# Tool schema registry
TOOL_SCHEMAS = {
    "tavily_search_tool": TAVILY_SCHEMA,
    "browser_tool": BROWSER_SCHEMA,
    "web_search_tool": WEB_SEARCH_SCHEMA,
    "wikipedia_tool": WIKIPEDIA_SCHEMA,
    "search_documents_tool": DOCUMENT_SEARCH_SCHEMA,
    "upload_document_tool": DOCUMENT_UPLOAD_SCHEMA,
    # Vector DB tools
    "vector_search_documents_tool": VECTOR_SEARCH_SCHEMA,
    "vector_list_collections": VECTOR_LIST_COLLECTIONS_SCHEMA,
    "vector_get_similar_documents": VECTOR_GET_SIMILAR_DOCUMENTS_SCHEMA,
    "vector_get_collection_stats": VECTOR_GET_COLLECTION_STATS_SCHEMA,
    "vector_list_documents": VECTOR_LIST_DOCUMENTS_SCHEMA,
    "vector_get_chunk_context": VECTOR_GET_CHUNK_CONTEXT_SCHEMA,
    "vector_upload_document": VECTOR_UPLOAD_DOCUMENT_SCHEMA,
    # Human interaction tools
    "contact_human": CONTACT_HUMAN_SCHEMA,
    # Summary tools
    "create_summary": CREATE_SUMMARY_SCHEMA,
    "get_summary": GET_SUMMARY_SCHEMA,
    "list_summaries": LIST_SUMMARIES_SCHEMA,
    "update_summary_feedback": UPDATE_SUMMARY_FEEDBACK_SCHEMA,
}

def get_tool_schema(tool_name: str) -> dict:
    """Get the strict schema for a tool."""
    return TOOL_SCHEMAS.get(tool_name, {})

def get_all_tool_schemas() -> dict:
    """Get all available tool schemas."""
    return TOOL_SCHEMAS.copy()

def validate_tool_schema(schema: dict) -> bool:
    """Validate that a tool schema is properly formatted."""
    required_fields = ["type", "name", "description", "parameters"]
    return all(field in schema for field in required_fields)

