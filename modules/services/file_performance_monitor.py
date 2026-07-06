"""
File Performance Monitor

Provides performance monitoring for file storage operations.
"""

import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Dict, Any, Optional
from datetime import datetime, timezone
from enum import Enum

logger = logging.getLogger(__name__)

class OperationType(Enum):
    """Types of file operations"""
    UPLOAD = "upload"
    DOWNLOAD = "download"
    DELETE = "delete"
    LIST = "list"
    COPY = "copy"
    MOVE = "move"
    # Content processing operations
    CONTENT_EXTRACTION = "content_extraction"
    EMBEDDING_GENERATION = "embedding_generation"
    TRANSFORMATION = "transformation"
    BATCH_PROCESSING = "batch_processing"

class FilePerformanceMonitor:
    """Basic performance monitor for file operations"""
    
    def __init__(self):
        self.operations = {}
        self.operation_counters = {}
        self.operation_timings = {}
    
    def start_operation(self, operation_type: OperationType, filename: str, ecosystem_id: int) -> str:
        """Start monitoring an operation"""
        operation_id = str(uuid.uuid4())
        
        operation_data = {
            'operation_id': operation_id,
            'operation_type': operation_type.value,
            'filename': filename,
            'ecosystem_id': ecosystem_id,
            'start_time': time.time(),
            'start_timestamp': datetime.now(timezone.utc)
        }
        
        self.operations[operation_id] = operation_data
        
        # Update counters
        counter_key = f"{operation_type.value}_{ecosystem_id}"
        if counter_key not in self.operation_counters:
            self.operation_counters[counter_key] = 0
        self.operation_counters[counter_key] += 1
        
        logger.debug(f"Started monitoring operation {operation_id}: {operation_type.value} for {filename}")
        return operation_id
    
    def end_operation(self, operation_id: str, success: bool = True, metadata: Optional[Dict[str, Any]] = None):
        """End monitoring an operation"""
        if operation_id not in self.operations:
            logger.warning(f"Operation {operation_id} not found in monitor")
            return
        
        operation = self.operations[operation_id]
        end_time = time.time()
        
        # Calculate duration
        duration = end_time - operation['start_time']
        
        # Update operation data
        operation.update({
            'end_time': end_time,
            'end_timestamp': datetime.now(timezone.utc),
            'duration': duration,
            'success': success,
            'metadata': metadata or {}
        })
        
        # Update timings
        operation_type = operation['operation_type']
        ecosystem_id = operation['ecosystem_id']
        timing_key = f"{operation_type}_{ecosystem_id}"
        
        if timing_key not in self.operation_timings:
            self.operation_timings[timing_key] = []
        
        self.operation_timings[timing_key].append(duration)
        
        # Keep only last 100 timings per operation type
        if len(self.operation_timings[timing_key]) > 100:
            self.operation_timings[timing_key] = self.operation_timings[timing_key][-100:]
        
        # Log operation completion
        status = "success" if success else "failed"
        logger.debug(f"Operation {operation_id} completed with {status} in {duration:.3f}s")
        
        # Clean up old operations (keep last 1000)
        if len(self.operations) > 1000:
            # Remove oldest operations
            sorted_ops = sorted(self.operations.items(), key=lambda x: x[1]['start_timestamp'])
            ops_to_remove = sorted_ops[:-1000]
            for op_id, _ in ops_to_remove:
                del self.operations[op_id]
    
    def get_operation_stats(self, operation_type: Optional[OperationType] = None, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
        """Get performance statistics for operations"""
        try:
            stats = {
                'total_operations': len(self.operations),
                'operation_counters': {},
                'operation_timings': {},
                'recent_operations': []
            }
            
            # Filter operations
            filtered_ops = self.operations.values()
            if operation_type:
                filtered_ops = [op for op in filtered_ops if op['operation_type'] == operation_type.value]
            if ecosystem_id:
                filtered_ops = [op for op in filtered_ops if op['ecosystem_id'] == ecosystem_id]
            
            # Get recent operations (last 10)
            recent_ops = sorted(filtered_ops, key=lambda x: x['start_timestamp'], reverse=True)[:10]
            stats['recent_operations'] = [
                {
                    'operation_id': op['operation_id'],
                    'operation_type': op['operation_type'],
                    'filename': op['filename'],
                    'ecosystem_id': op['ecosystem_id'],
                    'duration': op.get('duration', 0),
                    'success': op.get('success', False),
                    'start_timestamp': op['start_timestamp'].isoformat()
                }
                for op in recent_ops
            ]
            
            # Get counters
            for key, count in self.operation_counters.items():
                if operation_type and not key.startswith(operation_type.value):
                    continue
                if ecosystem_id and str(ecosystem_id) not in key:
                    continue
                stats['operation_counters'][key] = count
            
            # Get timing statistics
            for key, timings in self.operation_timings.items():
                if operation_type and not key.startswith(operation_type.value):
                    continue
                if ecosystem_id and str(ecosystem_id) not in key:
                    continue
                
                if timings:
                    stats['operation_timings'][key] = {
                        'count': len(timings),
                        'min': min(timings),
                        'max': max(timings),
                        'avg': sum(timings) / len(timings),
                        'recent': timings[-10:]  # Last 10 timings
                    }
            
            return stats
            
        except Exception as e:
            logger.error(f"Failed to get operation stats: {e}")
            return {}
    
    def get_ecosystem_performance(self, ecosystem_id: int) -> Dict[str, Any]:
        """Get performance statistics for a specific ecosystem"""
        return self.get_operation_stats(ecosystem_id=ecosystem_id)
    
    def get_operation_performance(self, operation_type: OperationType) -> Dict[str, Any]:
        """Get performance statistics for a specific operation type"""
        return self.get_operation_stats(operation_type=operation_type)
    
    def reset_stats(self):
        """Reset all performance statistics"""
        self.operations.clear()
        self.operation_counters.clear()
        self.operation_timings.clear()
        logger.info("Performance monitor statistics reset")

    @asynccontextmanager
    async def monitor_operation(
        self,
        operation_type: OperationType,
        provider: str = "unknown",
        ecosystem_id: int = 1,
        file_size: int = 0,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        """
        Async context manager for monitoring operations.

        Usage:
            async with file_performance_monitor.monitor_operation(
                operation_type=OperationType.EMBEDDING_GENERATION,
                provider="openai",
                ecosystem_id=1,
                file_size=1024,
                metadata={"chunks": 10}
            ):
                # Perform operation
                await generate_embeddings()

        Args:
            operation_type: Type of operation being monitored
            provider: Provider name (e.g., "openai", "chroma")
            ecosystem_id: Ecosystem ID for the operation
            file_size: Size of file being processed in bytes
            metadata: Additional metadata for the operation
        """
        # Start operation
        operation_id = self.start_operation(
            operation_type=operation_type,
            filename=f"{provider}:{ecosystem_id}",
            ecosystem_id=ecosystem_id,
        )

        # Add extra metadata
        if operation_id in self.operations:
            self.operations[operation_id].update({
                'provider': provider,
                'file_size': file_size,
                'extra_metadata': metadata or {},
            })

        success = True
        error_msg = None

        try:
            yield operation_id
        except Exception as e:
            success = False
            error_msg = str(e)
            raise
        finally:
            # End operation
            end_metadata = metadata.copy() if metadata else {}
            if error_msg:
                end_metadata['error'] = error_msg
            end_metadata['provider'] = provider
            end_metadata['file_size'] = file_size

            self.end_operation(
                operation_id=operation_id,
                success=success,
                metadata=end_metadata,
            )
    
    def export_stats(self) -> Dict[str, Any]:
        """Export all performance statistics"""
        return {
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'total_operations': len(self.operations),
            'operation_counters': self.operation_counters.copy(),
            'operation_timings': self.operation_timings.copy(),
            'recent_operations': [
                {
                    'operation_id': op['operation_id'],
                    'operation_type': op['operation_type'],
                    'filename': op['filename'],
                    'ecosystem_id': op['ecosystem_id'],
                    'duration': op.get('duration', 0),
                    'success': op.get('success', False),
                    'start_timestamp': op['start_timestamp'].isoformat(),
                    'end_timestamp': op.get('end_timestamp', '').isoformat() if op.get('end_timestamp') else '',
                    'metadata': op.get('metadata', {})
                }
                for op in sorted(self.operations.values(), key=lambda x: x['start_timestamp'], reverse=True)[:100]
            ]
        }

# Global performance monitor instance
file_performance_monitor = FilePerformanceMonitor() 