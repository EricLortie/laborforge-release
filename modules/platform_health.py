# modules/system_health.py

import logging
import time
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple
from sqlalchemy import func, and_, desc
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import Message, Conversation, Agent, User, Ecosystem, UserEcosystemMembership

logger = logging.getLogger(__name__)

def get_recent_log_entries(limit: int = 1000) -> List[Dict]:
    """Get recent log entries from the actual log file for error rate calculation."""
    try:
        # Read from the actual log file
        log_file_path = os.path.join("logs", "app.log")
        
        if not os.path.exists(log_file_path):
            logger.warning(f"Log file not found: {log_file_path}")
            return []
        
        # Use a more efficient approach to read only the last N lines
        log_entries = []
        cutoff_time = datetime.now(timezone.utc) - timedelta(hours=24)  # Last 24 hours
        
        try:
            with open(log_file_path, "r", encoding="utf-8") as f:
                # Read the file in chunks from the end
                f.seek(0, 2)  # Go to end of file
                file_size = f.tell()
                
                # Start from the end and work backwards
                chunk_size = 8192  # 8KB chunks
                position = file_size
                lines_found = 0
                buffer = ""
                
                while position > 0 and lines_found < limit * 2:  # Get extra lines to account for filtering
                    # Calculate how much to read
                    read_size = min(chunk_size, position)
                    position -= read_size
                    
                    # Seek to position and read chunk
                    f.seek(position)
                    chunk = f.read(read_size)
                    buffer = chunk + buffer
                    
                    # Process complete lines from the end
                    lines = buffer.split('\n')
                    buffer = lines[0]  # Keep incomplete line in buffer
                    
                    # Process lines from end to beginning
                    for line in reversed(lines[1:]):
                        if lines_found >= limit * 2:
                            break
                            
                        line = line.strip()
                        if not line:
                            continue
                        
                        # Skip lines that don't look like JSON
                        if not line.startswith('{'):
                            continue
                        
                        try:
                            # Parse JSON log entry
                            log_data = json.loads(line)
                            
                            # Ensure log_data is a dictionary
                            if not isinstance(log_data, dict):
                                continue
                            
                            # Skip detailed context entries
                            if log_data.get("type") == "detailed_context":
                                continue
                            
                            # Extract timestamp
                            timestamp_str = log_data.get("timestamp", "")
                            if not timestamp_str:
                                continue
                            
                            # Parse timestamp
                            try:
                                timestamp = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
                                if timestamp < cutoff_time:
                                    continue
                            except (ValueError, TypeError):
                                continue
                            
                            # Extract level and message
                            level = log_data.get("level", "INFO")
                            message = log_data.get("error_message", log_data.get("message", ""))
                            
                            # Convert numeric level to string if needed
                            if isinstance(level, int):
                                level_map = {
                                    10: "DEBUG",
                                    20: "INFO", 
                                    30: "WARNING",
                                    40: "ERROR",
                                    50: "CRITICAL"
                                }
                                level = level_map.get(level, "INFO")
                            elif isinstance(level, str):
                                level = level.upper()
                            else:
                                level = "INFO"
                            
                            log_entries.append({
                                'timestamp': timestamp_str,
                                'level': level,
                                'message': message,
                                'data': log_data
                            })
                            
                            lines_found += 1
                            
                        except (json.JSONDecodeError, KeyError, ValueError, AttributeError):
                            # Skip lines that can't be parsed as JSON or don't have required fields
                            continue
                
                # Reverse to get chronological order
                log_entries.reverse()
                
                # Limit to requested number
                return log_entries[:limit]
                
        except Exception as e:
            logger.error(f"Error reading log file: {e}")
            return []
        
    except Exception as e:
        logger.error(f"Error reading log entries: {e}")
        return []

class PlatformHealthCalculator:
    """Calculate real platform health metrics from logs and database data."""
    
    def __init__(self):
        self.db = SessionLocal()
    
    def __del__(self):
        if hasattr(self, 'db'):
            self.db.close()
    
    def calculate_uptime(self, hours: int = 24) -> Optional[float]:
        """Real uptime is not measured here — return ``None`` ('unknown').

        This previously *fabricated* an uptime percentage from recent
        activity volume (more conversations => "99.5%"). That is not a
        measurement of availability at all: it reported high uptime whenever
        the platform was merely busy and a low number when it was quiet, with
        zero relationship to whether anything was actually down. Honest-by-
        default: this calculator does not track availability, so it returns
        ``None`` rather than a plausible-looking lie. Live liveness is at
        /api/health/deep; durable availability tracking is a follow-up.
        (Phase 1)
        """
        return None
    
    def calculate_average_response_time(self, hours: int = 24) -> Optional[float]:
        """Average request latency from the log source, or ``None`` if unknown.

        Reads structured performance lines from ``logs/app.log``. In the
        containerized deployment logs go to stdout + the ``log_entries`` table,
        not that file, so there are usually zero samples here. Honest-by-
        default: zero samples means we *don't know* the latency, so return
        ``None`` rather than ``0.0`` (which reads as "instant / perfectly
        healthy"). Wiring this to the ``log_entries`` table is a follow-up.
        (Phase 1)
        """
        try:
            # Get recent log entries that contain performance data
            log_entries = get_recent_log_entries(limit=1000)

            if not log_entries:
                return None

            total_response_time = 0
            count = 0
            
            for entry in log_entries:
                # Look for performance entries with duration data
                if entry.get('level', '').upper() == 'INFO':
                    message = entry.get('message', '')
                    if 'Performance:' in message and 'GET' in message:
                        # Extract duration from log data
                        data = entry.get('data', {})
                        duration = data.get('duration')
                        if duration:
                            try:
                                # Convert duration to milliseconds if it's in seconds
                                if isinstance(duration, str):
                                    if 'ms' in duration:
                                        response_time = float(duration.replace('ms', ''))
                                    else:
                                        response_time = float(duration) * 1000
                                else:
                                    response_time = float(duration)
                                
                                total_response_time += response_time
                                count += 1
                            except (ValueError, TypeError):
                                continue
            
            if count > 0:
                return total_response_time / count
            else:
                return None

        except Exception as e:
            logger.error(f"Error calculating average response time: {e}")
            return None

    def calculate_error_rate(self, hours: int = 24) -> Optional[float]:
        """Error rate (%) from the log source, or ``None`` if unknown.

        Same caveat as :meth:`calculate_average_response_time`: this reads
        ``logs/app.log``, which is empty in the containerized deployment
        (logs go to stdout + the ``log_entries`` table). Zero samples means
        we cannot compute an error rate, so return ``None`` — NOT ``0.0``,
        which would read as "no errors / perfectly healthy" and is the exact
        false-green this pass exists to kill. (Phase 1)
        """
        try:
            # Get recent log entries from the actual log file
            log_entries = get_recent_log_entries(limit=1000)

            logger.info(f"Found {len(log_entries)} log entries for error rate calculation")

            if not log_entries:
                logger.warning("No log entries found for error rate calculation")
                return None

            total_requests = 0
            error_count = 0

            for entry in log_entries:
                total_requests += 1

                # Check if this is an error
                if entry.get('level', '').upper() in ['ERROR', 'CRITICAL']:
                    error_count += 1
                    logger.debug(f"Found error: {entry.get('message', 'No message')}")

            if total_requests > 0:
                error_rate = (error_count / total_requests) * 100
                logger.info(f"Error rate calculation: {error_count} errors out of {total_requests} total requests = {error_rate:.2f}%")
                return error_rate
            else:
                logger.warning("No valid requests found for error rate calculation")
                return None

        except Exception as e:
            logger.error(f"Error calculating error rate: {e}")
            return None
    
    def calculate_system_health_status(self, ecosystem_id: Optional[int] = None) -> Dict:
        """Calculate comprehensive system health status.

        Honest-by-default: status is only asserted from metrics we actually
        measured. When the underlying metrics are unknown (``None`` — the
        normal case in this deployment, where the log-file source is empty),
        the status is ``'unknown'``, never a default ``'healthy'`` derived
        from structurally-zero data. (Phase 1)
        """
        try:
            logger.info(f"Calculating system health for ecosystem_id: {ecosystem_id}")

            # Calculate base metrics (any may be None == "not measured")
            uptime = self.calculate_uptime()
            avg_response_time = self.calculate_average_response_time()
            error_rate = self.calculate_error_rate()

            # Determine health status ONLY from metrics we actually have.
            if error_rate is None and avg_response_time is None:
                # No real signal — don't claim health.
                health_status = 'unknown'
            else:
                health_status = 'healthy'
                er = error_rate if error_rate is not None else 0.0
                rt = avg_response_time if avg_response_time is not None else 0.0
                if er > 5.0 or rt > 1000:
                    health_status = 'error'
                elif er > 2.0 or rt > 500:
                    health_status = 'warning'

            def _fmt(v, unit):
                return f"{v:.1f}{unit}" if v is not None else "unknown"
            logger.info(
                "System health status: %s (uptime: %s, response_time: %s, error_rate: %s)",
                health_status, _fmt(uptime, "%"), _fmt(avg_response_time, "ms"), _fmt(error_rate, "%"),
            )

            # Calculate ecosystem-specific metrics if provided
            ecosystem_metrics = {}
            if ecosystem_id:
                ecosystem_metrics = self.calculate_ecosystem_health(ecosystem_id)

            return {
                'status': health_status,
                'uptime': uptime,
                'average_response_time': avg_response_time,
                'error_rate': error_rate,
                'last_updated': datetime.now(timezone.utc).isoformat(),
                'ecosystem_metrics': ecosystem_metrics
            }

        except Exception as e:
            logger.error(f"Error calculating system health: {e}")
            # A crash is not health — report 'unknown', not 'warning'/zeros.
            return {
                'status': 'unknown',
                'uptime': None,
                'average_response_time': None,
                'error_rate': None,
                'last_updated': datetime.now(timezone.utc).isoformat(),
                'ecosystem_metrics': {},
                'error': str(e),
            }
    
    def calculate_ecosystem_health(self, ecosystem_id: int) -> Dict:
        """Calculate health metrics for a specific ecosystem."""
        try:
            # Get ecosystem-specific data
            ecosystem = self.db.query(Ecosystem).filter_by(id=ecosystem_id).first()
            if not ecosystem:
                return {}
            
            # Count ecosystem-specific metrics
            agent_count = self.db.query(Agent).filter_by(ecosystem_id=ecosystem_id).count()
            conversation_count = self.db.query(Conversation).filter_by(ecosystem_id=ecosystem_id).count()
            user_count = self.db.query(UserEcosystemMembership).filter_by(ecosystem_id=ecosystem_id).count()
            
            # Calculate ecosystem-specific response times
            ecosystem_messages = self.db.query(Message).join(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id
            ).all()
            
            total_response_time = 0
            count = 0
            
            for message in ecosystem_messages:
                if message.response_time_ms is not None:  # Use the actual column
                    try:
                        response_time = float(message.response_time_ms)
                        total_response_time += response_time
                        count += 1
                    except (ValueError, TypeError):
                        continue
            
            ecosystem_avg_response_time = total_response_time / count if count > 0 else 0.0  # Return 0 instead of hardcoded fallback
            
            return {
                'ecosystem_id': ecosystem_id,
                'ecosystem_name': ecosystem.name,
                'agent_count': agent_count,
                'conversation_count': conversation_count,
                'user_count': user_count,
                'average_response_time': ecosystem_avg_response_time
            }
            
        except Exception as e:
            logger.error(f"Error calculating ecosystem health: {e}")
            return {}
    
    def get_platform_health_summary(self) -> Dict:
        """Get comprehensive platform health summary for admin dashboard."""
        try:
            # Calculate overall system health
            system_health = self.calculate_system_health_status()
            
            # Get platform-wide metrics
            total_ecosystems = self.db.query(Ecosystem).count()
            active_ecosystems = self.db.query(Ecosystem).filter_by(is_active=True).count()
            total_users = self.db.query(User).count()
            total_agents = self.db.query(Agent).count()
            total_conversations = self.db.query(Conversation).count()
            
            # Calculate resource usage (simplified)
            database_usage = min((total_conversations / 1000) * 100, 95.0)  # Simplified calculation
            storage_usage = min((total_users / 100) * 100, 90.0)  # Simplified calculation
            api_call_volume = total_conversations * 2  # Estimate based on conversations
            
            return {
                'system_health': system_health,
                'platform_metrics': {
                    'total_ecosystems': total_ecosystems,
                    'active_ecosystems': active_ecosystems,
                    'total_users': total_users,
                    'total_agents': total_agents,
                    'total_conversations': total_conversations,
                    'database_usage': database_usage,
                    'storage_usage': storage_usage,
                    'api_call_volume': api_call_volume
                }
            }
            
        except Exception as e:
            logger.error(f"Error getting platform health summary: {e}")
            # A crash is not health — 'unknown', not 'warning'/zeros. (Phase 1)
            return {
                'system_health': {
                    'status': 'unknown',
                    'uptime': None,
                    'average_response_time': None,
                    'error_rate': None,
                    'last_updated': datetime.now(timezone.utc).isoformat(),
                    'error': str(e),
                },
                'platform_metrics': {
                    'total_ecosystems': 0,
                    'active_ecosystems': 0,
                    'total_users': 0,
                    'total_agents': 0,
                    'total_conversations': 0,
                    'database_usage': 0.0,
                    'storage_usage': 0.0,
                    'api_call_volume': 0
                }
            }

# Global instance - lazy loaded
_platform_health_calculator = None

def get_platform_health_calculator():
    """Get the global platform health calculator instance (lazy loaded)."""
    global _platform_health_calculator
    if _platform_health_calculator is None:
        _platform_health_calculator = PlatformHealthCalculator()
    return _platform_health_calculator


# Backwards compatibility aliases
SystemHealthCalculator = PlatformHealthCalculator
_system_health_calculator = _platform_health_calculator
get_system_health_calculator = get_platform_health_calculator