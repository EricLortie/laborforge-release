# Document Authoring Workflows: Development Roadmap

**Version**: 1.0.0  
**Date**: October 21, 2025  
**Status**: Planning - Ready for Implementation

---

## Executive Summary

This roadmap outlines the development of **AI-Powered Document Authoring Workflows** - a system where agents can autonomously create complete, structured documents (blog posts, newsletters, documentation, reports, etc.) through multi-step LangGraph workflows. Documents are automatically saved to ecosystem storage, attributed to the authoring agent, and vectorized for future reference.

### Core Value Proposition

- **Agents can write complete documents** using iterative outline → expand → polish workflows
- **Automatic storage & attribution** via existing FileStorageService (local/S3/Azure/GCS/MinIO)
- **Automatic vectorization** via existing RAG task system
- **Agent-specific knowledge bases** for self-reference and memory
- **Broad applicability** across content types: blogs, newsletters, docs, reports, proposals, emails, etc.

---

## System Integration Analysis

### ✅ **What Already Exists**

#### 1. **LangGraph Execution Engine** (Complete)
- **Location**: `modules/agents/unified_agent.py`
- **Capabilities**:
  - StateGraph with conditional routing
  - Tool execution via ToolNode
  - Iteration limits and quality gates
  - PostgreSQL checkpointing
- **Status**: ✅ Production-ready, used for all agent conversations

#### 2. **Workflow Compilation & Execution** (Complete)
- **Location**: `modules/workflows/executor.py`, `compiler.py`
- **Capabilities**:
  - React Flow → LangGraph compilation
  - Streaming execution with progress tracking
  - Durable execution with PostgreSQL checkpointing
  - Node-level execution logging
- **Status**: ✅ Production-ready
- **Gap**: Currently compiles *user-defined* workflows. Document workflows will be *pre-built system workflows*.

#### 3. **File Storage System** (Complete)
- **Location**: `modules/services/file_storage_service.py`
- **Capabilities**:
  - Provider-agnostic (local, S3, Azure Blob, GCS, MinIO)
  - Agent attribution (`agent_id` on FileRecord)
  - Metadata support (`file_metadata` JSON column)
  - Async upload/download
- **Status**: ✅ Production-ready
- **Integration Point**: `upload_file()` method, returns `FileRecord` with `canonical_key`

#### 4. **RAG Task Service** (Complete)
- **Location**: `modules/services/rag_task_service.py`
- **Capabilities**:
  - `create_document_processing_task()` creates Task with `function_name='rag_document_processing'`
  - Validates embedding model and vector provider from cascading config
  - Supports `created_by_agent_id` for agent attribution
  - Handles chunking strategy, priority, retry logic
- **Status**: ✅ Production-ready
- **Integration Point**: Call after file upload to trigger vectorization

#### 5. **Scheduler RAG Execution** (Complete)
- **Location**: `modules/scheduler/__init__.py`
- **Capabilities**:
  - `_execute_rag_document_processing()` processes documents
  - Loads file from storage provider
  - Extracts text via ContentExtractionService
  - Chunks via ContentVectorService
  - Generates embeddings
  - Stores in vector collection
  - Updates task status with progress (rag_progress, rag_metadata)
- **Status**: ✅ Production-ready
- **Integration Point**: Automatically picks up tasks with `function_name='rag_document_processing'`

#### 6. **Vector Collections (Agent-Specific)** (Complete)
- **Location**: `modules/models.py` - `EcosystemVectorCollection`
- **Schema**:
  - `agent_id` (nullable ForeignKey)
  - `is_agent_specific` (Boolean)
  - `collection_name` (unique per ecosystem)
- **Status**: ✅ Production-ready
- **Integration Point**: Create/get agent-specific collection before RAG task

#### 7. **Tool Registry System** (Complete)
- **Location**: `modules/tool_registry_manager.py`, `modules/models.py` (ToolRegistry, AgentToolConfig, EcosystemToolConfig)
- **Capabilities**:
  - Dynamic tool discovery via cascading config
  - YAML-based seeding (`imports/system/tools.yaml`)
  - Per-agent tool enablement
  - Prompt templates (when_to_use, how_to_use, system_prompt_addition)
- **Status**: ✅ Production-ready
- **Integration Point**: New `author_document` tool must be registered in ToolRegistry

#### 8. **Cascading Configuration System** (Complete)
- **Location**: `modules/cascading_config.py`
- **Capabilities**:
  - System → Ecosystem → Agent config inheritance
  - Model config (LLM, embedding, audio, video capabilities)
  - Provider config (API keys, settings)
  - Tool config
- **Status**: ✅ Production-ready
- **Integration Point**: Workflow nodes use `CascadingConfigManager` to get LLM for generation

#### 9. **Resource Management** (Complete)
- **Location**: `modules/resource_management/quota_manager.py`
- **Capabilities**:
  - Action point quotas (regenerating budget)
  - Rate limiting
  - Cost tracking
  - Honor system for agent self-reporting
- **Status**: ✅ Production-ready
- **Integration Point**: Document workflow must deduct action points for generation steps

#### 10. **Agential Workflow Tools** (Complete)
- **Location**: `modules/tools/agential_workflow_tools.py`
- **Tools**:
  - `create_agent_task()` - Agents can create tasks for other agents
  - `start_agent_conversation()` - Agent-to-agent conversations
- **Status**: ✅ Production-ready
- **Related**: Document workflows follow same pattern (agent-invokable tools)

#### 11. **File Management Tools** (Partial)
- **Location**: `modules/tools/file_management_tools.py`
- **Existing Tools**:
  - `create_document_file()` - ✅ Saves text content to storage
  - `save_report()` - ✅ Convenience wrapper for reports
  - `get_file_info()` - ✅ Retrieves file metadata
  - `list_agent_files()` - ✅ Lists files by agent (basic impl)
- **Status**: ✅ 80% complete
- **Gap**: `create_document_file()` saves to storage but **does NOT trigger vectorization**. Document workflow must explicitly create RAG task.

#### 12. **YAML Seeding System** (Complete)
- **Location**: `modules/yaml_seeder.py`, `seed_complete_database.py`
- **Capabilities**:
  - Seeds tools, agents, workflows, providers from YAML
  - Ecosystem-level and system-level configs
  - Idempotent (can re-run safely)
- **Status**: ✅ Production-ready
- **Integration Point**: Add document workflow configs to `imports/system/workflows.yaml` and tool configs to `imports/system/tools.yaml`

---

## ❌ **What's Missing**

### 1. **Document Authoring Workflow Implementation** (Critical Gap)
**Missing Components**:
- ❌ `modules/workflows/document_authoring_workflow.py` - StateGraph definition
- ❌ Workflow nodes:
  - `generate_outline_node()` - LLM generates structured outline
  - `expand_section_node()` - Iterative section expansion
  - `polish_draft_node()` - Final refinement pass
  - `quality_check_node()` - Readability, length, structure validation
  - `save_and_vectorize_node()` - **Critical integration point**
- ❌ State schema: `DocumentAuthoringState` TypedDict
- ❌ Routing functions: `route_after_outline()`, `route_after_expansion()`, etc.

**Impact**: No workflow to execute—this is the core deliverable.

### 2. **`author_document` LangChain Tool** (Critical Gap)
**Missing Tool**: `modules/tools/document_authoring_tools.py`
- ❌ `@tool` decorator for LangChain integration
- ❌ Wrapper function that invokes workflow
- ❌ Input validation (document_type, topic, length, etc.)
- ❌ Error handling and fallback logic
- ❌ Returns structured response with file_id, storage_location, vector_collection_id

**Impact**: Agents can't discover or invoke the workflow—no tool means no agent access.

### 3. **Tool Registry & YAML Configuration** (Needs Creation)
**Missing Configs**:
- ❌ `imports/system/tools.yaml` entry for `author_document` tool
- ❌ Tool prompts:
  - `default_when_to_use_prompt` - Guidance on when to use
  - `default_how_to_use_prompt` - Usage instructions
  - `default_system_prompt_addition` - Context for system prompt
- ❌ Per-ecosystem enablement via `EcosystemToolConfig` seeding

**Impact**: Tool exists but agents don't know about it, can't use it.

### 4. **Vector Collection Auto-Creation Logic** (Enhancement Needed)
**Current State**: Collections are created manually or during first RAG task.  
**Need**: Automatic agent-specific collection creation on first document authoring.

**Missing Logic**:
- ❌ `get_or_create_agent_collection()` helper function
- ❌ Naming convention: `{agent_name}_authored_documents`
- ❌ Auto-configure with semantic chunking for documents

**Impact**: First document authoring fails due to missing collection, or documents go to wrong collection.

### 5. **Quality Validation Utilities** (Optional, Phase 2)
**Missing Utils**: `modules/workflows/document_utils.py`
- ❌ `calculate_readability_score()` - Flesch-Kincaid, grade level
- ❌ `check_document_structure()` - Validates intro/body/conclusion
- ❌ `estimate_word_count()` - Accurate word counting
- ❌ `validate_markdown()` - Checks for broken links, malformed headings

**Impact**: Quality checks are basic LLM-based only, no objective metrics.

### 6. **Frontend Workflow Monitoring** (Optional, Phase 3)
**Missing UI**: `frontend/src/components/workflows/DocumentWorkflowMonitor.tsx`
- ❌ Real-time progress display (outline → expansion → polish)
- ❌ Section-by-section preview as workflow executes
- ❌ Retry/cancel controls
- ❌ Download/export final document

**Impact**: No visibility into workflow progress, users/admins can't monitor.

### 7. **Pre-Built Workflow Templates** (Optional, Phase 4)
**Missing Configs**: `imports/system/workflows.yaml`
- ❌ `blog-post-authoring` workflow definition
- ❌ `newsletter-authoring` workflow definition
- ❌ `technical-documentation` workflow definition
- ❌ `research-report-authoring` workflow definition

**Impact**: Only generic document workflow exists, no domain-specific optimizations.

---

## Phased Development Plan

---

## **Phase 1: Foundation & Core Workflow** (2-3 weeks)

### **Goal**: Minimum viable document workflow that agents can invoke

### **Deliverables**

#### 1.1 **Create State Schema & Basic Workflow**
**File**: `modules/workflows/document_authoring_workflow.py`

```python
from typing import TypedDict, List, Dict, Optional
from langgraph.graph import StateGraph, END

class DocumentAuthoringState(TypedDict):
    """State for document authoring workflow."""
    # Input (required)
    document_type: str  # "blog_post", "newsletter", "documentation", "report"
    topic: str
    target_audience: str
    length_target: int  # words
    agent_id: int
    ecosystem_id: int
    
    # Workflow state
    outline: Optional[List[Dict]]  # [{"section": "Intro", "key_points": [...]}]
    outline_approved: bool
    outline_revision_count: int
    sections: Dict[str, str]  # {"intro": "content...", "body1": "content..."}
    current_section_index: int
    sections_completed: List[str]
    draft: str
    quality_score: int
    quality_issues: List[str]
    revision_count: int
    
    # Output
    final_document: str
    file_id: Optional[int]
    vector_collection_id: Optional[int]
    storage_location: Optional[str]
    word_count: int
    
    # Error handling
    error: Optional[str]
    retry_count: int
```

**Implementation**:
```python
def create_document_authoring_workflow() -> StateGraph:
    """Create the document authoring workflow graph."""
    graph = StateGraph(DocumentAuthoringState)
    
    # Add nodes
    graph.add_node("generate_outline", generate_outline_node)
    graph.add_node("expand_section", expand_section_node)
    graph.add_node("polish_draft", polish_draft_node)
    graph.add_node("quality_check", quality_check_node)
    graph.add_node("save_and_vectorize", save_and_vectorize_node)
    
    # Add routing
    graph.add_conditional_edges("generate_outline", route_after_outline, {
        "expand": "expand_section",
        "retry": "generate_outline",
        "end": END
    })
    
    graph.add_conditional_edges("expand_section", route_after_expansion, {
        "continue": "expand_section",  # Loop for next section
        "polish": "polish_draft",
        "end": END
    })
    
    graph.add_conditional_edges("quality_check", route_after_quality, {
        "save": "save_and_vectorize",
        "revise": "polish_draft",
        "end": END
    })
    
    graph.add_edge("polish_draft", "quality_check")
    graph.add_edge("save_and_vectorize", END)
    
    graph.set_entry_point("generate_outline")
    
    return graph
```

**Testing**:
- Unit test each node function
- Integration test full workflow with mock LLM
- Test error handling (LLM failures, storage failures)

---

#### 1.2 **Implement Workflow Nodes**

**A. Generate Outline Node**
```python
def generate_outline_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Generate document outline using configured LLM."""
    from modules.cascading_config import CascadingConfigManager
    from modules.providers.factory import LLMProviderFactory
    from modules.database import get_session
    
    with get_session() as db:
        # Get LLM from cascading config
        config_manager = CascadingConfigManager()
        settings = config_manager.get_all_settings_for_ecosystem(state["ecosystem_id"])
        
        # Use text_generation capability
        llm_model = settings.get("capability_models", {}).get("text_generation")
        if not llm_model:
            state["error"] = "No text generation model configured"
            return state
        
        # Parse provider:model
        provider, model = llm_model.split(":", 1)
        llm_client = LLMProviderFactory.get_provider(provider, settings)
        
        # Generate outline
        prompt = f"""Create a detailed outline for a {state['document_type']} about: {state['topic']}

Target audience: {state['target_audience']}
Target length: {state['length_target']} words

Generate a structured outline with:
1. Title
2. Introduction (key hook/thesis)
3. Main sections (3-5 sections with key points for each)
4. Conclusion (summary/CTA)

Format as JSON: {{"title": "...", "sections": [{{"name": "...", "key_points": [...]}}]}}"""
        
        response = llm_client.generate(prompt, model=model, temperature=0.7)
        
        # Parse outline (handle both JSON and text responses)
        import json
        try:
            outline_data = json.loads(response)
            state["outline"] = outline_data.get("sections", [])
        except json.JSONDecodeError:
            # Fallback: parse text outline
            state["outline"] = parse_text_outline(response)
        
        state["outline_revision_count"] = 0
        state["outline_approved"] = True  # Phase 1: auto-approve
        
        logger.info(f"Generated outline with {len(state['outline'])} sections")
        return state
```

**B. Expand Section Node**
```python
def expand_section_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Expand current section from outline."""
    from modules.cascading_config import CascadingConfigManager
    from modules.providers.factory import LLMProviderFactory
    from modules.database import get_session
    
    if state["current_section_index"] >= len(state["outline"]):
        # All sections expanded
        return state
    
    with get_session() as db:
        config_manager = CascadingConfigManager()
        settings = config_manager.get_all_settings_for_ecosystem(state["ecosystem_id"])
        
        llm_model = settings.get("capability_models", {}).get("text_generation")
        provider, model = llm_model.split(":", 1)
        llm_client = LLMProviderFactory.get_provider(provider, settings)
        
        # Get current section
        section = state["outline"][state["current_section_index"]]
        section_name = section["name"]
        key_points = section.get("key_points", [])
        
        # Calculate target words for this section
        total_sections = len(state["outline"])
        words_per_section = state["length_target"] // total_sections
        
        prompt = f"""Write the "{section_name}" section for a {state['document_type']} about: {state['topic']}

Target audience: {state['target_audience']}
Target length: {words_per_section} words

Key points to cover:
{chr(10).join(f"- {point}" for point in key_points)}

Previously written sections:
{chr(10).join(f"{name}: {content[:100]}..." for name, content in state["sections"].items())}

Write engaging, informative content. Use clear headings and structure."""
        
        response = llm_client.generate(prompt, model=model, temperature=0.8)
        
        # Save section content
        state["sections"][section_name] = response
        state["sections_completed"].append(section_name)
        state["current_section_index"] += 1
        
        logger.info(f"Expanded section {state['current_section_index']}/{len(state['outline'])}: {section_name}")
        return state
```

**C. Polish Draft Node**
```python
def polish_draft_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Polish and refine the complete draft."""
    from modules.cascading_config import CascadingConfigManager
    from modules.providers.factory import LLMProviderFactory
    from modules.database import get_session
    
    # Assemble draft from sections
    if not state.get("draft"):
        sections_text = "\n\n".join(
            f"## {name}\n\n{content}" 
            for name, content in state["sections"].items()
        )
        state["draft"] = f"# {state['topic']}\n\n{sections_text}"
    
    with get_session() as db:
        config_manager = CascadingConfigManager()
        settings = config_manager.get_all_settings_for_ecosystem(state["ecosystem_id"])
        
        llm_model = settings.get("capability_models", {}).get("text_generation")
        provider, model = llm_model.split(":", 1)
        llm_client = LLMProviderFactory.get_provider(provider, settings)
        
        prompt = f"""Review and polish this {state['document_type']}:

{state['draft']}

Target audience: {state['target_audience']}
Target length: {state['length_target']} words
Current length: {len(state['draft'].split())} words

Tasks:
1. Ensure smooth transitions between sections
2. Check for consistency in tone and style
3. Fix any grammatical issues
4. Ensure length target is met (adjust if needed)
5. Add engaging introduction and strong conclusion

Return the polished version in markdown format."""
        
        response = llm_client.generate(prompt, model=model, temperature=0.5)
        
        state["draft"] = response
        state["word_count"] = len(response.split())
        
        logger.info(f"Polished draft: {state['word_count']} words")
        return state
```

**D. Quality Check Node**
```python
def quality_check_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Perform quality checks on the draft."""
    
    # Basic quality metrics
    word_count = len(state["draft"].split())
    target = state["length_target"]
    
    issues = []
    
    # Length check (within 20% of target)
    if abs(word_count - target) > target * 0.2:
        issues.append(f"Length mismatch: {word_count} words vs {target} target")
    
    # Structure check
    if not state["draft"].startswith("#"):
        issues.append("Missing title heading")
    
    if state["draft"].count("##") < 3:
        issues.append("Insufficient section structure (< 3 sections)")
    
    # Readability check (basic)
    sentences = state["draft"].count(".") + state["draft"].count("!") + state["draft"].count("?")
    if sentences == 0:
        issues.append("No sentences detected")
    else:
        avg_words_per_sentence = word_count / sentences
        if avg_words_per_sentence > 30:
            issues.append("Sentences too long (avg > 30 words)")
    
    # Calculate quality score
    score = 100
    score -= len(issues) * 15  # Deduct 15 points per issue
    score = max(0, min(100, score))
    
    state["quality_score"] = score
    state["quality_issues"] = issues
    
    logger.info(f"Quality check: score={score}, issues={len(issues)}")
    return state
```

**E. Save and Vectorize Node** ⭐ **CRITICAL INTEGRATION POINT**
```python
async def save_and_vectorize_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Save document to storage and trigger vectorization."""
    from modules.services.file_storage_service import FileStorageService
    from modules.services.rag_task_service import RAGTaskService
    from modules.models import EcosystemVectorCollection, Agent
    from modules.database import get_session
    from datetime import datetime
    import io
    
    try:
        with get_session() as db:
            # 1. Get or create agent-specific vector collection
            collection = db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.agent_id == state["agent_id"],
                EcosystemVectorCollection.is_agent_specific == True,
                EcosystemVectorCollection.ecosystem_id == state["ecosystem_id"]
            ).first()
            
            if not collection:
                # Create agent-specific collection
                agent = db.query(Agent).filter(Agent.id == state["agent_id"]).first()
                if not agent:
                    state["error"] = f"Agent {state['agent_id']} not found"
                    return state
                
                collection_name = f"{agent.name.lower().replace(' ', '_')}_authored_documents"
                
                collection = EcosystemVectorCollection(
                    ecosystem_id=state["ecosystem_id"],
                    collection_name=collection_name,
                    description=f"Documents authored by {agent.name}",
                    agent_id=state["agent_id"],
                    is_agent_specific=True,
                    settings={
                        "auto_vectorize": True,
                        "chunk_strategy": "semantic",
                        "purpose": "agent_knowledge_base"
                    }
                )
                db.add(collection)
                db.commit()
                db.refresh(collection)
                
                logger.info(f"Created agent collection: {collection_name} (ID: {collection.id})")
            
            state["vector_collection_id"] = collection.id
            
            # 2. Save to storage
            storage_service = FileStorageService(db, state["ecosystem_id"])
            
            # Convert document to bytes
            content_bytes = state["draft"].encode('utf-8')
            content_io = io.BytesIO(content_bytes)
            
            # Generate filename
            timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            filename = f"{state['document_type']}_{state['topic'][:30].replace(' ', '_')}_{timestamp}.md"
            
            # Upload file
            upload_result = await storage_service.upload_file(
                file_obj=content_io,
                filename=filename,
                content_type="text/markdown",
                agent_id=state["agent_id"],
                kind="agent_authored_document",
                file_metadata={
                    "document_type": state["document_type"],
                    "topic": state["topic"],
                    "target_audience": state["target_audience"],
                    "word_count": state["word_count"],
                    "quality_score": state["quality_score"],
                    "created_by": "agent",
                    "workflow": "document_authoring",
                    "collection_id": collection.id
                }
            )
            
            if not upload_result.get("success"):
                state["error"] = f"File upload failed: {upload_result.get('error', 'Unknown error')}"
                return state
            
            file_record = upload_result["file_record"]
            state["file_id"] = file_record.id
            state["storage_location"] = file_record.canonical_key
            
            logger.info(f"File saved: {filename} (ID: {file_record.id})")
            
            # 3. Create RAG task for vectorization
            rag_service = RAGTaskService(db, state["ecosystem_id"])
            task = rag_service.create_document_processing_task(
                content_id=file_record.id,
                chunking_strategy="semantic",  # Best for documents
                created_by_agent_id=state["agent_id"],
                priority="normal"
            )
            
            logger.info(f"RAG task created: {task.task_id}")
            
            # Note: Vectorization happens asynchronously via scheduler
            # Document is immediately saved and accessible, vectorization follows
            
            return state
            
    except Exception as e:
        logger.error(f"Save and vectorize failed: {e}", exc_info=True)
        state["error"] = str(e)
        return state
```

---

#### 1.3 **Implement Routing Functions**

```python
def route_after_outline(state: DocumentAuthoringState) -> str:
    """Route after outline generation."""
    if state.get("error"):
        return "end"
    
    if state["outline_revision_count"] >= 3:
        # Force progress after 3 retries
        return "expand"
    
    if state.get("outline_approved"):
        return "expand"
    
    return "retry"

def route_after_expansion(state: DocumentAuthoringState) -> str:
    """Route after section expansion."""
    if state.get("error"):
        return "end"
    
    # Check if more sections to expand
    if state["current_section_index"] < len(state["outline"]):
        return "continue"  # Loop back to expand next section
    
    return "polish"

def route_after_quality(state: DocumentAuthoringState) -> str:
    """Route after quality check."""
    if state.get("error"):
        return "end"
    
    # Save if quality is acceptable or max revisions reached
    if state["quality_score"] >= 70 or state["revision_count"] >= 2:
        return "save"
    
    # Otherwise, revise
    state["revision_count"] += 1
    return "revise"
```

---

#### 1.4 **Create `author_document` LangChain Tool**
**File**: `modules/tools/document_authoring_tools.py`

```python
"""
Document Authoring Tools

Tools for agents to create complete, structured documents using
multi-step LangGraph workflows.
"""

from langchain.tools import tool
from typing import Optional
import logging
import asyncio

logger = logging.getLogger(__name__)


@tool
def author_document(
    document_type: str,
    topic: str,
    target_audience: str,
    length_target: int,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None
) -> str:
    """
    Create a complete, structured document using a multi-step authoring workflow.
    
    This tool orchestrates a LangGraph workflow that:
    1. Generates a detailed outline
    2. Expands each section iteratively
    3. Polishes and refines the complete draft
    4. Performs quality checks
    5. Saves to ecosystem storage (attributed to you)
    6. Vectorizes for future reference and search
    
    Args:
        document_type: Type of document to create
            - "blog_post" - Web article or blog post
            - "newsletter" - Email newsletter or update
            - "documentation" - Technical documentation
            - "report" - Business or analysis report
            - "proposal" - Business proposal or pitch
            - "article" - Long-form article
        topic: Main topic or title for the document
        target_audience: Who will read this (e.g., "developers", "business owners", "general public")
        length_target: Target word count (e.g., 500, 1000, 2000)
        agent_id: ID of agent creating the document (defaults to current agent)
        ecosystem_id: Ecosystem ID (defaults to current ecosystem)
    
    Returns:
        Confirmation message with:
        - Document file ID and storage location
        - Word count and quality score
        - Vector collection ID for future reference
    
    Example:
        # Agent writes a blog post
        result = author_document(
            document_type="blog_post",
            topic="The Future of AI Agents",
            target_audience="technology enthusiasts",
            length_target=1200
        )
        # Returns: "Document created successfully. File ID: 456, Location: eco/1/agent/7/..., 
        #           Word count: 1187, Quality score: 95, Vectorized in collection: 23"
    """
    try:
        from modules.workflows.document_authoring_workflow import (
            create_document_authoring_workflow,
            DocumentAuthoringState
        )
        from modules.database import get_session
        from modules.models import Agent
        
        # Validate document type
        valid_types = ["blog_post", "newsletter", "documentation", "report", "proposal", "article"]
        if document_type not in valid_types:
            return f"Error: Invalid document_type. Must be one of: {', '.join(valid_types)}"
        
        # Validate length
        if length_target < 100 or length_target > 10000:
            return "Error: length_target must be between 100 and 10,000 words"
        
        # Get agent context if not provided
        if agent_id is None or ecosystem_id is None:
            with get_session() as db:
                # Try to infer from context (implementation depends on how tool is called)
                # For now, require explicit agent_id and ecosystem_id
                if agent_id is None:
                    return "Error: agent_id is required"
                if ecosystem_id is None:
                    return "Error: ecosystem_id is required"
        
        # Validate agent exists
        with get_session() as db:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                return f"Error: Agent {agent_id} not found"
            if agent.ecosystem_id != ecosystem_id:
                return f"Error: Agent {agent_id} does not belong to ecosystem {ecosystem_id}"
        
        # Create initial state
        initial_state: DocumentAuthoringState = {
            "document_type": document_type,
            "topic": topic,
            "target_audience": target_audience,
            "length_target": length_target,
            "agent_id": agent_id,
            "ecosystem_id": ecosystem_id,
            "outline": None,
            "outline_approved": False,
            "outline_revision_count": 0,
            "sections": {},
            "current_section_index": 0,
            "sections_completed": [],
            "draft": "",
            "quality_score": 0,
            "quality_issues": [],
            "revision_count": 0,
            "final_document": "",
            "file_id": None,
            "vector_collection_id": None,
            "storage_location": None,
            "word_count": 0,
            "error": None,
            "retry_count": 0
        }
        
        # Create and compile workflow
        workflow = create_document_authoring_workflow()
        compiled_workflow = workflow.compile()
        
        logger.info(f"Starting document authoring workflow for agent {agent_id}: {document_type} about '{topic}'")
        
        # Execute workflow (synchronous for tool call)
        # Run async workflow in sync context
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            result = loop.run_until_complete(
                compiled_workflow.ainvoke(initial_state)
            )
        finally:
            loop.close()
        
        # Check for errors
        if result.get("error"):
            logger.error(f"Document authoring workflow failed: {result['error']}")
            return f"Error: Document authoring failed - {result['error']}"
        
        # Format success response
        response = (
            f"Document created successfully!\n"
            f"Type: {document_type}\n"
            f"Topic: {topic}\n"
            f"File ID: {result['file_id']}\n"
            f"Storage location: {result['storage_location']}\n"
            f"Word count: {result['word_count']}\n"
            f"Quality score: {result['quality_score']}/100\n"
            f"Vector collection: {result['vector_collection_id']}\n"
            f"Status: Saved to storage and queued for vectorization.\n"
            f"You can now search for this document using vector_search."
        )
        
        logger.info(f"Document authoring complete: file_id={result['file_id']}, word_count={result['word_count']}")
        
        return response
        
    except Exception as e:
        logger.error(f"Failed to author document: {e}", exc_info=True)
        return f"Error: Document authoring tool failed - {str(e)}"


@tool
def list_my_authored_documents(
    agent_id: Optional[int] = None,
    limit: int = 10
) -> str:
    """
    List documents you have previously authored.
    
    Args:
        agent_id: Your agent ID (defaults to current agent)
        limit: Maximum number of documents to return (default: 10)
    
    Returns:
        List of your authored documents with IDs, topics, and metadata
    """
    try:
        from modules.database import get_session
        from modules.models import FileRecord
        from sqlalchemy import and_
        
        if agent_id is None:
            return "Error: agent_id is required"
        
        with get_session() as db:
            # Query files created by this agent with kind='agent_authored_document'
            files = db.query(FileRecord).filter(
                and_(
                    FileRecord.agent_id == agent_id,
                    FileRecord.file_metadata['kind'].astext == 'agent_authored_document'
                )
            ).order_by(FileRecord.created_at.desc()).limit(limit).all()
            
            if not files:
                return "You haven't authored any documents yet."
            
            file_list = []
            for file_record in files:
                metadata = file_record.file_metadata or {}
                file_info = (
                    f"File #{file_record.id}: {metadata.get('topic', file_record.original_filename)}\n"
                    f"  Type: {metadata.get('document_type', 'unknown')}\n"
                    f"  Words: {metadata.get('word_count', 'N/A')}\n"
                    f"  Created: {file_record.created_at.strftime('%Y-%m-%d %H:%M')}\n"
                )
                file_list.append(file_info)
            
            return f"You have authored {len(files)} document(s):\n\n" + "\n".join(file_list)
    
    except Exception as e:
        logger.error(f"Failed to list authored documents: {e}")
        return f"Error: {str(e)}"
```

---

#### 1.5 **Register Tool in Database**
**File**: `imports/system/tools.yaml`

Add entry:
```yaml
- tool_id: author_document
  name: Document Authoring Workflow
  description: Create complete, structured documents (blog posts, newsletters, documentation, reports) using a multi-step AI workflow
  category: content_creation
  provider: system
  permission_level: standard
  ecosystem_restricted: false
  requires_permissions: []
  implemented: true
  implementation_module: modules.tools.document_authoring_tools
  implementation_function: author_document
  system_level_enabled: true
  ecosystem_level_enabled: true
  agent_level_enabled: true
  rate_limits:
    per_hour: 10
    per_day: 50
  async_support: false
  default_when_to_use_prompt: |
    Use this tool when the user asks you to write a complete, structured document:
    
    **Use for:**
    - Blog posts or articles
    - Email newsletters or updates
    - Technical documentation
    - Business reports or analyses
    - Proposals or pitches
    - Any multi-section written content
    
    **Don't use for:**
    - Short messages or chat responses (just write directly)
    - Code files (use code generation tools)
    - Simple outlines without full expansion
    
    This tool handles the full authoring process including:
    - Outline generation
    - Section-by-section expansion
    - Polishing and quality checks
    - Automatic storage and vectorization
    
    The document will be saved to storage, attributed to you, and vectorized
    so you can reference it later using vector_search.
  
  default_how_to_use_prompt: |
    Required parameters:
    - document_type: "blog_post", "newsletter", "documentation", "report", "proposal", or "article"
    - topic: Clear topic or title
    - target_audience: Who will read this (e.g., "developers", "executives")
    - length_target: Target word count (100-10,000)
    
    The workflow will:
    1. Generate an outline
    2. Expand each section
    3. Polish the draft
    4. Check quality
    5. Save and vectorize
    
    Returns file ID, storage location, and vector collection ID for future reference.
  
  default_system_prompt_addition: |
    You have access to a powerful document authoring workflow that can create complete,
    professional documents. Use it when users need full documents, not just outlines or drafts.

- tool_id: list_my_authored_documents
  name: List My Authored Documents
  description: List documents you have previously created using the authoring workflow
  category: content_creation
  provider: system
  permission_level: standard
  implemented: true
  implementation_module: modules.tools.document_authoring_tools
  implementation_function: list_my_authored_documents
  system_level_enabled: true
  ecosystem_level_enabled: true
  agent_level_enabled: true
  default_when_to_use_prompt: |
    Use this tool when you want to see what documents you've previously authored,
    or when the user asks "What have I written?" or "Show me my past work."
```

---

#### 1.6 **Database Migration (if needed)**

Check if `EcosystemVectorCollection` already has required columns:
- ✅ `agent_id` - Already exists
- ✅ `is_agent_specific` - Already exists

**No migration needed** for Phase 1.

---

#### 1.7 **Resource Management Integration**

Update `modules/resource_management/action_point_costs.py` (if exists) or add cost estimates:

```python
# Document authoring costs
DOCUMENT_AUTHORING_COSTS = {
    "generate_outline": 5,       # LLM call for outline
    "expand_section": 10,        # Per section expansion
    "polish_draft": 15,          # Full draft polish
    "quality_check": 2,          # Basic checks
    "save_and_vectorize": 5,     # Storage + RAG task creation
}

# Estimate total cost
def estimate_document_cost(section_count: int) -> int:
    return (
        DOCUMENT_AUTHORING_COSTS["generate_outline"] +
        DOCUMENT_AUTHORING_COSTS["expand_section"] * section_count +
        DOCUMENT_AUTHORING_COSTS["polish_draft"] +
        DOCUMENT_AUTHORING_COSTS["quality_check"] +
        DOCUMENT_AUTHORING_COSTS["save_and_vectorize"]
    )
```

Integrate quota checks in workflow nodes (check before LLM calls, deduct after).

---

#### 1.8 **Testing Strategy**

**Unit Tests**:
- `test_generate_outline_node()` - Mock LLM, verify outline structure
- `test_expand_section_node()` - Verify section expansion logic
- `test_polish_draft_node()` - Verify draft assembly and polish
- `test_quality_check_node()` - Test quality scoring logic
- `test_save_and_vectorize_node()` - Mock storage/RAG, verify integration
- `test_routing_functions()` - Verify conditional routing logic

**Integration Tests**:
- `test_full_workflow_execution()` - End-to-end workflow with mock LLM
- `test_workflow_with_real_llm()` - Use test LLM (gpt-4o-mini) for real generation
- `test_storage_integration()` - Verify file upload to local storage
- `test_rag_task_creation()` - Verify RAG task created correctly

**Manual Testing**:
1. Configure test agent with `author_document` tool enabled
2. Start conversation: "Write a blog post about X"
3. Verify workflow executes
4. Check file saved in storage
5. Check RAG task created in Tasks page
6. Verify vectorization completes
7. Search for document content using vector_search

---

### **Success Criteria**

✅ Workflow executes end-to-end without errors  
✅ Documents saved to storage with correct attribution  
✅ RAG tasks created and executed successfully  
✅ Agent-specific collections created automatically  
✅ Documents vectorized and searchable  
✅ Tool appears in agent's tool list  
✅ Quality checks enforce minimum standards  
✅ Error handling prevents infinite loops  

**Estimated Effort**: 2-3 weeks (120-180 hours)

---

## **Phase 2: Quality & Polish** (1-2 weeks)

### **Goal**: Improve document quality, add objective metrics, enhance error handling

### **Deliverables**

#### 2.1 **Document Quality Utilities**
**File**: `modules/workflows/document_utils.py`

```python
"""Utility functions for document quality assessment."""

def calculate_flesch_kincaid_score(text: str) -> float:
    """Calculate Flesch-Kincaid readability score."""
    import textstat
    return textstat.flesch_reading_ease(text)

def calculate_grade_level(text: str) -> float:
    """Calculate grade level (US education system)."""
    import textstat
    return textstat.flesch_kincaid_grade(text)

def check_document_structure(text: str, document_type: str) -> List[str]:
    """Validate document has expected structure."""
    issues = []
    
    # Check for title
    if not text.strip().startswith("#"):
        issues.append("Missing title (# heading)")
    
    # Check for sections
    section_count = text.count("##")
    if section_count < 2:
        issues.append(f"Insufficient sections ({section_count}), expect at least 2")
    
    # Document type specific checks
    if document_type == "blog_post":
        if "introduction" not in text.lower()[:500]:
            issues.append("Blog posts should start with clear introduction")
    
    if document_type == "report":
        if "summary" not in text.lower() and "conclusion" not in text.lower():
            issues.append("Reports should include summary or conclusion")
    
    return issues

def validate_markdown(text: str) -> List[str]:
    """Check for common markdown issues."""
    issues = []
    
    # Check for broken links
    import re
    links = re.findall(r'\[([^\]]+)\]\(([^\)]+)\)', text)
    for link_text, link_url in links:
        if not link_url.strip():
            issues.append(f"Empty link URL for '{link_text}'")
    
    # Check for malformed headings
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith("#") and not line.startswith("# "):
            if not line.startswith("##"):
                issues.append(f"Line {i+1}: Heading missing space after #")
    
    return issues

def estimate_reading_time(text: str, words_per_minute: int = 200) -> int:
    """Estimate reading time in minutes."""
    word_count = len(text.split())
    return max(1, word_count // words_per_minute)
```

**Update `quality_check_node` to use these utilities.**

---

#### 2.2 **Enhanced Error Handling**

Add retry logic for transient failures:
```python
def generate_outline_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Generate outline with retry logic."""
    max_retries = 3
    retry_count = state.get("retry_count", 0)
    
    try:
        # ... existing logic ...
        return state
    except Exception as e:
        logger.error(f"Outline generation failed (attempt {retry_count + 1}): {e}")
        
        if retry_count < max_retries:
            state["retry_count"] = retry_count + 1
            state["error"] = None  # Clear error to allow retry
            return state
        else:
            state["error"] = f"Failed after {max_retries} retries: {str(e)}"
            return state
```

---

#### 2.3 **Logging & Observability**

Add structured logging for workflow execution:
```python
import structlog

logger = structlog.get_logger(__name__)

def generate_outline_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    logger.info(
        "generate_outline_start",
        agent_id=state["agent_id"],
        document_type=state["document_type"],
        topic=state["topic"]
    )
    
    # ... execution ...
    
    logger.info(
        "generate_outline_complete",
        section_count=len(state["outline"]),
        revision_count=state["outline_revision_count"]
    )
    
    return state
```

---

#### 2.4 **Progress Tracking**

Add progress metadata to state for UI monitoring:
```python
class DocumentAuthoringState(TypedDict):
    # ... existing fields ...
    progress_percentage: int
    current_step: str  # "outline", "expansion", "polish", "quality", "save"
    step_details: str

# Update in each node
state["progress_percentage"] = 20
state["current_step"] = "expansion"
state["step_details"] = f"Expanding section 2 of 5"
```

---

### **Success Criteria**

✅ Readability scores calculated for all documents  
✅ Grade level appropriate for target audience  
✅ Markdown validation catches formatting issues  
✅ Retry logic handles transient LLM failures  
✅ Structured logging enables debugging  
✅ Progress tracking visible in logs  

**Estimated Effort**: 1-2 weeks (40-80 hours)

---

## **Phase 3: Frontend UI & Monitoring** (2-3 weeks)

### **Goal**: Build UI for workflow visibility, monitoring, and control

### **Deliverables**

#### 3.1 **Document Workflow Monitor Component**
**File**: `frontend/src/components/workflows/DocumentWorkflowMonitor.tsx`

```tsx
interface DocumentWorkflowMonitorProps {
  executionId: string;
  onComplete?: (result: any) => void;
}

export function DocumentWorkflowMonitor({ executionId, onComplete }: DocumentWorkflowMonitorProps) {
  const [progress, setProgress] = useState(0);
  const [currentStep, setCurrentStep] = useState("");
  const [preview, setPreview] = useState("");
  
  // WebSocket or polling for progress updates
  
  return (
    <Card>
      <CardHeader>
        <Typography variant="h6">Document Authoring in Progress</Typography>
      </CardHeader>
      <CardContent>
        <LinearProgress variant="determinate" value={progress} />
        <Typography variant="body2" sx={{ mt: 2 }}>
          {currentStep}
        </Typography>
        
        {/* Section-by-section preview */}
        {preview && (
          <Paper sx={{ p: 2, mt: 2, maxHeight: 400, overflow: 'auto' }}>
            <ReactMarkdown>{preview}</ReactMarkdown>
          </Paper>
        )}
        
        {/* Control buttons */}
        <Box sx={{ mt: 2, display: 'flex', gap: 1 }}>
          <Button variant="outlined" onClick={handlePause}>Pause</Button>
          <Button variant="outlined" color="error" onClick={handleCancel}>Cancel</Button>
        </Box>
      </CardContent>
    </Card>
  );
}
```

---

#### 3.2 **Authored Documents Gallery**
**File**: `frontend/src/pages/AuthoredDocumentsPage.tsx`

Display agent's authored documents with:
- Grid view with document cards
- Preview modal
- Download/export options
- Re-vectorize button
- Delete with confirmation

---

#### 3.3 **API Endpoints for Progress**
**File**: `modules/api/workflows.py`

Add endpoints:
```python
@router.get("/executions/{execution_id}/progress")
async def get_workflow_progress(
    execution_id: str,
    db: Session = Depends(get_db)
):
    """Get real-time workflow execution progress."""
    # Query WorkflowExecution and WorkflowNodeExecution
    # Return progress percentage, current step, preview
    pass
```

---

### **Success Criteria**

✅ Real-time progress display in UI  
✅ Section-by-section preview as workflow executes  
✅ Pause/cancel controls functional  
✅ Authored documents gallery displays correctly  
✅ Download/export works for all document types  

**Estimated Effort**: 2-3 weeks (80-120 hours)

---

## **Phase 4: Domain-Specific Templates** (2-3 weeks)

### **Goal**: Create optimized workflows for specific document types

### **Deliverables**

#### 4.1 **Blog Post Workflow**
- SEO optimization (meta description, keywords)
- Engaging hooks and CTAs
- Social media snippet generation
- Image placeholder suggestions

#### 4.2 **Newsletter Workflow**
- Subject line variants (A/B testing)
- Personalization tokens
- Link validation
- Unsubscribe footer

#### 4.3 **Technical Documentation Workflow**
- Code snippet extraction
- API reference generation
- Step-by-step instructions
- Troubleshooting section

#### 4.4 **Research Report Workflow**
- Executive summary generation
- Methodology section
- Data table formatting
- Citation management

---

### **Implementation Pattern**

Create workflow variants:
```python
def create_blog_post_workflow() -> StateGraph:
    """Blog-specific workflow with SEO optimization."""
    graph = create_document_authoring_workflow()
    
    # Add blog-specific nodes
    graph.add_node("seo_optimization", seo_optimization_node)
    graph.add_node("generate_social_snippets", social_snippets_node)
    
    # Modify routing
    graph.add_edge("quality_check", "seo_optimization")
    graph.add_edge("seo_optimization", "generate_social_snippets")
    graph.add_edge("generate_social_snippets", "save_and_vectorize")
    
    return graph
```

Add to tool:
```python
@tool
def author_blog_post(topic: str, keywords: List[str], ...):
    """Specialized blog post authoring with SEO optimization."""
    # Use blog-specific workflow
    pass
```

---

### **Success Criteria**

✅ Blog posts include SEO metadata  
✅ Newsletters have valid subject lines and links  
✅ Technical docs include code examples  
✅ Reports have proper structure and citations  
✅ Each template reduces manual editing by 50%+  

**Estimated Effort**: 2-3 weeks (80-120 hours)

---

## **Phase 5: Advanced Features** (3-4 weeks)

### **Goal**: Add collaborative editing, version control, and advanced integrations

### **Deliverables**

#### 5.1 **Collaborative Editing**
- Multi-agent document co-authoring
- Section assignment (agent A writes intro, agent B writes conclusion)
- Review and approval workflows

#### 5.2 **Version Control**
- Save document revisions
- Diff view between versions
- Rollback to previous version
- Branch and merge for major rewrites

#### 5.3 **External Integrations**
- Export to Google Docs
- Publish to WordPress/Ghost
- Push to GitHub (for documentation)
- Send via email (for newsletters)

#### 5.4 **Advanced Quality Gates**
- Plagiarism detection (via API)
- Fact-checking (web search + verification)
- Tone analysis (formal vs casual)
- Brand voice consistency

---

### **Success Criteria**

✅ Multiple agents can co-author documents  
✅ Version history preserved and browsable  
✅ Export to at least 2 external platforms  
✅ Plagiarism detection flags copied content  
✅ Fact-checking catches obvious errors  

**Estimated Effort**: 3-4 weeks (120-160 hours)

---

## Risk Assessment & Mitigation

### **High Risks**

#### 1. **LLM Generation Quality**
**Risk**: Generated documents are low-quality, repetitive, or off-topic.  
**Mitigation**:
- Use temperature=0.7-0.8 for outline, 0.5 for polish
- Implement quality gates (score < 70 triggers revision)
- Allow configuration of generation parameters per ecosystem
- Add human-in-the-loop review option

#### 2. **Storage/RAG Integration Failures**
**Risk**: File saves but RAG task fails, leaving document unsearchable.  
**Mitigation**:
- Wrap save_and_vectorize in comprehensive try-except
- Set document status to "pending_vectorization"
- Create retry mechanism for failed RAG tasks
- Monitor RAG task failures and alert

#### 3. **Resource Exhaustion (Action Points)**
**Risk**: Long documents exhaust agent's action point quota mid-workflow.  
**Mitigation**:
- Check quota before starting workflow
- Estimate cost based on section count
- Implement "low quota mode" (shorter sections, fewer revisions)
- Allow quota top-up mid-workflow

#### 4. **Performance (Workflow Duration)**
**Risk**: Full workflow takes 5-10 minutes, poor UX.  
**Mitigation**:
- Stream progress updates to frontend
- Show section-by-section preview as generated
- Implement "fast mode" (skip polish, lower quality threshold)
- Cache outline templates for common document types

---

### **Medium Risks**

#### 5. **Tool Discovery (Agents Don't Use It)**
**Risk**: Agents don't know when to use `author_document` tool.  
**Mitigation**:
- Comprehensive `when_to_use_prompt` in tool config
- Add examples to system prompt
- Monitor tool usage analytics
- A/B test different prompt phrasings

#### 6. **Multi-Tenancy Complexity**
**Risk**: Agent-specific collections get crossed, wrong ecosystem attribution.  
**Mitigation**:
- Always filter by ecosystem_id in queries
- Use database constraints (FK, unique indexes)
- Add integration tests for cross-ecosystem isolation
- Audit logs for collection access

---

## Dependencies & Prerequisites

### **External Libraries**

Add to `requirements.txt`:
```
textstat>=0.7.3  # Readability scoring
markdown>=3.5    # Markdown parsing/validation
```

### **Configuration Requirements**

Each ecosystem must have:
- ✅ Text generation model configured (`capability_models.text_generation`)
- ✅ Embedding model configured (`capability_models.embedding`)
- ✅ Vector provider configured (ChromaDB, Pinecone, etc.)
- ✅ Storage provider configured (local, S3, Azure, etc.)

### **Database Prerequisites**

Verify schema:
```sql
-- EcosystemVectorCollection must have:
ALTER TABLE ecosystem_vector_collections 
  ADD COLUMN IF NOT EXISTS agent_id INTEGER REFERENCES agents(id),
  ADD COLUMN IF NOT EXISTS is_agent_specific BOOLEAN DEFAULT FALSE;

-- FileRecord must support metadata
ALTER TABLE file_records
  ADD COLUMN IF NOT EXISTS file_metadata JSONB;
```

---

## Testing Strategy (All Phases)

### **Unit Tests** (150+ tests)
- All workflow nodes
- All routing functions
- Utility functions (readability, validation)
- Error handling paths

### **Integration Tests** (50+ tests)
- Full workflow execution with mock LLM
- Storage service integration
- RAG task service integration
- Tool registration and discovery

### **End-to-End Tests** (20+ tests)
- Agent invokes tool via conversation
- Document saves to storage
- RAG task executes
- Document vectorizes
- Vector search finds document

### **Performance Tests**
- Workflow execution time (target: < 3 minutes for 1000-word doc)
- Storage upload time
- Vectorization time
- Concurrent workflow executions (10+ agents simultaneously)

### **Manual QA Checklist**
- [ ] Configure test ecosystem with all required models
- [ ] Enable `author_document` tool for test agent
- [ ] Start conversation: "Write a 500-word blog post about AI agents"
- [ ] Verify workflow executes without errors
- [ ] Check file appears in storage provider
- [ ] Check RAG task created in `/tasks` page
- [ ] Wait for vectorization to complete
- [ ] Search for document content: "What did I write about AI agents?"
- [ ] Verify search returns the authored document
- [ ] Test with different document types (newsletter, report, etc.)
- [ ] Test error cases (no embedding model, storage failure, etc.)

---

## Rollout Plan

### **Week 1-3: Phase 1 (Foundation)**
- Implement core workflow and nodes
- Create `author_document` tool
- Register in tool system
- Unit and integration tests

### **Week 4-5: Phase 2 (Quality)**
- Add quality utilities
- Enhance error handling
- Structured logging

### **Week 6-8: Phase 3 (Frontend)**
- Build monitoring UI
- Create authored documents gallery
- API endpoints for progress

### **Week 9-11: Phase 4 (Templates)**
- Blog post workflow
- Newsletter workflow
- Documentation workflow
- Report workflow

### **Week 12-15: Phase 5 (Advanced)**
- Collaborative editing
- Version control
- External integrations
- Advanced quality gates

### **Week 16: Production Hardening**
- Performance optimization
- Monitoring and alerting
- Documentation
- User training materials

---

## Success Metrics

### **Adoption Metrics**
- Tool usage rate: >20% of agents use `author_document` within 30 days
- Document creation rate: >100 documents/month across all ecosystems
- Average quality score: >80/100

### **Quality Metrics**
- Document vectorization success rate: >95%
- RAG task failure rate: <5%
- User satisfaction (if manual edits needed): <30 minutes per document

### **Performance Metrics**
- Workflow execution time: <3 minutes for 1000-word documents
- Storage upload time: <5 seconds
- Vectorization completion: <2 minutes

### **Business Metrics**
- Time saved vs manual writing: >50%
- Agent knowledge base growth: +500 documents/quarter
- Cross-agent knowledge sharing: >10% of documents referenced by other agents

---

## Documentation Requirements

### **Developer Documentation**
- [ ] Workflow architecture diagram
- [ ] Node implementation guide
- [ ] State schema reference
- [ ] Routing logic flowchart
- [ ] Tool integration guide

### **User Documentation**
- [ ] Agent guide: "How to author documents"
- [ ] Best practices for prompt engineering
- [ ] Document type selection guide
- [ ] Troubleshooting common issues

### **Admin Documentation**
- [ ] Ecosystem configuration requirements
- [ ] Monitoring and alerting setup
- [ ] Performance tuning guide
- [ ] Debugging workflow failures

---

## Changelog Integration

After each phase, update `docs/project-management/version-control/CHANGELOG.md`:

### **Phase 1 Completion** → Version 0.28.0
```markdown
## [0.28.0] - 2025-11-XX

### Added
- Document authoring workflow system with LangGraph
- `author_document` tool for agents to create complete documents
- Automatic storage and vectorization of authored documents
- Agent-specific vector collections for knowledge bases
- Quality check system with readability scoring

### Changed
- Enhanced RAGTaskService to support agent-attributed documents
- Updated FileStorageService metadata schema

### Files
+ modules/workflows/document_authoring_workflow.py
+ modules/tools/document_authoring_tools.py
+ modules/workflows/document_utils.py
~ modules/services/rag_task_service.py
~ imports/system/tools.yaml
```

---

## Appendix A: Example Workflow Execution

**User**: "Write a 1000-word blog post about the future of AI agents for technology enthusiasts."

**Agent**: *Invokes `author_document` tool*

**Workflow Execution**:

1. **Generate Outline** (20 seconds)
   - LLM generates 5-section outline
   - Sections: Intro, Current State, Emerging Trends, Challenges, Conclusion

2. **Expand Sections** (2 minutes)
   - Section 1: Introduction (200 words)
   - Section 2: Current State (220 words)
   - Section 3: Emerging Trends (250 words)
   - Section 4: Challenges (180 words)
   - Section 5: Conclusion (150 words)

3. **Polish Draft** (30 seconds)
   - LLM refines transitions
   - Fixes grammar
   - Ensures consistent tone

4. **Quality Check** (5 seconds)
   - Word count: 1000 words ✅
   - Readability: Grade 10 ✅
   - Structure: 5 sections ✅
   - Quality score: 92/100 ✅

5. **Save and Vectorize** (10 seconds)
   - Creates collection: `technical_writer_authored_documents`
   - Uploads to S3: `eco/1/agent/7/2025/10/21/blog_post_1729532847.md`
   - Creates RAG task: `TASK-abc123`
   - Returns file_id: 456

**Agent Response**: "Document created successfully! File ID: 456, Word count: 1000, Quality score: 92/100. The document has been saved and is being vectorized. You can search for it in a few minutes."

**Background**: Scheduler picks up RAG task, chunks document (15 chunks), generates embeddings, stores in agent's collection.

**Later**: Agent can reference: *"In my previous blog post about AI agents, I discussed..."* (via vector_search on own collection)

---

## Appendix B: Key Integration Points Reference

| System | Integration Point | How Document Workflow Uses It |
|--------|------------------|-------------------------------|
| **LangGraph** | `StateGraph`, `add_node()`, `add_conditional_edges()` | Core workflow orchestration |
| **Cascading Config** | `CascadingConfigManager.get_all_settings_for_ecosystem()` | Get LLM model, embedding model |
| **LLM Providers** | `LLMProviderFactory.get_provider()` | Generate outline, sections, polish |
| **File Storage** | `FileStorageService.upload_file()` | Save final document to storage |
| **RAG Tasks** | `RAGTaskService.create_document_processing_task()` | Trigger background vectorization |
| **Scheduler** | `_execute_rag_document_processing()` | Execute vectorization task |
| **Vector Collections** | `EcosystemVectorCollection` (agent_id, is_agent_specific) | Store in agent-specific collection |
| **Tool Registry** | `ToolRegistry`, `AgentToolConfig` | Register and discover tool |
| **YAML Seeding** | `imports/system/tools.yaml` | Seed tool configuration |
| **Resource Management** | `QuotaManager` | Deduct action points for generation |

---

## Conclusion

This roadmap provides a comprehensive, phased approach to building document authoring workflows. It accounts for:

✅ All existing system components (no hallucination)  
✅ Multi-tenancy and cascading configuration  
✅ Storage provider abstraction  
✅ RAG task integration  
✅ Agent attribution and knowledge bases  
✅ Tool discovery and registration  
✅ Resource management  
✅ Error handling and retry logic  
✅ Frontend visibility and monitoring  
✅ Testing and validation  
✅ Documentation and rollout  

**Total Estimated Effort**: 16 weeks (640 hours) for all phases.

**Minimum Viable Product (Phase 1 only)**: 3 weeks (120 hours).

This is a **key piece of functionality** that transforms agents from conversationalists into knowledge creators, building their own reference libraries over time. 🚀

