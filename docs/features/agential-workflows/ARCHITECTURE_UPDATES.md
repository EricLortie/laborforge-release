# Agential Workflows: Architecture Updates & Corrections

**Version**: 1.1.0  
**Date**: October 18, 2025  
**Status**: Critical Updates to Implementation Plan

---

## Overview

This document outlines three critical architectural corrections to the Agential Workflows roadmap:

1. **Task-Conversation Linkage**: Enable callback and analytics by linking tasks to originating conversations
2. **File Storage Provider Integration**: Use existing `FileStorageService` provider pattern (not hardcoded paths)
3. **Email Provider Pattern**: Create email provider system matching LLM/storage architecture

---

## 1. Task-Conversation Linkage

### **Problem**

Current Task model doesn't track which conversation originated the task. This prevents:
- Callbacks to originating conversation
- Analytics on conversation → task → outcome flows
- User notifications about task completion
- Context retention for cascading workflows

### **Solution**

Add `source_conversation_id` to Task model and update agential tools.

#### **Database Schema Changes**

```python
# modules/models.py - Task model

class Task(Base):
    __tablename__ = "tasks"
    
    # ... existing fields ...
    
    # NEW: Track originating conversation
    source_conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True, index=True)
    
    # NEW: Relationships
    source_conversation = relationship("Conversation", foreign_keys=[source_conversation_id])
```

#### **Migration**

```python
# alembic/versions/XXXX_add_source_conversation_to_tasks.py

def upgrade():
    op.add_column('tasks', sa.Column('source_conversation_id', sa.Integer(), nullable=True))
    op.create_index(
        'idx_tasks_source_conversation', 
        'tasks', 
        ['source_conversation_id']
    )
    op.create_foreign_key(
        'fk_tasks_source_conversation',
        'tasks', 'conversations',
        ['source_conversation_id'], ['id'],
        ondelete='SET NULL'
    )

def downgrade():
    op.drop_constraint('fk_tasks_source_conversation', 'tasks')
    op.drop_index('idx_tasks_source_conversation', 'tasks')
    op.drop_column('tasks', 'source_conversation_id')
```

#### **Updated Tool Signature: `create_agent_task`**

```python
@tool
def create_agent_task(
    agent_slug: str,
    task_description: str,
    task_message: str,
    priority: Literal["low", "normal", "high", "critical"] = "normal",
    execute_after_seconds: int = 0,
    ecosystem_id: Optional[int] = None,
    metadata: Optional[Dict[str, Any]] = None,
    source_conversation_id: Optional[int] = None  # NEW PARAMETER
) -> Dict[str, Any]:
    """
    Create a task that will trigger an agent conversation.
    
    Args:
        ... (existing parameters)
        source_conversation_id: ID of conversation that originated this task (for callbacks/analytics)
    
    Returns:
        Dict with task details including source_conversation_id
    """
    # ... existing code ...
    
    task = Task(
        # ... existing fields ...
        source_conversation_id=source_conversation_id,  # Link to originating conversation
        metadata={
            **metadata,
            "created_by_conversation": source_conversation_id,
            "callback_enabled": source_conversation_id is not None
        }
    )
    
    # ... rest of implementation ...
```

#### **Conversation Analysis Hook Update**

```python
# modules/conversations/graph_executor.py

async def _trigger_conversation_analysis_workflow(self, conversation: Conversation):
    """Trigger analysis with conversation linkage"""
    
    # ... existing code ...
    
    analysis_task = Task(
        # ... existing fields ...
        source_conversation_id=conversation.id,  # NEW: Link back to conversation
        input_data={
            "agent_id": summarizer.id,
            "conversation_id": conversation.id,
            "source_conversation_id": conversation.id,  # Pass to agent
            "message": f"Analyze conversation #{conversation.id}..."
        }
    )
```

#### **Analytics Queries Enabled**

```sql
-- Find all tasks originated by a conversation
SELECT t.* FROM tasks t
WHERE t.source_conversation_id = :conversation_id
ORDER BY t.created_at;

-- Conversation → Task → Outcome flow
SELECT 
    c.id as conversation_id,
    c.title,
    c.created_at as conversation_start,
    t.task_id,
    t.description as task_description,
    t.status as task_status,
    t.created_at as task_created,
    t.updated_at as task_completed,
    EXTRACT(EPOCH FROM (t.updated_at - t.created_at)) as task_duration_seconds
FROM conversations c
LEFT JOIN tasks t ON t.source_conversation_id = c.id
WHERE c.ecosystem_id = :ecosystem_id
    AND c.created_at >= NOW() - INTERVAL '7 days'
ORDER BY c.created_at DESC;

-- Escalation funnel
SELECT 
    COUNT(DISTINCT c.id) as total_conversations,
    COUNT(DISTINCT CASE WHEN t.task_category = 'analytics' THEN c.id END) as analyzed_conversations,
    COUNT(DISTINCT CASE WHEN t.description LIKE '%escalation%' THEN c.id END) as escalated_conversations
FROM conversations c
LEFT JOIN tasks t ON t.source_conversation_id = c.id
WHERE c.created_at >= NOW() - INTERVAL '30 days';
```

#### **Callback Mechanism** (Future Enhancement)

```python
# modules/scheduler/__init__.py - After task execution

async def _execute_agent_task(self, task: Task, db: Session) -> Dict[str, Any]:
    """Execute agent task with optional callback"""
    
    # ... existing execution code ...
    
    # NEW: If task has source conversation, create callback message
    if task.source_conversation_id and task.status == "completed":
        source_conversation = db.query(Conversation).get(task.source_conversation_id)
        if source_conversation and source_conversation.status == "active":
            
            # Create callback message
            callback_message = Message(
                conversation_id=task.source_conversation_id,
                sender="system",
                role="assistant",
                content=f"✅ Task completed: {task.description}\n\nResult: {task.result[:500]}...",
                message_metadata={
                    "task_id": task.task_id,
                    "task_callback": True,
                    "task_status": task.status
                }
            )
            db.add(callback_message)
            db.commit()
            
            logger.info(f"Created callback message in conversation {source_conversation.id} for task {task.task_id}")
```

---

## 2. File Storage Provider Integration

### **Problem**

Original documentation suggested hardcoding file writes to `data/uploads/`. This is incorrect - LaborForge already has a **complete file storage provider system** matching the LLM/vector store architecture.

### **Existing Architecture** (Discovered)

#### **Provider Pattern** ✅ Already Exists

**Base Interface**: `modules/storage/base.py`
```python
class BaseStorageProvider(ABC):
    @abstractmethod
    async def upload_file(self, file_data: BinaryIO, key: str, ...) -> UploadResult
    
    @abstractmethod
    async def download_file(self, key: str) -> Optional[BinaryIO]
    
    @abstractmethod
    async def list_files(self, prefix: str = "", limit: int = 1000) -> List[StorageObjectRef]
    # ... etc
```

**Provider Factory**: `modules/storage/factory.py`
```python
class StorageProviderFactory:
    _providers = {
        "local": LocalStorageProvider,
        "minio": MinIOStorageProvider,
        "aws_s3": AWSS3StorageProvider,
        "azure_blob": AzureBlobStorageProvider,
        "google_cloud": GoogleCloudStorageProvider,
        "cloudflare_r2": CloudflareR2StorageProvider
    }
    
    @classmethod
    def get_provider(cls, name: str, config: dict) -> BaseStorageProvider:
        # Returns configured provider instance
```

**Unified Service**: `modules/services/file_storage_service.py`
```python
class FileStorageService:
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
    
    async def upload_file(self, file_data: BinaryIO, filename: str, ...) -> FileRecord:
        # Uses ecosystem's default storage provider
        # Creates FileRecord in database
        # Handles caching, versioning, etc.
```

**Database Model**: `modules/models.py`
```python
class FileStorageProvider(Base):
    __tablename__ = "file_storage_providers"
    
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))
    provider_name = Column(String)  # "local", "aws_s3", etc.
    provider_config = Column(JSON)  # Configuration for provider
    is_default = Column(Boolean)
    is_active = Column(Boolean)

class FileRecord(Base):
    __tablename__ = "file_records"
    
    file_id = Column(String, unique=True)
    ecosystem_id = Column(Integer)
    storage_provider_id = Column(Integer, ForeignKey("file_storage_providers.id"))
    canonical_key = Column(String)  # Provider-specific storage key
    filename = Column(String)
    file_size = Column(BigInteger)
    content_type = Column(String)
    metadata = Column(JSON)
```

### **Corrected Implementation: `create_document_file`**

**WRONG** ❌ (Original documentation):
```python
@tool
def create_document_file(...):
    # Hardcoded path - DON'T DO THIS
    full_path = f"data/uploads/ecosystem_{id}/{category}/{date}/{filename}"
    with open(full_path, 'w') as f:
        f.write(content)
```

**CORRECT** ✅ (Use existing provider system):
```python
@tool
async def create_document_file(
    filename: str,
    content: str,
    category: Literal["reports", "analysis", "logs", "summaries", "other"] = "reports",
    format: Literal["markdown", "text", "json", "html"] = "markdown",
    metadata: Optional[Dict[str, Any]] = None,
    ecosystem_id: Optional[int] = None,
    vectorize: bool = False
) -> Dict[str, Any]:
    """
    Create document file using ecosystem's configured storage provider.
    
    This tool integrates with the existing FileStorageService and respects
    the ecosystem's storage provider configuration (local, S3, MinIO, etc.).
    """
    from modules.services.file_storage_service import FileStorageService
    from modules.database import SessionLocal
    import io
    
    # Get calling agent context
    agent_id = get_calling_agent_id()
    calling_ecosystem_id = ecosystem_id or get_calling_ecosystem_id()
    
    # Pre-check quota (2 action points for file operations)
    quota_check = await check_action_allowed(agent_id, "tool_call", estimated_cost=2)
    if not quota_check.allowed:
        return {"error": "insufficient_quota", "reason": quota_check.reason}
    
    db = SessionLocal()
    try:
        # Initialize FileStorageService for ecosystem
        storage_service = FileStorageService(db, calling_ecosystem_id)
        
        # Ensure filename has correct extension
        if not filename.endswith(f".{format}"):
            filename = f"{filename}.{format}"
        
        # Add category and timestamp to key generation
        from datetime import datetime
        date_prefix = datetime.now().strftime("%Y-%m-%d")
        storage_key = f"{category}/{date_prefix}/{filename}"
        
        # Convert content to BinaryIO
        content_bytes = content.encode('utf-8')
        file_data = io.BytesIO(content_bytes)
        
        # Upload via FileStorageService
        # This automatically:
        # - Uses ecosystem's default storage provider
        # - Creates FileRecord in database
        # - Handles versioning, caching, etc.
        file_record = await storage_service.upload_file(
            file_data=file_data,
            filename=storage_key,
            agent_id=agent_id,
            kind="document",  # File type category
            metadata={
                **(metadata or {}),
                "category": category,
                "format": format,
                "generated_by_agent": agent_id,
                "agential_workflow": True,
                "content_length": len(content_bytes)
            }
        )
        
        # Optionally vectorize for searchability
        if vectorize:
            from modules.services.content_vector_service import ContentVectorService
            vector_service = ContentVectorService(db, calling_ecosystem_id)
            
            await vector_service.vectorize_file(
                file_record_id=file_record.id,
                collection_name=f"ecosystem_{calling_ecosystem_id}_documents"
            )
        
        # Record action cost
        await record_action_cost(agent_id, "create_document_file", 2)
        
        # Return result
        return {
            "success": True,
            "document_id": file_record.file_id,
            "file_record_id": file_record.id,
            "canonical_key": file_record.canonical_key,
            "filename": file_record.filename,
            "size_bytes": file_record.file_size,
            "storage_provider": file_record.storage_provider.provider_name,
            "vectorized": vectorize,
            "url": f"/api/file-storage/files/{file_record.file_id}",  # Existing API endpoint
            "metadata": file_record.metadata
        }
        
    except Exception as e:
        logger.error(f"Error creating document file: {e}")
        return {"error": str(e)}
    finally:
        db.close()
```

### **Key Benefits of Using FileStorageService**

1. **Provider Agnostic**: Works with local, S3, MinIO, Azure, Google Cloud, Cloudflare R2
2. **Ecosystem Isolation**: Each ecosystem can use different storage providers
3. **Versioning**: Built-in file versioning support
4. **Caching**: Performance optimizations via `FileCache`
5. **Database Tracking**: All files tracked in `file_records` table
6. **Access Control**: Provider-level permissions and encryption
7. **Existing API**: Files accessible via `/api/file-storage/files/{file_id}`

### **Updated Phase 1 Requirements**

**REMOVE**:
- ❌ Manual file path generation (`data/uploads/...`)
- ❌ Direct filesystem writes (`open()`, `write()`)
- ❌ Custom document storage table (`document_files`)

**USE** (Already Exists):
- ✅ `FileStorageService` from `modules/services/file_storage_service.py`
- ✅ Existing `FileRecord` model
- ✅ Existing storage provider factory
- ✅ Existing `/api/file-storage/` endpoints

---

## 3. Email Provider Pattern

### **Problem**

Original documentation suggested hardcoded SMTP configuration. This violates the "provider pattern" architectural principle used for LLMs, storage, and vector stores.

### **Required: Email Provider System**

Create email provider system matching the existing architecture patterns.

#### **Base Email Provider Interface**

**New File**: `modules/email/base.py`

```python
"""
Base Email Provider Interface

Defines the core interface for email providers.
All email providers must implement this interface.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

@dataclass
class EmailAddress:
    """Email address with optional name"""
    email: str
    name: Optional[str] = None
    
    def __str__(self):
        if self.name:
            return f"{self.name} <{self.email}>"
        return self.email

@dataclass
class EmailMessage:
    """Email message data"""
    to: List[EmailAddress]
    subject: str
    body_text: str
    body_html: Optional[str] = None
    from_address: Optional[EmailAddress] = None
    reply_to: Optional[EmailAddress] = None
    cc: Optional[List[EmailAddress]] = None
    bcc: Optional[List[EmailAddress]] = None
    attachments: Optional[List[Dict[str, Any]]] = None
    headers: Optional[Dict[str, str]] = None
    metadata: Optional[Dict[str, Any]] = None

@dataclass
class EmailSendResult:
    """Result of email send operation"""
    success: bool
    message_id: Optional[str] = None
    provider_response: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    sent_at: Optional[datetime] = None

class BaseEmailProvider(ABC):
    """Base interface for all email providers"""
    
    def __init__(self):
        self.name = self.__class__.__name__
        self.is_configured = False
        self.config = {}
        
        # Provider capabilities
        self.supports_html = True
        self.supports_attachments = True
        self.supports_templates = False
        self.supports_tracking = False
        self.supports_scheduling = False
        self.max_recipients = 50
        self.max_attachments_size_mb = 25
        
        # Rate limiting
        self.rate_limit_per_second = 10
        self.rate_limit_per_hour = 1000
        self.rate_limit_per_day = 10000
    
    @abstractmethod
    async def configure(self, config: Dict[str, Any]) -> None:
        """Configure the email provider with credentials"""
        pass
    
    @abstractmethod
    async def send_email(self, message: EmailMessage) -> EmailSendResult:
        """Send an email message"""
        pass
    
    @abstractmethod
    async def verify_configuration(self) -> bool:
        """Verify provider configuration is valid"""
        pass
    
    # Optional methods with default implementations
    async def send_batch(self, messages: List[EmailMessage]) -> List[EmailSendResult]:
        """Send multiple emails (default: sequential)"""
        results = []
        for message in messages:
            result = await self.send_email(message)
            results.append(result)
        return results
    
    async def get_send_statistics(self) -> Dict[str, Any]:
        """Get sending statistics (if supported)"""
        return {}
    
    def get_capabilities(self) -> Dict[str, Any]:
        """Get provider capabilities"""
        return {
            "name": self.name,
            "supports_html": self.supports_html,
            "supports_attachments": self.supports_attachments,
            "supports_templates": self.supports_templates,
            "supports_tracking": self.supports_tracking,
            "supports_scheduling": self.supports_scheduling,
            "max_recipients": self.max_recipients,
            "max_attachments_size_mb": self.max_attachments_size_mb,
            "rate_limit_per_second": self.rate_limit_per_second,
            "rate_limit_per_hour": self.rate_limit_per_hour,
            "rate_limit_per_day": self.rate_limit_per_day,
            "is_configured": self.is_configured
        }
```

#### **SMTP Provider** (Local Development)

**New File**: `modules/email/smtp.py`

```python
"""SMTP Email Provider - Simple local development option"""

import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
from typing import Dict, Any
from datetime import datetime

from modules.email.base import BaseEmailProvider, EmailMessage, EmailSendResult, EmailAddress

logger = logging.getLogger(__name__)

class SMTPEmailProvider(BaseEmailProvider):
    """
    SMTP Email Provider
    
    Simple SMTP implementation for local development and self-hosted email.
    Supports TLS, authentication, and attachments.
    """
    
    def __init__(self):
        super().__init__()
        self.smtp_host = None
        self.smtp_port = None
        self.username = None
        self.password = None
        self.use_tls = True
        self.use_ssl = False
        self.timeout = 30
    
    async def configure(self, config: Dict[str, Any]) -> None:
        """Configure SMTP connection"""
        self.smtp_host = config.get("smtp_host", "localhost")
        self.smtp_port = config.get("smtp_port", 587)
        self.username = config.get("username")
        self.password = config.get("password")
        self.use_tls = config.get("use_tls", True)
        self.use_ssl = config.get("use_ssl", False)
        self.timeout = config.get("timeout", 30)
        
        self.config = config
        self.is_configured = True
        
        logger.info(f"SMTP provider configured: {self.smtp_host}:{self.smtp_port}")
    
    async def send_email(self, message: EmailMessage) -> EmailSendResult:
        """Send email via SMTP"""
        try:
            # Create MIME message
            mime_msg = MIMEMultipart('alternative')
            mime_msg['Subject'] = message.subject
            mime_msg['From'] = str(message.from_address) if message.from_address else self.username
            mime_msg['To'] = ', '.join([str(addr) for addr in message.to])
            
            if message.cc:
                mime_msg['Cc'] = ', '.join([str(addr) for addr in message.cc])
            if message.reply_to:
                mime_msg['Reply-To'] = str(message.reply_to)
            
            # Add custom headers
            if message.headers:
                for key, value in message.headers.items():
                    mime_msg[key] = value
            
            # Attach text body
            mime_msg.attach(MIMEText(message.body_text, 'plain'))
            
            # Attach HTML body if provided
            if message.body_html:
                mime_msg.attach(MIMEText(message.body_html, 'html'))
            
            # Attach files if provided
            if message.attachments:
                for attachment in message.attachments:
                    part = MIMEBase('application', 'octet-stream')
                    part.set_payload(attachment['data'])
                    encoders.encode_base64(part)
                    part.add_header(
                        'Content-Disposition',
                        f"attachment; filename= {attachment['filename']}"
                    )
                    mime_msg.attach(part)
            
            # Connect and send
            if self.use_ssl:
                server = smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, timeout=self.timeout)
            else:
                server = smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=self.timeout)
            
            if self.use_tls and not self.use_ssl:
                server.starttls()
            
            if self.username and self.password:
                server.login(self.username, self.password)
            
            # Get all recipients
            all_recipients = [addr.email for addr in message.to]
            if message.cc:
                all_recipients.extend([addr.email for addr in message.cc])
            if message.bcc:
                all_recipients.extend([addr.email for addr in message.bcc])
            
            # Send
            server.sendmail(
                mime_msg['From'],
                all_recipients,
                mime_msg.as_string()
            )
            server.quit()
            
            return EmailSendResult(
                success=True,
                message_id=mime_msg['Message-ID'] if 'Message-ID' in mime_msg else None,
                sent_at=datetime.utcnow()
            )
            
        except Exception as e:
            logger.error(f"SMTP send failed: {e}")
            return EmailSendResult(
                success=False,
                error_message=str(e)
            )
    
    async def verify_configuration(self) -> bool:
        """Verify SMTP configuration by connecting"""
        try:
            if self.use_ssl:
                server = smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, timeout=self.timeout)
            else:
                server = smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=self.timeout)
            
            if self.use_tls and not self.use_ssl:
                server.starttls()
            
            if self.username and self.password:
                server.login(self.username, self.password)
            
            server.quit()
            return True
        except Exception as e:
            logger.error(f"SMTP verification failed: {e}")
            return False
```

#### **External Provider Examples**

**SendGrid Provider**: `modules/email/sendgrid.py`
```python
"""SendGrid Email Provider"""
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail

class SendGridEmailProvider(BaseEmailProvider):
    def __init__(self):
        super().__init__()
        self.supports_templates = True
        self.supports_tracking = True
        self.max_recipients = 1000
    
    async def configure(self, config: Dict[str, Any]) -> None:
        self.api_key = config.get("api_key")
        self.client = SendGridAPIClient(self.api_key)
        self.is_configured = True
    
    async def send_email(self, message: EmailMessage) -> EmailSendResult:
        try:
            mail = Mail(
                from_email=message.from_address.email,
                to_emails=[addr.email for addr in message.to],
                subject=message.subject,
                html_content=message.body_html or message.body_text
            )
            
            response = self.client.send(mail)
            
            return EmailSendResult(
                success=response.status_code in [200, 202],
                message_id=response.headers.get('X-Message-Id'),
                provider_response={"status_code": response.status_code},
                sent_at=datetime.utcnow()
            )
        except Exception as e:
            return EmailSendResult(success=False, error_message=str(e))
```

**AWS SES Provider**: `modules/email/aws_ses.py`
```python
"""AWS SES Email Provider"""
import boto3

class AWSSESEmailProvider(BaseEmailProvider):
    def __init__(self):
        super().__init__()
        self.supports_templates = True
        self.max_recipients = 50
    
    async def configure(self, config: Dict[str, Any]) -> None:
        self.client = boto3.client(
            'ses',
            region_name=config.get("region", "us-east-1"),
            aws_access_key_id=config.get("access_key_id"),
            aws_secret_access_key=config.get("secret_access_key")
        )
        self.is_configured = True
    
    async def send_email(self, message: EmailMessage) -> EmailSendResult:
        try:
            response = self.client.send_email(
                Source=message.from_address.email,
                Destination={'ToAddresses': [addr.email for addr in message.to]},
                Message={
                    'Subject': {'Data': message.subject},
                    'Body': {
                        'Text': {'Data': message.body_text},
                        'Html': {'Data': message.body_html} if message.body_html else {}
                    }
                }
            )
            
            return EmailSendResult(
                success=True,
                message_id=response['MessageId'],
                provider_response=response,
                sent_at=datetime.utcnow()
            )
        except Exception as e:
            return EmailSendResult(success=False, error_message=str(e))
```

#### **Email Provider Factory**

**New File**: `modules/email/factory.py`

```python
"""Email Provider Factory"""

import logging
from typing import Dict, Type, Optional
from modules.email.base import BaseEmailProvider

logger = logging.getLogger(__name__)

class EmailProviderFactory:
    """Factory for creating email provider instances"""
    
    _providers: Dict[str, Type[BaseEmailProvider]] = {}
    _available_providers: Dict[str, bool] = {}
    
    @classmethod
    def register_provider(cls, name: str, provider_class: Type[BaseEmailProvider]) -> None:
        """Register an email provider class"""
        cls._providers[name] = provider_class
        cls._available_providers[name] = True
        logger.info(f"Registered email provider: {name}")
    
    @classmethod
    def register_optional_provider(cls, name: str, provider_class: Type[BaseEmailProvider],
                                  required_packages: list = None) -> None:
        """Register provider with optional dependency checking"""
        try:
            if required_packages:
                for package in required_packages:
                    __import__(package)
            
            cls._providers[name] = provider_class
            cls._available_providers[name] = True
            logger.info(f"Registered email provider: {name}")
        except ImportError as e:
            cls._available_providers[name] = False
            logger.info(f"Email provider '{name}' not available (missing dependencies): {e}")
    
    @classmethod
    def get_provider(cls, name: str, config: dict) -> Optional[BaseEmailProvider]:
        """Get an email provider instance"""
        if name not in cls._providers:
            raise ValueError(f"Email provider '{name}' not registered")
        
        if not cls._available_providers.get(name, False):
            raise ValueError(f"Email provider '{name}' is not available (missing dependencies)")
        
        provider_class = cls._providers[name]
        instance = provider_class()
        asyncio.run(instance.configure(config))
        return instance
    
    @classmethod
    def get_available_providers(cls) -> list:
        """Get list of available providers"""
        return [name for name, available in cls._available_providers.items() if available]

# Register core provider (always available)
from modules.email.smtp import SMTPEmailProvider
EmailProviderFactory.register_provider("smtp", SMTPEmailProvider)

# Register optional providers
try:
    from modules.email.sendgrid import SendGridEmailProvider
    EmailProviderFactory.register_optional_provider("sendgrid", SendGridEmailProvider, ["sendgrid"])
except Exception as e:
    logger.info(f"Could not import SendGrid provider: {e}")

try:
    from modules.email.aws_ses import AWSSESEmailProvider
    EmailProviderFactory.register_optional_provider("aws_ses", AWSSESEmailProvider, ["boto3"])
except Exception as e:
    logger.info(f"Could not import AWS SES provider: {e}")

try:
    from modules.email.mailgun import MailgunEmailProvider
    EmailProviderFactory.register_optional_provider("mailgun", MailgunEmailProvider, ["requests"])
except Exception as e:
    logger.info(f"Could not import Mailgun provider: {e}")

logger.info(f"Email provider factory initialized with {len(EmailProviderFactory._providers)} providers")
```

#### **Database Model**

**Add to** `modules/models.py`:

```python
class EmailProvider(Base):
    """Email provider configuration per ecosystem"""
    __tablename__ = "email_providers"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False, index=True)
    provider_name = Column(String(50), nullable=False)  # "smtp", "sendgrid", "aws_ses", etc.
    provider_config = Column(JSON, nullable=False)  # Configuration (API keys, etc.)
    is_default = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    
    # Sender information
    default_from_address = Column(String(255))
    default_from_name = Column(String(255))
    default_reply_to = Column(String(255))
    
    # Capabilities (cached from provider)
    supports_html = Column(Boolean, default=True)
    supports_attachments = Column(Boolean, default=True)
    max_recipients = Column(Integer, default=50)
    
    # Rate limiting (per ecosystem)
    rate_limit_per_hour = Column(Integer, default=100)
    rate_limit_per_day = Column(Integer, default=1000)
    
    # Tracking
    emails_sent_today = Column(Integer, default=0)
    last_email_sent_at = Column(TIMESTAMP(timezone=True))
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())
    
    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="email_providers")
```

#### **Email Service** (Unified Interface)

**New File**: `modules/services/email_service.py`

```python
"""Email Service - Unified email interface"""

import logging
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from modules.models import EmailProvider
from modules.email.factory import EmailProviderFactory
from modules.email.base import EmailMessage, EmailAddress, EmailSendResult

logger = logging.getLogger(__name__)

class EmailService:
    """Unified email service using configured providers"""
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
    
    def _get_default_provider(self) -> EmailProvider:
        """Get default email provider for ecosystem"""
        provider = self.db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == self.ecosystem_id,
            EmailProvider.is_default == True,
            EmailProvider.is_active == True
        ).first()
        
        if not provider:
            raise ValueError(f"No default email provider configured for ecosystem {self.ecosystem_id}")
        
        return provider
    
    async def send_email(
        self,
        to_addresses: List[str],
        subject: str,
        body_text: str,
        body_html: Optional[str] = None,
        from_address: Optional[str] = None,
        provider_name: Optional[str] = None
    ) -> EmailSendResult:
        """Send email using configured provider"""
        
        # Get provider configuration
        if provider_name:
            provider_config = self.db.query(EmailProvider).filter(
                EmailProvider.ecosystem_id == self.ecosystem_id,
                EmailProvider.provider_name == provider_name,
                EmailProvider.is_active == True
            ).first()
        else:
            provider_config = self._get_default_provider()
        
        if not provider_config:
            raise ValueError(f"Email provider {provider_name or 'default'} not found")
        
        # Create provider instance
        provider = EmailProviderFactory.get_provider(
            provider_config.provider_name,
            provider_config.provider_config
        )
        
        # Build email message
        message = EmailMessage(
            to=[EmailAddress(email=addr) for addr in to_addresses],
            subject=subject,
            body_text=body_text,
            body_html=body_html,
            from_address=EmailAddress(
                email=from_address or provider_config.default_from_address,
                name=provider_config.default_from_name
            )
        )
        
        # Send email
        result = await provider.send_email(message)
        
        # Update tracking
        if result.success:
            provider_config.emails_sent_today += 1
            provider_config.last_email_sent_at = result.sent_at
            self.db.commit()
        
        return result
```

#### **Updated Tool: `send_notification`**

```python
@tool
async def send_notification(
    recipient_type: Literal["ecosystem_admin", "user", "email"] = "ecosystem_admin",
    subject: str = "",
    message: str = "",
    # ... other parameters ...
) -> Dict[str, Any]:
    """Send notification using ecosystem's configured email provider"""
    
    from modules.services.email_service import EmailService
    from modules.database import SessionLocal
    
    # ... quota check, recipient lookup ...
    
    db = SessionLocal()
    try:
        # Initialize EmailService for ecosystem
        email_service = EmailService(db, calling_ecosystem_id)
        
        # Send email using configured provider
        result = await email_service.send_email(
            to_addresses=recipient_emails,
            subject=subject,
            body_text=message,
            body_html=render_template("notification.html", message=message)  # Optional HTML
        )
        
        return {
            "notification_id": notification_id,
            "email_sent": result.success,
            "recipients": recipient_emails,
            "status": "success" if result.success else "failed",
            "provider": email_service._get_default_provider().provider_name
        }
    finally:
        db.close()
```

### **Configuration Examples**

#### **SMTP (Local Development)**

```yaml
# config/settings.yaml
email_providers:
  - ecosystem_id: 1
    provider_name: "smtp"
    is_default: true
    provider_config:
      smtp_host: "localhost"
      smtp_port: 1025  # MailHog/MailCatcher
      use_tls: false
      username: null
      password: null
    default_from_address: "noreply@laborforge.local"
    default_from_name: "LaborForge"
```

#### **SendGrid (Production)**

```yaml
email_providers:
  - ecosystem_id: 1
    provider_name: "sendgrid"
    is_default: true
    provider_config:
      api_key: "${SENDGRID_API_KEY}"  # From environment
    default_from_address: "notifications@laborforge.com"
    default_from_name: "LaborForge Notifications"
    rate_limit_per_hour: 500
    rate_limit_per_day: 10000
```

#### **AWS SES (Production)**

```yaml
email_providers:
  - ecosystem_id: 1
    provider_name: "aws_ses"
    is_default: true
    provider_config:
      region: "us-east-1"
      access_key_id: "${AWS_ACCESS_KEY_ID}"
      secret_access_key: "${AWS_SECRET_ACCESS_KEY}"
    default_from_address: "notifications@laborforge.com"
    default_from_name: "LaborForge"
```

---

## Updated Phase 1 Requirements

### **Database Migrations** (Revised)

```sql
-- Migration 1: Add source_conversation_id to tasks
ALTER TABLE tasks ADD COLUMN source_conversation_id INTEGER REFERENCES conversations(id) ON DELETE SET NULL;
CREATE INDEX idx_tasks_source_conversation ON tasks(source_conversation_id);

-- Migration 2: Add email_providers table
CREATE TABLE email_providers (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id),
    provider_name VARCHAR(50) NOT NULL,
    provider_config JSONB NOT NULL,
    is_default BOOLEAN DEFAULT FALSE,
    is_active BOOLEAN DEFAULT TRUE,
    default_from_address VARCHAR(255),
    default_from_name VARCHAR(255),
    default_reply_to VARCHAR(255),
    supports_html BOOLEAN DEFAULT TRUE,
    supports_attachments BOOLEAN DEFAULT TRUE,
    max_recipients INTEGER DEFAULT 50,
    rate_limit_per_hour INTEGER DEFAULT 100,
    rate_limit_per_day INTEGER DEFAULT 1000,
    emails_sent_today INTEGER DEFAULT 0,
    last_email_sent_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE INDEX idx_email_providers_ecosystem ON email_providers(ecosystem_id);
CREATE INDEX idx_email_providers_default ON email_providers(ecosystem_id, is_default, is_active);

-- NO document_files table needed (use existing file_records)
```

### **New Modules** (Revised)

```
modules/
├── email/                          # NEW
│   ├── __init__.py
│   ├── base.py                     # BaseEmailProvider interface
│   ├── factory.py                  # EmailProviderFactory
│   ├── smtp.py                     # SMTP provider (local dev)
│   ├── sendgrid.py                 # SendGrid provider (optional)
│   ├── aws_ses.py                  # AWS SES provider (optional)
│   └── mailgun.py                  # Mailgun provider (optional)
├── services/
│   └── email_service.py            # NEW: EmailService (unified interface)
├── tools/
│   ├── agential_workflow_tools.py  # UPDATED: add source_conversation_id param
│   ├── file_management_tools.py    # UPDATED: use FileStorageService
│   └── notification_tools.py       # UPDATED: use EmailService
└── storage/                        # EXISTING (no changes needed)
    ├── base.py
    ├── factory.py
    ├── local.py
    ├── minio.py
    ├── aws_s3.py
    └── ...
```

### **Updated Implementation Order**

1. **Task-Conversation Linkage** (1-2 days):
   - Database migration
   - Update `create_agent_task` tool
   - Update conversation analysis hook
   - Test analytics queries

2. **Email Provider System** (3-4 days):
   - Create email provider base interface
   - Implement SMTP provider
   - Create email provider factory
   - Create EmailService
   - Database migration for email_providers table
   - Test with local SMTP (MailHog)

3. **Update Agential Tools** (2-3 days):
   - Update `create_document_file` to use FileStorageService
   - Update `send_notification` to use EmailService
   - Update `create_agent_task` to accept source_conversation_id
   - Integration tests

4. **Optional Email Providers** (1-2 days each):
   - SendGrid provider
   - AWS SES provider
   - Mailgun provider
   - Test each provider

---

## Dependencies

### **Python Packages** (Add to `requirements.txt`)

```txt
# Email providers (optional, install as needed)
sendgrid>=6.11.0  # For SendGrid provider
boto3>=1.34.0     # For AWS SES provider (already installed for S3)
# mailgun provider uses requests (already installed)

# For local email testing
# mailhog or mailtrap for local SMTP testing
```

### **Local Email Testing Setup**

```bash
# Option 1: MailHog (recommended for local dev)
docker run -d -p 1025:1025 -p 8025:8025 mailhog/mailhog

# Access web UI: http://localhost:8025
# SMTP: localhost:1025

# Option 2: MailCatcher
gem install mailcatcher
mailcatcher
# Access web UI: http://localhost:1080
# SMTP: localhost:1025
```

---

## Documentation Updates Required

1. **PHASED_DEVELOPMENT_ROADMAP.md**:
   - Update Phase 1 to include task-conversation linkage
   - Replace hardcoded file storage with FileStorageService integration
   - Add email provider system development
   - Update timeline (add 1-2 days for email providers)

2. **AGENTIAL_TOOLS_SPECIFICATION.md**:
   - Update `create_agent_task` signature (add source_conversation_id)
   - Rewrite `create_document_file` to use FileStorageService
   - Rewrite `send_notification` to use EmailService
   - Remove custom document_files table schema
   - Add email_providers table schema

3. **RESOURCE_MANAGEMENT_INTEGRATION.md**:
   - Update tool cost examples to include email operations
   - Add email provider rate limiting section
   - Update monitoring metrics to include email sends

4. **README.md**:
   - Update "What's Missing" section (remove file storage hardcoding)
   - Update "New Integrations Required" section (add email provider system)
   - Add local email testing setup instructions

---

## Benefits of These Changes

### **1. Task-Conversation Linkage**

✅ **Analytics**: Track conversation → task → outcome flows  
✅ **Callbacks**: Notify users when background tasks complete  
✅ **Context**: Tasks retain originating conversation context  
✅ **Debugging**: Easier to trace cascading workflow chains

### **2. File Storage Provider Integration**

✅ **Provider Agnostic**: Works with local, S3, MinIO, Azure, Google Cloud  
✅ **Ecosystem Flexibility**: Each ecosystem can use different storage  
✅ **Existing Infrastructure**: No duplicate code, uses proven system  
✅ **Versioning**: Built-in file versioning support  
✅ **Caching**: Performance optimizations included  
✅ **Security**: Provider-level permissions and encryption

### **3. Email Provider Pattern**

✅ **Provider Agnostic**: SMTP, SendGrid, AWS SES, Mailgun, etc.  
✅ **Ecosystem Flexibility**: Each ecosystem can use different email service  
✅ **Consistent Architecture**: Matches LLM/storage/vector provider patterns  
✅ **Local Development**: Simple SMTP for testing  
✅ **Production Ready**: External providers for reliability  
✅ **Rate Limiting**: Built-in per-provider rate limits  
✅ **Tracking**: Email send statistics and monitoring

---

## Migration Path

### **For Existing Roadmap**

1. ✅ Review this document
2. ✅ Update all three main documentation files
3. ✅ Adjust Phase 1 timeline (add 3-5 days for email provider system)
4. ✅ Remove hardcoded file storage references
5. ✅ Add task-conversation linkage to all relevant sections
6. ✅ Update database schema diagrams
7. ✅ Create email provider implementation guide

### **For Implementation**

1. ✅ Start with task-conversation linkage (quickest win)
2. ✅ Implement email provider system next (enables notifications)
3. ✅ Update agential tools to use existing FileStorageService
4. ✅ Test with local SMTP (MailHog)
5. ✅ Add external email providers as needed

---

**Document History**:
- v1.1.0 (2025-10-18): Critical architectural updates and corrections

