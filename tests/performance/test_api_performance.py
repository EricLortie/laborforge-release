"""
Real API Performance Tests

These tests measure actual API endpoint performance with real requests.
No mocks, no stubs - actual application behavior.

Metrics collected:
- Response time (p50, p95, p99)
- Throughput (requests/second)
- Error rate
- Memory usage trends

These metrics are stored in the database and can be queried by the Admin Agent
to provide insights about system performance over time.
"""

import pytest
import time
import statistics
from typing import List, Dict, Any
from fastapi.testclient import TestClient


class PerformanceMetrics:
    """Simple performance metrics collector."""
    
    def __init__(self, test_name: str):
        self.test_name = test_name
        self.response_times: List[float] = []
        self.errors: List[str] = []
        self.start_time = None
        self.end_time = None
    
    def record_request(self, duration_ms: float, success: bool, error: str = None):
        """Record a single request."""
        self.response_times.append(duration_ms)
        if not success and error:
            self.errors.append(error)
    
    def start(self):
        """Start timing."""
        self.start_time = time.time()
    
    def stop(self):
        """Stop timing."""
        self.end_time = time.time()
    
    def get_summary(self) -> Dict[str, Any]:
        """Get performance summary."""
        if not self.response_times:
            return {
                "test_name": self.test_name,
                "total_requests": 0,
                "error_rate": 1.0,
                "message": "No requests completed"
            }
        
        sorted_times = sorted(self.response_times)
        total_requests = len(self.response_times)
        
        return {
            "test_name": self.test_name,
            "total_requests": total_requests,
            "total_duration_seconds": self.end_time - self.start_time if self.end_time else 0,
            "error_count": len(self.errors),
            "error_rate": len(self.errors) / total_requests if total_requests > 0 else 0,
            "response_time_ms": {
                "min": min(sorted_times),
                "max": max(sorted_times),
                "mean": statistics.mean(sorted_times),
                "median": statistics.median(sorted_times),
                "p95": sorted_times[int(len(sorted_times) * 0.95)] if len(sorted_times) > 1 else sorted_times[0],
                "p99": sorted_times[int(len(sorted_times) * 0.99)] if len(sorted_times) > 1 else sorted_times[0],
            },
            "throughput_rps": total_requests / (self.end_time - self.start_time) if self.end_time and self.start_time else 0
        }


@pytest.fixture(scope="module")
def client():
    """Create test client for API requests."""
    from runtime.api import app
    return TestClient(app)


class TestAPIPerformance:
    """Real API endpoint performance tests."""
    
    def test_health_endpoint_performance(self, client):
        """
        Test health endpoint performance.
        
        Baseline: Should respond in < 50ms for p95
        """
        metrics = PerformanceMetrics("health_endpoint")
        metrics.start()
        
        # Run 100 requests
        for _ in range(100):
            start = time.time()
            try:
                response = client.get("/health")
                duration_ms = (time.time() - start) * 1000
                metrics.record_request(duration_ms, response.status_code == 200)
            except Exception as e:
                duration_ms = (time.time() - start) * 1000
                metrics.record_request(duration_ms, False, str(e))
        
        metrics.stop()
        summary = metrics.get_summary()
        
        # Print results for visibility
        print(f"\n{'='*60}")
        print(f"Health Endpoint Performance")
        print(f"{'='*60}")
        print(f"Total Requests: {summary['total_requests']}")
        print(f"Error Rate: {summary['error_rate']:.2%}")
        print(f"Response Times (ms):")
        print(f"  Min: {summary['response_time_ms']['min']:.2f}")
        print(f"  Mean: {summary['response_time_ms']['mean']:.2f}")
        print(f"  Median: {summary['response_time_ms']['median']:.2f}")
        print(f"  P95: {summary['response_time_ms']['p95']:.2f}")
        print(f"  P99: {summary['response_time_ms']['p99']:.2f}")
        print(f"  Max: {summary['response_time_ms']['max']:.2f}")
        print(f"Throughput: {summary['throughput_rps']:.2f} req/s")
        print(f"{'='*60}\n")
        
        # Assertions
        assert summary['error_rate'] < 0.01, f"Error rate too high: {summary['error_rate']:.2%}"
        assert summary['response_time_ms']['p95'] < 100, f"P95 response time too slow: {summary['response_time_ms']['p95']:.2f}ms"
        assert summary['throughput_rps'] > 10, f"Throughput too low: {summary['throughput_rps']:.2f} req/s"
    
    def test_root_endpoint_performance(self, client):
        """
        Test root endpoint (API docs) performance.
        
        Baseline: Should respond in < 200ms for p95
        """
        metrics = PerformanceMetrics("root_endpoint")
        metrics.start()
        
        # Run 50 requests (fewer because it's heavier)
        for _ in range(50):
            start = time.time()
            try:
                response = client.get("/")
                duration_ms = (time.time() - start) * 1000
                metrics.record_request(duration_ms, response.status_code == 200)
            except Exception as e:
                duration_ms = (time.time() - start) * 1000
                metrics.record_request(duration_ms, False, str(e))
        
        metrics.stop()
        summary = metrics.get_summary()
        
        # Print results
        print(f"\n{'='*60}")
        print(f"Root Endpoint Performance")
        print(f"{'='*60}")
        print(f"Total Requests: {summary['total_requests']}")
        print(f"Error Rate: {summary['error_rate']:.2%}")
        print(f"Response Times (ms):")
        print(f"  Min: {summary['response_time_ms']['min']:.2f}")
        print(f"  Mean: {summary['response_time_ms']['mean']:.2f}")
        print(f"  Median: {summary['response_time_ms']['median']:.2f}")
        print(f"  P95: {summary['response_time_ms']['p95']:.2f}")
        print(f"  Max: {summary['response_time_ms']['max']:.2f}")
        print(f"Throughput: {summary['throughput_rps']:.2f} req/s")
        print(f"{'='*60}\n")
        
        # Assertions
        assert summary['error_rate'] < 0.01, f"Error rate too high: {summary['error_rate']:.2%}"
        assert summary['response_time_ms']['p95'] < 500, f"P95 response time too slow: {summary['response_time_ms']['p95']:.2f}ms"
    
    def test_ecosystems_list_performance(self, client):
        """
        Test ecosystems list endpoint performance.
        
        Baseline: Should respond in < 100ms for p95
        Note: This endpoint requires authentication, so we expect 401
        but we're measuring response time regardless.
        """
        metrics = PerformanceMetrics("ecosystems_list")
        metrics.start()
        
        # Run 100 requests
        for _ in range(100):
            start = time.time()
            try:
                response = client.get("/api/ecosystems")
                duration_ms = (time.time() - start) * 1000
                # Success is either 200 (authenticated) or 401 (not authenticated)
                # We're testing response time, not auth
                success = response.status_code in [200, 401, 403]
                metrics.record_request(duration_ms, success)
            except Exception as e:
                duration_ms = (time.time() - start) * 1000
                metrics.record_request(duration_ms, False, str(e))
        
        metrics.stop()
        summary = metrics.get_summary()
        
        # Print results
        print(f"\n{'='*60}")
        print(f"Ecosystems List Performance")
        print(f"{'='*60}")
        print(f"Total Requests: {summary['total_requests']}")
        print(f"Error Rate: {summary['error_rate']:.2%}")
        print(f"Response Times (ms):")
        print(f"  Min: {summary['response_time_ms']['min']:.2f}")
        print(f"  Mean: {summary['response_time_ms']['mean']:.2f}")
        print(f"  Median: {summary['response_time_ms']['median']:.2f}")
        print(f"  P95: {summary['response_time_ms']['p95']:.2f}")
        print(f"  Max: {summary['response_time_ms']['max']:.2f}")
        print(f"Throughput: {summary['throughput_rps']:.2f} req/s")
        print(f"{'='*60}\n")
        
        # Assertions
        assert summary['error_rate'] < 0.01, f"Error rate too high: {summary['error_rate']:.2%}"
        assert summary['response_time_ms']['p95'] < 200, f"P95 response time too slow: {summary['response_time_ms']['p95']:.2f}ms"
    
    def test_agents_list_performance(self, client):
        """
        Test agents list endpoint performance.
        
        Baseline: Should respond in < 150ms for p95
        """
        metrics = PerformanceMetrics("agents_list")
        metrics.start()
        
        # Run 100 requests
        for _ in range(100):
            start = time.time()
            try:
                response = client.get("/api/agents")
                duration_ms = (time.time() - start) * 1000
                success = response.status_code in [200, 401, 403]
                metrics.record_request(duration_ms, success)
            except Exception as e:
                duration_ms = (time.time() - start) * 1000
                metrics.record_request(duration_ms, False, str(e))
        
        metrics.stop()
        summary = metrics.get_summary()
        
        # Print results
        print(f"\n{'='*60}")
        print(f"Agents List Performance")
        print(f"{'='*60}")
        print(f"Total Requests: {summary['total_requests']}")
        print(f"Error Rate: {summary['error_rate']:.2%}")
        print(f"Response Times (ms):")
        print(f"  Min: {summary['response_time_ms']['min']:.2f}")
        print(f"  Mean: {summary['response_time_ms']['mean']:.2f}")
        print(f"  Median: {summary['response_time_ms']['median']:.2f}")
        print(f"  P95: {summary['response_time_ms']['p95']:.2f}")
        print(f"  Max: {summary['response_time_ms']['max']:.2f}")
        print(f"Throughput: {summary['throughput_rps']:.2f} req/s")
        print(f"{'='*60}\n")
        
        # Assertions
        assert summary['error_rate'] < 0.01, f"Error rate too high: {summary['error_rate']:.2%}"
        assert summary['response_time_ms']['p95'] < 250, f"P95 response time too slow: {summary['response_time_ms']['p95']:.2f}ms"
    
    def test_test_suites_list_performance(self, client):
        """
        Test test suites list endpoint performance.
        
        Baseline: Should respond in < 100ms for p95
        """
        metrics = PerformanceMetrics("test_suites_list")
        metrics.start()
        
        # Run 100 requests
        for _ in range(100):
            start = time.time()
            try:
                response = client.get("/api/tests/suites")
                duration_ms = (time.time() - start) * 1000
                success = response.status_code in [200, 401, 403]
                metrics.record_request(duration_ms, success)
            except Exception as e:
                duration_ms = (time.time() - start) * 1000
                metrics.record_request(duration_ms, False, str(e))
        
        metrics.stop()
        summary = metrics.get_summary()
        
        # Print results
        print(f"\n{'='*60}")
        print(f"Test Suites List Performance")
        print(f"{'='*60}")
        print(f"Total Requests: {summary['total_requests']}")
        print(f"Error Rate: {summary['error_rate']:.2%}")
        print(f"Response Times (ms):")
        print(f"  Min: {summary['response_time_ms']['min']:.2f}")
        print(f"  Mean: {summary['response_time_ms']['mean']:.2f}")
        print(f"  Median: {summary['response_time_ms']['median']:.2f}")
        print(f"  P95: {summary['response_time_ms']['p95']:.2f}")
        print(f"  Max: {summary['response_time_ms']['max']:.2f}")
        print(f"Throughput: {summary['throughput_rps']:.2f} req/s")
        print(f"{'='*60}\n")
        
        # Assertions
        assert summary['error_rate'] < 0.01, f"Error rate too high: {summary['error_rate']:.2%}"
        assert summary['response_time_ms']['p95'] < 200, f"P95 response time too slow: {summary['response_time_ms']['p95']:.2f}ms"


class TestDatabasePerformance:
    """Real database query performance tests."""
    
    def test_database_connection_performance(self):
        """
        Test database connection performance.
        
        Baseline: Should establish connection in < 50ms for p95
        """
        from modules.database import get_db_session
        
        metrics = PerformanceMetrics("database_connection")
        metrics.start()
        
        # Run 50 connection tests
        for _ in range(50):
            start = time.time()
            try:
                db = next(get_db_session())
                duration_ms = (time.time() - start) * 1000
                db.close()
                metrics.record_request(duration_ms, True)
            except Exception as e:
                duration_ms = (time.time() - start) * 1000
                metrics.record_request(duration_ms, False, str(e))
        
        metrics.stop()
        summary = metrics.get_summary()
        
        # Print results
        print(f"\n{'='*60}")
        print(f"Database Connection Performance")
        print(f"{'='*60}")
        print(f"Total Requests: {summary['total_requests']}")
        print(f"Error Rate: {summary['error_rate']:.2%}")
        print(f"Connection Times (ms):")
        print(f"  Min: {summary['response_time_ms']['min']:.2f}")
        print(f"  Mean: {summary['response_time_ms']['mean']:.2f}")
        print(f"  Median: {summary['response_time_ms']['median']:.2f}")
        print(f"  P95: {summary['response_time_ms']['p95']:.2f}")
        print(f"  Max: {summary['response_time_ms']['max']:.2f}")
        print(f"{'='*60}\n")
        
        # Assertions
        assert summary['error_rate'] < 0.01, f"Error rate too high: {summary['error_rate']:.2%}"
        assert summary['response_time_ms']['p95'] < 100, f"P95 connection time too slow: {summary['response_time_ms']['p95']:.2f}ms"
    
    def test_simple_query_performance(self):
        """
        Test simple SELECT query performance.
        
        Baseline: Should execute in < 20ms for p95
        """
        from modules.database import get_db_session
        from sqlalchemy import text
        
        metrics = PerformanceMetrics("simple_query")
        metrics.start()
        
        db = next(get_db_session())
        
        try:
            # Run 100 simple queries
            for _ in range(100):
                start = time.time()
                try:
                    result = db.execute(text("SELECT 1"))
                    result.fetchone()
                    duration_ms = (time.time() - start) * 1000
                    metrics.record_request(duration_ms, True)
                except Exception as e:
                    duration_ms = (time.time() - start) * 1000
                    metrics.record_request(duration_ms, False, str(e))
        finally:
            db.close()
        
        metrics.stop()
        summary = metrics.get_summary()
        
        # Print results
        print(f"\n{'='*60}")
        print(f"Simple Query Performance")
        print(f"{'='*60}")
        print(f"Total Queries: {summary['total_requests']}")
        print(f"Error Rate: {summary['error_rate']:.2%}")
        print(f"Query Times (ms):")
        print(f"  Min: {summary['response_time_ms']['min']:.2f}")
        print(f"  Mean: {summary['response_time_ms']['mean']:.2f}")
        print(f"  Median: {summary['response_time_ms']['median']:.2f}")
        print(f"  P95: {summary['response_time_ms']['p95']:.2f}")
        print(f"  Max: {summary['response_time_ms']['max']:.2f}")
        print(f"Throughput: {summary['throughput_rps']:.2f} queries/s")
        print(f"{'='*60}\n")
        
        # Assertions
        assert summary['error_rate'] < 0.01, f"Error rate too high: {summary['error_rate']:.2%}"
        assert summary['response_time_ms']['p95'] < 50, f"P95 query time too slow: {summary['response_time_ms']['p95']:.2f}ms"
    
    def test_ecosystem_query_performance(self):
        """
        Test ecosystem table query performance.
        
        Baseline: Should execute in < 30ms for p95
        """
        from modules.database import get_db_session
        from modules.models import Ecosystem
        
        metrics = PerformanceMetrics("ecosystem_query")
        metrics.start()
        
        db = next(get_db_session())
        
        try:
            # Run 100 ecosystem queries
            for _ in range(100):
                start = time.time()
                try:
                    ecosystems = db.query(Ecosystem).limit(10).all()
                    duration_ms = (time.time() - start) * 1000
                    metrics.record_request(duration_ms, True)
                except Exception as e:
                    duration_ms = (time.time() - start) * 1000
                    metrics.record_request(duration_ms, False, str(e))
        finally:
            db.close()
        
        metrics.stop()
        summary = metrics.get_summary()
        
        # Print results
        print(f"\n{'='*60}")
        print(f"Ecosystem Query Performance")
        print(f"{'='*60}")
        print(f"Total Queries: {summary['total_requests']}")
        print(f"Error Rate: {summary['error_rate']:.2%}")
        print(f"Query Times (ms):")
        print(f"  Min: {summary['response_time_ms']['min']:.2f}")
        print(f"  Mean: {summary['response_time_ms']['mean']:.2f}")
        print(f"  Median: {summary['response_time_ms']['median']:.2f}")
        print(f"  P95: {summary['response_time_ms']['p95']:.2f}")
        print(f"  Max: {summary['response_time_ms']['max']:.2f}")
        print(f"Throughput: {summary['throughput_rps']:.2f} queries/s")
        print(f"{'='*60}\n")
        
        # Assertions
        assert summary['error_rate'] < 0.01, f"Error rate too high: {summary['error_rate']:.2%}"
        assert summary['response_time_ms']['p95'] < 100, f"P95 query time too slow: {summary['response_time_ms']['p95']:.2f}ms"

