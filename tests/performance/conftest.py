# Performance test conftest.py - Setup for load and stress testing
# Focuses on monitoring and metrics collection

import pytest
import os
import time
import psutil
from pathlib import Path

# Set up test environment
os.environ["TEST_MODE"] = "true"
os.environ["PERFORMANCE_TESTING"] = "true"

@pytest.fixture(scope="session")
def performance_monitor():
    """Monitor system performance during tests."""
    class PerformanceMonitor:
        def __init__(self):
            self.start_time = None
            self.start_memory = None
            self.metrics = []
        
        def start(self):
            """Start monitoring."""
            self.start_time = time.time()
            self.start_memory = psutil.virtual_memory()
            return self
        
        def checkpoint(self, label):
            """Record a performance checkpoint."""
            current_time = time.time()
            current_memory = psutil.virtual_memory()
            
            metric = {
                'label': label,
                'timestamp': current_time,
                'elapsed': current_time - self.start_time if self.start_time else 0,
                'memory_used_gb': (current_memory.used - self.start_memory.used) / (1024**3) if self.start_memory else 0,
                'memory_percent': current_memory.percent,
                'cpu_percent': psutil.cpu_percent()
            }
            
            self.metrics.append(metric)
            return metric
        
        def get_summary(self):
            """Get performance summary."""
            if not self.metrics:
                return {}
            
            return {
                'total_duration': self.metrics[-1]['elapsed'],
                'peak_memory_gb': max(m['memory_used_gb'] for m in self.metrics),
                'avg_cpu_percent': sum(m['cpu_percent'] for m in self.metrics) / len(self.metrics),
                'checkpoints': len(self.metrics)
            }
    
    return PerformanceMonitor()

@pytest.fixture
def load_test_config():
    """Configuration for load tests."""
    return {
        'concurrent_users': 10,
        'ramp_up_time': 30,  # seconds
        'test_duration': 300,  # seconds
        'think_time': 1,  # seconds between requests
        'target_rps': 100  # requests per second
    }

@pytest.fixture
def stress_test_config():
    """Configuration for stress tests."""
    return {
        'start_users': 10,
        'max_users': 100,
        'ramp_up_time': 60,  # seconds
        'hold_time': 120,  # seconds at max load
        'ramp_down_time': 60,  # seconds
        'target_rps': 200
    }

@pytest.fixture(autouse=True)
def performance_logging(performance_monitor):
    """Automatically log performance metrics."""
    performance_monitor.start()
    yield
    summary = performance_monitor.get_summary()
    print(f"\nPerformance Summary: {summary}") 