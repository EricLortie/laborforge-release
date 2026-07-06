# modules/system_monitoring.py

import logging
import time
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple, Any
from sqlalchemy import text, func
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import Message, Conversation, Agent, User, Ecosystem, UserEcosystemMembership

logger = logging.getLogger(__name__)

# Try to import psutil, but don't fail if it's not available
try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False
    logger.warning("psutil not available - using fallback system metrics")

class PlatformMonitor:
    """Real-time platform monitoring using psutil and database metrics."""
    
    def __init__(self):
        self.start_time = time.time()
        self.metrics_history = []
        self.max_history_size = 100  # Keep last 100 measurements
        
    def get_system_metrics(self) -> Dict[str, Any]:
        """Get comprehensive system metrics using psutil."""
        if not PSUTIL_AVAILABLE:
            logger.warning("psutil not available - using fallback system metrics")
            # Fallback metrics when psutil is not available
            return {
                'cpu': {
                    'usage_percent': 0.0,
                    'count': 1,
                    'frequency_mhz': None,
                    'load_average': None
                },
                'memory': {
                    'total_gb': 0.0,
                    'available_gb': 0.0,
                    'used_gb': 0.0,
                    'usage_percent': 0.0,
                    'free_gb': 0.0
                },
                'disk': {
                    'total_gb': 0.0,
                    'used_gb': 0.0,
                    'free_gb': 0.0,
                    'usage_percent': 0.0,
                    'read_bytes': 0,
                    'write_bytes': 0
                },
                'network': {
                    'bytes_sent': 0,
                    'bytes_recv': 0,
                    'packets_sent': 0,
                    'packets_recv': 0
                },
                'process': {
                    'cpu_percent': 0.0,
                    'memory_percent': 0.0,
                    'memory_info_mb': {
                        'rss': 0.0,
                        'vms': 0.0
                    },
                    'num_threads': 1,
                    'num_fds': None
                },
                'system': {
                    'uptime_seconds': time.time() - self.start_time,
                    'boot_time': time.time()
                }
            }
        
        try:
            logger.info("psutil is available, collecting real system metrics")
            
            # CPU metrics
            cpu_percent = psutil.cpu_percent(interval=1)
            cpu_count = psutil.cpu_count()
            cpu_freq = psutil.cpu_freq()
            
            # Memory metrics
            memory = psutil.virtual_memory()
            
            # Disk metrics
            disk = psutil.disk_usage('/')
            disk_io = psutil.disk_io_counters()
            
            # Network metrics
            network = psutil.net_io_counters()
            
            # Process metrics for our application
            current_process = psutil.Process()
            
            # System uptime
            system_uptime = time.time() - self.start_time
            
            logger.info(f"System metrics collected - CPU: {cpu_percent}%, Memory: {memory.percent}%, Disk: {(disk.used / disk.total) * 100:.1f}%")
            
            return {
                'cpu': {
                    'usage_percent': cpu_percent,
                    'count': cpu_count,
                    'frequency_mhz': cpu_freq.current if cpu_freq else None,
                    'load_average': os.getloadavg() if hasattr(os, 'getloadavg') else None
                },
                'memory': {
                    'total_gb': memory.total / (1024**3),
                    'available_gb': memory.available / (1024**3),
                    'used_gb': memory.used / (1024**3),
                    'usage_percent': memory.percent,
                    'free_gb': memory.free / (1024**3)
                },
                'disk': {
                    'total_gb': disk.total / (1024**3),
                    'used_gb': disk.used / (1024**3),
                    'free_gb': disk.free / (1024**3),
                    'usage_percent': (disk.used / disk.total) * 100,
                    'read_bytes': disk_io.read_bytes if disk_io else 0,
                    'write_bytes': disk_io.write_bytes if disk_io else 0
                },
                'network': {
                    'bytes_sent': network.bytes_sent,
                    'bytes_recv': network.bytes_recv,
                    'packets_sent': network.packets_sent,
                    'packets_recv': network.packets_recv
                },
                'process': {
                    'cpu_percent': current_process.cpu_percent(),
                    'memory_percent': current_process.memory_percent(),
                    'memory_info_mb': {
                        'rss': current_process.memory_info().rss / (1024**2),
                        'vms': current_process.memory_info().vms / (1024**2)
                    },
                    'num_threads': current_process.num_threads(),
                    'num_fds': current_process.num_fds() if hasattr(current_process, 'num_fds') else None
                },
                'system': {
                    'uptime_seconds': system_uptime,
                    'boot_time': psutil.boot_time()
                }
            }
        except Exception as e:
            logger.error(f"Error getting system metrics: {e}")
            return {}
    
    def get_database_metrics(self, db: Session) -> Dict[str, Any]:
        """Get comprehensive database performance metrics."""
        try:
            # Database size and table statistics
            db_stats = {}
            
            # Get table sizes
            table_sizes = {}
            for table_name in ['users', 'agents', 'conversations', 'messages', 'ecosystems', 'tasks']:
                try:
                    # Use a separate transaction for each query
                    result = db.execute(text(f"""
                        SELECT pg_size_pretty(pg_total_relation_size('{table_name}')) as size,
                               pg_total_relation_size('{table_name}') as size_bytes
                    """))
                    row = result.fetchone()
                    if row:
                        table_sizes[table_name] = {
                            'size': row[0],
                            'size_bytes': row[1]
                        }
                    db.commit()  # Commit each query separately
                except Exception as e:
                    logger.warning(f"Could not get size for table {table_name}: {e}")
                    db.rollback()  # Rollback on error
            
            # Get row counts
            row_counts = {}
            for table_name in ['users', 'agents', 'conversations', 'messages', 'ecosystems', 'tasks']:
                try:
                    result = db.execute(text(f"SELECT COUNT(*) FROM {table_name}"))
                    row_counts[table_name] = result.scalar()
                    db.commit()  # Commit each query separately
                except Exception as e:
                    logger.warning(f"Could not get row count for table {table_name}: {e}")
                    db.rollback()  # Rollback on error
            
            # Get database connection pool stats
            try:
                # Get active connections
                result = db.execute(text("""
                    SELECT count(*) as active_connections
                    FROM pg_stat_activity 
                    WHERE state = 'active'
                """))
                active_connections = result.scalar()
                db.commit()
                
                # Get max connections setting
                result = db.execute(text("SHOW max_connections"))
                max_connections = int(result.scalar())
                db.commit()
                
                pool_stats = {
                    'active_connections': active_connections,
                    'max_connections': max_connections,
                    'utilization_percent': round((active_connections / max_connections * 100), 2) if max_connections > 0 else 0
                }
            except Exception as e:
                logger.warning(f"Could not get connection pool stats: {e}")
                pool_stats = {
                    'active_connections': 0,
                    'max_connections': 0,
                    'utilization_percent': 0
                }
                db.rollback()
            
            # Get slow queries (if pg_stat_statements extension is available)
            try:
                # First check if the extension exists
                result = db.execute(text("""
                    SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements'
                """))
                extension_exists = result.scalar()
                db.commit()
                
                slow_queries = []
                if extension_exists:
                    result = db.execute(text("""
                        SELECT query, mean_time, calls
                        FROM pg_stat_statements 
                        ORDER BY mean_time DESC 
                        LIMIT 5
                    """))
                    slow_queries = [{'query': row[0], 'mean_time': row[1], 'calls': row[2]} 
                                  for row in result.fetchall()]
                    db.commit()
            except Exception as e:
                logger.warning(f"Could not get slow queries: {e}")
                slow_queries = []
                db.rollback()
            
            # Get database size
            try:
                result = db.execute(text("""
                    SELECT pg_size_pretty(pg_database_size(current_database())) as db_size,
                           pg_database_size(current_database()) as db_size_bytes
                """))
                row = result.fetchone()
                db_size = row[0] if row else "Unknown"
                db_size_bytes = row[1] if row else 0
                db.commit()
            except Exception as e:
                logger.warning(f"Could not get database size: {e}")
                db_size = "Unknown"
                db_size_bytes = 0
                db.rollback()
            
            # Count active ecosystem database configs
            from modules.models import EcosystemDatabaseConfig
            try:
                active_db_configs = db.query(EcosystemDatabaseConfig).filter(
                    EcosystemDatabaseConfig.is_active == True
                ).count()
                db.commit()
            except Exception as e:
                logger.warning(f"Could not count ecosystem database configs: {e}")
                active_db_configs = 0
                db.rollback()
            
            return {
                'table_sizes': table_sizes,
                'row_counts': row_counts,
                'pool_stats': pool_stats,
                'active_connections': pool_stats['active_connections'],  # Backward compat
                'slow_queries': slow_queries,
                'database_size': db_size,
                'database_size_bytes': db_size_bytes,
                'total_tables': len(table_sizes),
                'total_rows': sum(row_counts.values()) if row_counts else 0,
                'ecosystem_database_count': active_db_configs
            }
        except Exception as e:
            logger.error(f"Error getting database metrics: {e}")
            return {}
    
    def get_application_metrics(self, db: Session) -> Dict[str, Any]:
        """Get application-specific metrics."""
        try:
            # Recent activity (last 24 hours)
            cutoff_time = datetime.now(timezone.utc) - timedelta(hours=24)
            
            # Message activity
            try:
                recent_messages = db.query(Message).filter(
                    Message.created_at >= cutoff_time
                ).count()
                db.commit()
            except Exception as e:
                logger.warning(f"Could not get recent messages count: {e}")
                recent_messages = 0
                db.rollback()
            
            # Conversation activity
            try:
                recent_conversations = db.query(Conversation).filter(
                    Conversation.created_at >= cutoff_time
                ).count()
                db.commit()
            except Exception as e:
                logger.warning(f"Could not get recent conversations count: {e}")
                recent_conversations = 0
                db.rollback()
            
            # User activity
            try:
                recent_users = db.query(User).filter(
                    User.created_at >= cutoff_time
                ).count()
                db.commit()
            except Exception as e:
                logger.warning(f"Could not get recent users count: {e}")
                recent_users = 0
                db.rollback()
            
            # Agent activity
            try:
                recent_agents = db.query(Agent).filter(
                    Agent.created_at >= cutoff_time
                ).count()
                db.commit()
            except Exception as e:
                logger.warning(f"Could not get recent agents count: {e}")
                recent_agents = 0
                db.rollback()
            
            # Calculate response time from recent messages
            try:
                recent_messages_with_timing = db.query(Message).filter(
                    Message.created_at >= cutoff_time,
                    Message.response_time_ms.isnot(None)
                ).all()
                db.commit()
            except Exception as e:
                logger.warning(f"Could not get recent messages with timing: {e}")
                recent_messages_with_timing = []
                db.rollback()
            
            total_response_time = 0
            response_time_count = 0
            
            for message in recent_messages_with_timing:
                if message.response_time_ms:
                    try:
                        response_time = float(message.response_time_ms)
                        total_response_time += response_time
                        response_time_count += 1
                    except (ValueError, TypeError):
                        continue
            
            avg_response_time = total_response_time / response_time_count if response_time_count > 0 else 0
            
            # Error rate calculation (from logs)
            error_rate = self._calculate_error_rate()
            
            # Get totals with separate transactions
            try:
                total_users = db.query(User).count()
                db.commit()
            except Exception as e:
                logger.warning(f"Could not get total users: {e}")
                total_users = 0
                db.rollback()
            
            try:
                total_agents = db.query(Agent).count()
                db.commit()
            except Exception as e:
                logger.warning(f"Could not get total agents: {e}")
                total_agents = 0
                db.rollback()
            
            try:
                total_conversations = db.query(Conversation).count()
                db.commit()
            except Exception as e:
                logger.warning(f"Could not get total conversations: {e}")
                total_conversations = 0
                db.rollback()
            
            try:
                total_messages = db.query(Message).count()
                db.commit()
            except Exception as e:
                logger.warning(f"Could not get total messages: {e}")
                total_messages = 0
                db.rollback()
            
            try:
                total_ecosystems = db.query(Ecosystem).count()
                db.commit()
            except Exception as e:
                logger.warning(f"Could not get total ecosystems: {e}")
                total_ecosystems = 0
                db.rollback()
            
            try:
                active_conversations = db.query(Conversation).filter(
                    Conversation.status == 'active'
                ).count()
                db.commit()
            except Exception as e:
                logger.warning(f"Could not get active conversations: {e}")
                active_conversations = 0
                db.rollback()
            
            return {
                'activity_24h': {
                    'messages': recent_messages,
                    'conversations': recent_conversations,
                    'users': recent_users,
                    'agents': recent_agents
                },
                'performance': {
                    'avg_response_time_ms': avg_response_time,
                    'error_rate_percent': error_rate,
                    'active_conversations': active_conversations
                },
                'totals': {
                    'total_users': total_users,
                    'total_agents': total_agents,
                    'total_conversations': total_conversations,
                    'total_messages': total_messages,
                    'total_ecosystems': total_ecosystems
                }
            }
        except Exception as e:
            logger.error(f"Error getting application metrics: {e}")
            return {}
    
    def _calculate_error_rate(self) -> float:
        """Calculate error rate from log files."""
        try:
            log_file_path = os.path.join("logs", "app.log")
            if not os.path.exists(log_file_path):
                return 0.0
            
            with open(log_file_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
            
            total_lines = len(lines)
            error_lines = sum(1 for line in lines if "ERROR" in line)
            
            return (error_lines / total_lines * 100) if total_lines > 0 else 0.0
        except Exception as e:
            logger.error(f"Error calculating error rate: {e}")
            return 0.0
    
    def get_comprehensive_metrics(self) -> Dict[str, Any]:
        """Get all system metrics in one call."""
        try:
            db = SessionLocal()
            
            system_metrics = self.get_system_metrics()
            database_metrics = self.get_database_metrics(db)
            application_metrics = self.get_application_metrics(db)
            
            # Calculate overall health status
            health_status = self._calculate_health_status(system_metrics, database_metrics, application_metrics)
            
            # Store in history
            timestamp = datetime.now(timezone.utc)
            metrics_entry = {
                'timestamp': timestamp,
                'system': system_metrics,
                'database': database_metrics,
                'application': application_metrics,
                'health_status': health_status
            }
            
            self.metrics_history.append(metrics_entry)
            if len(self.metrics_history) > self.max_history_size:
                self.metrics_history.pop(0)
            
            db.close()
            
            return {
                'timestamp': timestamp.isoformat(),
                'system': system_metrics,
                'database': database_metrics,
                'application': application_metrics,
                'health_status': health_status,
                'history_size': len(self.metrics_history)
            }
        except Exception as e:
            logger.error(f"Error getting comprehensive metrics: {e}")
            return {}
    
    def _calculate_health_status(self, system: Dict, database: Dict, application: Dict) -> str:
        """Calculate overall system health status."""
        try:
            issues = []
            
            # Check CPU usage
            if system.get('cpu', {}).get('usage_percent', 0) > 90:
                issues.append('high_cpu')
            
            # Check memory usage
            if system.get('memory', {}).get('usage_percent', 0) > 90:
                issues.append('high_memory')
            
            # Check disk usage
            if system.get('disk', {}).get('usage_percent', 0) > 90:
                issues.append('high_disk')
            
            # Check database connections
            if database.get('active_connections', 0) > 50:
                issues.append('high_db_connections')
            
            # Check error rate
            if application.get('performance', {}).get('error_rate_percent', 0) > 5:
                issues.append('high_error_rate')
            
            # Check response time
            if application.get('performance', {}).get('avg_response_time_ms', 0) > 5000:
                issues.append('slow_response_time')
            
            if not issues:
                return 'healthy'
            elif len(issues) <= 2:
                return 'warning'
            else:
                return 'error'
        except Exception as e:
            logger.error(f"Error calculating health status: {e}")
            return 'unknown'

# Global instance
_platform_monitor = None

def get_platform_monitor():
    """Get the global platform monitor instance."""
    global _platform_monitor
    if _platform_monitor is None:
        _platform_monitor = PlatformMonitor()
    return _platform_monitor


# Backwards compatibility aliases
SystemMonitor = PlatformMonitor
_system_monitor = _platform_monitor
get_system_monitor = get_platform_monitor