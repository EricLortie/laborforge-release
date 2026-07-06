#!/usr/bin/env python3
"""
Audit security logs for suspicious activity.

Usage:
    python scripts/security/audit_security_logs.py --since "2025-01-01"
    python scripts/security/audit_security_logs.py --since "24 hours ago"
    python scripts/security/audit_security_logs.py --user-id 123
"""

import argparse
import sys
import json
from datetime import datetime, timedelta
from pathlib import Path
from collections import defaultdict
from typing import Dict, List, Any

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from modules.database import SessionLocal


def parse_time_string(time_str: str) -> datetime:
    """Parse time string to datetime"""
    if time_str == "today":
        return datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    elif "hours ago" in time_str:
        hours = int(time_str.split()[0])
        return datetime.utcnow() - timedelta(hours=hours)
    elif "days ago" in time_str:
        days = int(time_str.split()[0])
        return datetime.utcnow() - timedelta(days=days)
    else:
        # Try parsing as ISO format
        return datetime.fromisoformat(time_str)


def analyze_failed_logins(logs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Analyze failed login attempts"""
    failed_by_ip = defaultdict(int)
    failed_by_email = defaultdict(int)
    suspicious_ips = []
    
    for log in logs:
        if log.get('event_type') == 'failed_login':
            ip = log.get('ip_address', 'unknown')
            email = log.get('email', 'unknown')
            
            failed_by_ip[ip] += 1
            failed_by_email[email] += 1
            
            # Flag suspicious IPs (>5 failures)
            if failed_by_ip[ip] > 5 and ip not in suspicious_ips:
                suspicious_ips.append(ip)
    
    return {
        'total_failed_logins': len(logs),
        'failed_by_ip': dict(sorted(failed_by_ip.items(), key=lambda x: x[1], reverse=True)[:10]),
        'failed_by_email': dict(sorted(failed_by_email.items(), key=lambda x: x[1], reverse=True)[:10]),
        'suspicious_ips': suspicious_ips,
    }


def analyze_api_usage(logs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Analyze API usage patterns"""
    requests_by_ip = defaultdict(int)
    requests_by_user = defaultdict(int)
    unusual_patterns = []
    
    for log in logs:
        if log.get('event_type') == 'api_request':
            ip = log.get('ip_address', 'unknown')
            user_id = log.get('user_id')
            
            requests_by_ip[ip] += 1
            if user_id:
                requests_by_user[user_id] += 1
            
            # Flag unusual patterns (>1000 requests/hour from single IP)
            if requests_by_ip[ip] > 1000:
                unusual_patterns.append({
                    'ip': ip,
                    'requests': requests_by_ip[ip],
                    'type': 'high_volume'
                })
    
    return {
        'total_requests': len(logs),
        'top_ips': dict(sorted(requests_by_ip.items(), key=lambda x: x[1], reverse=True)[:10]),
        'top_users': dict(sorted(requests_by_user.items(), key=lambda x: x[1], reverse=True)[:10]),
        'unusual_patterns': unusual_patterns,
    }


def analyze_data_access(logs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Analyze data access patterns"""
    access_by_user = defaultdict(int)
    sensitive_access = []
    
    for log in logs:
        if log.get('event_type') == 'data_access':
            user_id = log.get('user_id')
            resource = log.get('resource')
            is_sensitive = log.get('is_sensitive', False)
            
            if user_id:
                access_by_user[user_id] += 1
            
            if is_sensitive:
                sensitive_access.append({
                    'user_id': user_id,
                    'resource': resource,
                    'timestamp': log.get('timestamp')
                })
    
    return {
        'total_accesses': len(logs),
        'access_by_user': dict(sorted(access_by_user.items(), key=lambda x: x[1], reverse=True)[:10]),
        'sensitive_access_count': len(sensitive_access),
        'sensitive_accesses': sensitive_access[:20],  # Last 20
    }


def generate_security_report(since: datetime, user_id: int = None) -> Dict[str, Any]:
    """Generate comprehensive security report"""
    db = SessionLocal()
    
    try:
        # Query security logs (pseudo-code - adjust based on actual log storage)
        # In production, this would query from database or log aggregation system
        logs = []
        
        # Read from log file as example
        log_file = Path('logs/security.log')
        if log_file.exists():
            with open(log_file, 'r') as f:
                for line in f:
                    try:
                        log_entry = json.loads(line.strip())
                        log_time = datetime.fromisoformat(log_entry.get('timestamp', ''))
                        
                        if log_time >= since:
                            if user_id is None or log_entry.get('user_id') == user_id:
                                logs.append(log_entry)
                    except (json.JSONDecodeError, ValueError):
                        continue
        
        # Analyze logs
        failed_logins = [log for log in logs if log.get('event_type') == 'failed_login']
        api_requests = [log for log in logs if log.get('event_type') == 'api_request']
        data_accesses = [log for log in logs if log.get('event_type') == 'data_access']
        
        report = {
            'report_date': datetime.utcnow().isoformat(),
            'period_start': since.isoformat(),
            'period_end': datetime.utcnow().isoformat(),
            'user_filter': user_id,
            'summary': {
                'total_events': len(logs),
                'failed_logins': len(failed_logins),
                'api_requests': len(api_requests),
                'data_accesses': len(data_accesses),
            },
            'failed_login_analysis': analyze_failed_logins(failed_logins),
            'api_usage_analysis': analyze_api_usage(api_requests),
            'data_access_analysis': analyze_data_access(data_accesses),
        }
        
        return report
        
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description='Audit security logs')
    parser.add_argument('--since', required=True, help='Start time (e.g., "24 hours ago", "today", ISO format)')
    parser.add_argument('--user-id', type=int, help='Filter by user ID')
    parser.add_argument('--output', help='Output file path (JSON format)')
    parser.add_argument('--format', choices=['json', 'text'], default='text')
    args = parser.parse_args()
    
    # Parse time
    try:
        since = parse_time_string(args.since)
    except Exception as e:
        print(f"❌ Error parsing time: {e}")
        return 1
    
    print(f"🔍 Auditing security logs since {since.isoformat()}...")
    
    # Generate report
    report = generate_security_report(since, args.user_id)
    
    # Output
    if args.format == 'json':
        output = json.dumps(report, indent=2)
    else:
        # Text format
        output = f"""
=== SECURITY AUDIT REPORT ===
Period: {report['period_start']} to {report['period_end']}
User Filter: {report['user_filter'] or 'All users'}

SUMMARY
-------
Total Events: {report['summary']['total_events']}
Failed Logins: {report['summary']['failed_logins']}
API Requests: {report['summary']['api_requests']}
Data Accesses: {report['summary']['data_accesses']}

FAILED LOGIN ANALYSIS
---------------------
Total Failed Logins: {report['failed_login_analysis']['total_failed_logins']}
Suspicious IPs: {len(report['failed_login_analysis']['suspicious_ips'])}
{chr(10).join([f"  - {ip}" for ip in report['failed_login_analysis']['suspicious_ips'][:5]])}

Top Failed Login IPs:
{chr(10).join([f"  - {ip}: {count} attempts" for ip, count in list(report['failed_login_analysis']['failed_by_ip'].items())[:5]])}

API USAGE ANALYSIS
------------------
Total API Requests: {report['api_usage_analysis']['total_requests']}
Unusual Patterns: {len(report['api_usage_analysis']['unusual_patterns'])}

DATA ACCESS ANALYSIS
-------------------
Total Data Accesses: {report['data_access_analysis']['total_accesses']}
Sensitive Data Accesses: {report['data_access_analysis']['sensitive_access_count']}

=== END REPORT ===
"""
    
    if args.output:
        with open(args.output, 'w') as f:
            f.write(output)
        print(f"✅ Report saved to {args.output}")
    else:
        print(output)
    
    # Alert on critical findings
    if report['failed_login_analysis']['suspicious_ips']:
        print("\n⚠️  WARNING: Suspicious IPs detected!")
        print("Consider blocking these IPs or investigating further.")
    
    if report['api_usage_analysis']['unusual_patterns']:
        print("\n⚠️  WARNING: Unusual API usage patterns detected!")
        print("Consider rate limiting or investigating potential abuse.")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
