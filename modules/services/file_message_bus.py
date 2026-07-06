"""
File Message Bus

Provides message bus functionality for file processing events.
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
from enum import Enum
import json

logger = logging.getLogger(__name__)

class FileProcessingEvent(Enum):
    """Types of file processing events"""
    FILE_UPLOADED = "file_uploaded"
    FILE_DOWNLOADED = "file_downloaded"
    FILE_DELETED = "file_deleted"
    FILE_PROCESSING_STARTED = "file_processing_started"
    FILE_PROCESSING_COMPLETED = "file_processing_completed"
    FILE_PROCESSING_FAILED = "file_processing_failed"
    JOB_STATUS_UPDATE = "job_status_update"
    PROCESSING_COMPLETION = "processing_completion"
    # Extraction events. content_extraction_service publishes CONTENT_EXTRACTED
    # on every successful PDF/DOCX/Office extraction. The enum member was
    # missing, so AttributeError("CONTENT_EXTRACTED") was raised inside
    # ContentExtractionService.extract_content and bubbled up to
    # handle_chat_upload's outer except, surfacing to the user as
    # `error="CONTENT_EXTRACTED"`. This blocked every chat upload that got past
    # the PDF library check.
    CONTENT_EXTRACTED = "content_extracted"
    # Embedding events
    EMBEDDINGS_GENERATED = "embeddings_generated"
    # Batch job events
    BATCH_JOB_CREATED = "batch_job_created"
    BATCH_JOB_STARTED = "batch_job_started"
    BATCH_JOB_STAGE_COMPLETED = "batch_job_stage_completed"
    BATCH_JOB_COMPLETED = "batch_job_completed"
    BATCH_JOB_FAILED = "batch_job_failed"
    BATCH_JOB_CANCELLED = "batch_job_cancelled"

class FileMessageBus:
    """Basic message bus for file processing events"""
    
    def __init__(self):
        self.events = []
        self.job_events = {}
        self.ecosystem_events = {}
        self.max_events = 10000  # Keep last 10k events
        self.max_job_events = 1000  # Keep last 1k events per job
        self.max_ecosystem_events = 5000  # Keep last 5k events per ecosystem
    
    def publish_event(self, event_type: FileProcessingEvent, data: Dict[str, Any], ecosystem_id: int):
        """Publish a file processing event"""
        try:
            event = {
                'event_id': f"{event_type.value}_{len(self.events)}_{ecosystem_id}",
                'event_type': event_type.value,
                'data': data,
                'ecosystem_id': ecosystem_id,
                'timestamp': datetime.now(timezone.utc).isoformat()
            }
            
            # Add to global events
            self.events.append(event)
            
            # Add to ecosystem-specific events
            if ecosystem_id not in self.ecosystem_events:
                self.ecosystem_events[ecosystem_id] = []
            self.ecosystem_events[ecosystem_id].append(event)
            
            # Clean up old events
            if len(self.events) > self.max_events:
                self.events = self.events[-self.max_events:]
            
            if len(self.ecosystem_events[ecosystem_id]) > self.max_ecosystem_events:
                self.ecosystem_events[ecosystem_id] = self.ecosystem_events[ecosystem_id][-self.max_ecosystem_events:]
            
            logger.debug(f"Published event {event_type.value} for ecosystem {ecosystem_id}")
            
        except Exception as e:
            logger.error(f"Failed to publish event {event_type.value}: {e}")
    
    def publish_job_status_update(self, job_id: int, status: str, progress: int, metadata: Optional[Dict[str, Any]] = None):
        """Publish a job status update event"""
        try:
            event = {
                'event_id': f"job_status_{job_id}_{len(self.job_events.get(job_id, []))}",
                'event_type': FileProcessingEvent.JOB_STATUS_UPDATE.value,
                'data': {
                    'job_id': job_id,
                    'status': status,
                    'progress': progress,
                    'metadata': metadata or {}
                },
                'timestamp': datetime.now(timezone.utc).isoformat()
            }
            
            # Add to job-specific events
            if job_id not in self.job_events:
                self.job_events[job_id] = []
            self.job_events[job_id].append(event)
            
            # Clean up old job events
            if len(self.job_events[job_id]) > self.max_job_events:
                self.job_events[job_id] = self.job_events[job_id][-self.max_job_events:]
            
            logger.debug(f"Published job status update for job {job_id}: {status} ({progress}%)")
            
        except Exception as e:
            logger.error(f"Failed to publish job status update for job {job_id}: {e}")
    
    def publish_processing_completion(self, job_id: int, success: bool, metadata: Optional[Dict[str, Any]] = None):
        """Publish a processing completion event"""
        try:
            event_type = FileProcessingEvent.FILE_PROCESSING_COMPLETED if success else FileProcessingEvent.FILE_PROCESSING_FAILED
            
            event = {
                'event_id': f"processing_completion_{job_id}_{len(self.job_events.get(job_id, []))}",
                'event_type': event_type.value,
                'data': {
                    'job_id': job_id,
                    'success': success,
                    'metadata': metadata or {}
                },
                'timestamp': datetime.now(timezone.utc).isoformat()
            }
            
            # Add to job-specific events
            if job_id not in self.job_events:
                self.job_events[job_id] = []
            self.job_events[job_id].append(event)
            
            # Clean up old job events
            if len(self.job_events[job_id]) > self.max_job_events:
                self.job_events[job_id] = self.job_events[job_id][-self.max_job_events:]
            
            status = "completed" if success else "failed"
            logger.debug(f"Published processing completion for job {job_id}: {status}")
            
        except Exception as e:
            logger.error(f"Failed to publish processing completion for job {job_id}: {e}")
    
    def get_job_status_history(self, job_id: int) -> List[Dict[str, Any]]:
        """Get status history for a specific job"""
        try:
            if job_id not in self.job_events:
                return []
            
            # Return events sorted by timestamp
            sorted_events = sorted(self.job_events[job_id], key=lambda x: x['timestamp'])
            return [
                {
                    'event_id': event['event_id'],
                    'event_type': event['event_type'],
                    'data': event['data'],
                    'timestamp': event['timestamp']
                }
                for event in sorted_events
            ]
            
        except Exception as e:
            logger.error(f"Failed to get job status history for job {job_id}: {e}")
            return []
    
    def get_recent_events(self, ecosystem_id: int, limit: int = 100) -> List[Dict[str, Any]]:
        """Get recent events for a specific ecosystem"""
        try:
            if ecosystem_id not in self.ecosystem_events:
                return []
            
            # Return most recent events up to limit
            recent_events = self.ecosystem_events[ecosystem_id][-limit:]
            
            return [
                {
                    'event_id': event['event_id'],
                    'event_type': event['event_type'],
                    'data': event['data'],
                    'timestamp': event['timestamp']
                }
                for event in recent_events
            ]
            
        except Exception as e:
            logger.error(f"Failed to get recent events for ecosystem {ecosystem_id}: {e}")
            return []
    
    def get_events_by_type(self, event_type: FileProcessingEvent, ecosystem_id: Optional[int] = None, limit: int = 100) -> List[Dict[str, Any]]:
        """Get events of a specific type"""
        try:
            filtered_events = []
            
            if ecosystem_id:
                # Filter by ecosystem
                events_to_check = self.ecosystem_events.get(ecosystem_id, [])
            else:
                # Check all events
                events_to_check = self.events
            
            for event in events_to_check:
                if event['event_type'] == event_type.value:
                    filtered_events.append({
                        'event_id': event['event_id'],
                        'event_type': event['event_type'],
                        'data': event['data'],
                        'ecosystem_id': event['ecosystem_id'],
                        'timestamp': event['timestamp']
                    })
                    
                    if len(filtered_events) >= limit:
                        break
            
            # Sort by timestamp (most recent first)
            filtered_events.sort(key=lambda x: x['timestamp'], reverse=True)
            return filtered_events
            
        except Exception as e:
            logger.error(f"Failed to get events by type {event_type.value}: {e}")
            return []
    
    def get_event_summary(self, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
        """Get summary of events"""
        try:
            summary = {
                'total_events': len(self.events),
                'event_counts': {},
                'ecosystem_counts': {},
                'recent_activity': {}
            }
            
            # Count events by type
            for event in self.events:
                event_type = event['event_type']
                if event_type not in summary['event_counts']:
                    summary['event_counts'][event_type] = 0
                summary['event_counts'][event_type] += 1
            
            # Count events by ecosystem
            for event in self.events:
                eco_id = event['ecosystem_id']
                if eco_id not in summary['ecosystem_counts']:
                    summary['ecosystem_counts'][eco_id] = 0
                summary['ecosystem_counts'][eco_id] += 1
            
            # Get recent activity (last 24 hours)
            cutoff_time = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            
            if ecosystem_id:
                events_to_check = self.ecosystem_events.get(ecosystem_id, [])
            else:
                events_to_check = self.events
            
            recent_events = []
            for event in events_to_check:
                try:
                    event_time = datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00'))
                    if event_time >= cutoff_time:
                        recent_events.append(event)
                except:
                    continue
            
            summary['recent_activity'] = {
                'last_24_hours': len(recent_events),
                'events': [
                    {
                        'event_type': event['event_type'],
                        'timestamp': event['timestamp']
                    }
                    for event in sorted(recent_events, key=lambda x: x['timestamp'], reverse=True)[:10]
                ]
            }
            
            return summary
            
        except Exception as e:
            logger.error(f"Failed to get event summary: {e}")
            return {}
    
    def clear_old_events(self, days_old: int = 7):
        """Clear events older than specified days"""
        try:
            cutoff_time = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            cutoff_time = cutoff_time.replace(day=cutoff_time.day - days_old)
            
            # Clear old global events
            old_events = [event for event in self.events 
                         if datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00')) < cutoff_time]
            for event in old_events:
                self.events.remove(event)
            
            # Clear old ecosystem events
            for eco_id in list(self.ecosystem_events.keys()):
                old_eco_events = [event for event in self.ecosystem_events[eco_id]
                                 if datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00')) < cutoff_time]
                for event in old_eco_events:
                    self.ecosystem_events[eco_id].remove(event)
                
                # Remove empty ecosystem lists
                if not self.ecosystem_events[eco_id]:
                    del self.ecosystem_events[eco_id]
            
            # Clear old job events
            for job_id in list(self.job_events.keys()):
                old_job_events = [event for event in self.job_events[job_id]
                                 if datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00')) < cutoff_time]
                for event in old_job_events:
                    self.job_events[job_id].remove(event)
                
                # Remove empty job lists
                if not self.job_events[job_id]:
                    del self.job_events[job_id]
            
            logger.info(f"Cleared events older than {days_old} days")
            
        except Exception as e:
            logger.error(f"Failed to clear old events: {e}")
    
    def reset(self):
        """Reset the message bus"""
        self.events.clear()
        self.job_events.clear()
        self.ecosystem_events.clear()
        logger.info("File message bus reset")

# Global message bus instance
file_message_bus = FileMessageBus() 