"""
Simulation Framework Base

Core types and abstractions for the simulation system.
All simulation engines inherit from SimulationEngine and register
with the SimulationRegistry.
"""

import logging
import time
import traceback
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Type

logger = logging.getLogger(__name__)


class SimulationCategory(Enum):
    """Categories of simulations."""
    FEDERATION = "federation"
    PROVIDERS = "providers"
    DEGRADATION = "degradation"
    ISOLATION = "isolation"
    MCP = "mcp"
    INFRASTRUCTURE = "infrastructure"
    WORKFLOW = "workflow"
    MEMORY = "memory"
    CONVERSATION = "conversation"
    SECURITY = "security"
    RAG = "rag"
    SOCIAL = "social"


class SimulationStatus(Enum):
    """Status of a simulation run."""
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    SKIPPED = "skipped"


class SimulationSeverity(Enum):
    """Severity level for simulation failures."""
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


@dataclass
class TestAssertion:
    """A single test assertion within a simulation."""
    name: str
    passed: bool
    message: str
    expected: Any = None
    actual: Any = None
    severity: SimulationSeverity = SimulationSeverity.ERROR

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "message": self.message,
            "expected": self.expected,
            "actual": self.actual,
            "severity": self.severity.value,
        }


@dataclass
class SimulationResult:
    """Result of a single simulation test."""
    name: str
    category: SimulationCategory
    status: SimulationStatus
    duration_ms: float
    message: str = ""
    details: Dict[str, Any] = field(default_factory=dict)
    assertions: List[TestAssertion] = field(default_factory=list)
    error: Optional[str] = None
    traceback: Optional[str] = None

    @property
    def passed(self) -> bool:
        return self.status == SimulationStatus.PASSED

    @property
    def failed(self) -> bool:
        return self.status in (SimulationStatus.FAILED, SimulationStatus.ERROR)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "category": self.category.value,
            "status": self.status.value,
            "duration_ms": round(self.duration_ms, 2),
            "message": self.message,
            "details": self.details,
            "assertions": [a.to_dict() for a in self.assertions],
            "error": self.error,
            "passed": self.passed,
        }


@dataclass
class SimulationSummary:
    """Summary of a simulation run across multiple tests."""
    category: SimulationCategory
    scenario: str
    status: SimulationStatus
    started_at: datetime
    finished_at: datetime
    duration_ms: float
    results: List[SimulationResult]
    config: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def passed_count(self) -> int:
        return len([r for r in self.results if r.passed])

    @property
    def failed_count(self) -> int:
        return len([r for r in self.results if r.failed])

    @property
    def pass_rate(self) -> float:
        if self.total == 0:
            return 0.0
        return round(self.passed_count / self.total * 100, 1)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "category": self.category.value,
            "scenario": self.scenario,
            "status": self.status.value,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat(),
            "duration_ms": round(self.duration_ms, 2),
            "summary": {
                "total": self.total,
                "passed": self.passed_count,
                "failed": self.failed_count,
                "pass_rate": self.pass_rate,
            },
            "results": [r.to_dict() for r in self.results],
            "config": self.config,
            "metadata": self.metadata,
        }


class SimulationEngine(ABC):
    """
    Base class for simulation engines.

    Each category (federation, providers, etc.) implements its own
    engine that inherits from this base class.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self.results: List[SimulationResult] = []

    @property
    @abstractmethod
    def category(self) -> SimulationCategory:
        """Return the simulation category."""
        pass

    @property
    @abstractmethod
    def name(self) -> str:
        """Return the engine name."""
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        """Return a description of what this engine tests."""
        pass

    @abstractmethod
    def get_scenarios(self) -> List[str]:
        """Return list of available scenarios."""
        pass

    @abstractmethod
    def run_scenario(self, scenario: str) -> SimulationSummary:
        """Run a specific scenario and return results."""
        pass

    def run_all(self) -> List[SimulationSummary]:
        """Run all scenarios."""
        summaries = []
        for scenario in self.get_scenarios():
            try:
                summary = self.run_scenario(scenario)
                summaries.append(summary)
            except Exception as e:
                logger.exception(f"Scenario {scenario} crashed: {e}")
                summaries.append(SimulationSummary(
                    category=self.category,
                    scenario=scenario,
                    status=SimulationStatus.ERROR,
                    started_at=datetime.now(timezone.utc),
                    finished_at=datetime.now(timezone.utc),
                    duration_ms=0,
                    results=[],
                    metadata={"error": str(e)},
                ))
        return summaries

    def _run_test(
        self,
        name: str,
        test_fn: Callable[[], tuple],
    ) -> SimulationResult:
        """
        Run a single test function and capture results.

        The test_fn should return: (passed: bool, message: str, details: dict)
        """
        start_time = time.time()

        try:
            passed, message, details = test_fn()
            duration_ms = (time.time() - start_time) * 1000

            return SimulationResult(
                name=name,
                category=self.category,
                status=SimulationStatus.PASSED if passed else SimulationStatus.FAILED,
                duration_ms=duration_ms,
                message=message,
                details=details,
            )

        except Exception as e:
            duration_ms = (time.time() - start_time) * 1000
            return SimulationResult(
                name=name,
                category=self.category,
                status=SimulationStatus.ERROR,
                duration_ms=duration_ms,
                message=f"Test error: {str(e)}",
                error=str(e),
                traceback=traceback.format_exc(),
            )

    def _create_summary(
        self,
        scenario: str,
        results: List[SimulationResult],
        started_at: datetime,
        config: Optional[Dict[str, Any]] = None,
    ) -> SimulationSummary:
        """Create a summary from test results."""
        finished_at = datetime.now(timezone.utc)
        duration_ms = (finished_at - started_at).total_seconds() * 1000

        # Determine overall status
        has_errors = any(r.status == SimulationStatus.ERROR for r in results)
        has_failures = any(r.status == SimulationStatus.FAILED for r in results)

        if has_errors:
            status = SimulationStatus.ERROR
        elif has_failures:
            status = SimulationStatus.FAILED
        else:
            status = SimulationStatus.PASSED

        return SimulationSummary(
            category=self.category,
            scenario=scenario,
            status=status,
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=duration_ms,
            results=results,
            config=config or self.config,
        )


class SimulationRegistry:
    """
    Registry of all simulation engines.

    Engines register themselves on import, allowing discovery
    and execution of all available simulations.
    """

    _instance: Optional["SimulationRegistry"] = None
    _engines: Dict[SimulationCategory, Type[SimulationEngine]] = {}

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @classmethod
    def register(cls, engine_class: Type[SimulationEngine]):
        """Register a simulation engine."""
        # Create temporary instance to get category
        temp = engine_class()
        cls._engines[temp.category] = engine_class
        logger.debug(f"Registered simulation engine: {temp.name} ({temp.category.value})")

    @classmethod
    def get_engine(cls, category: SimulationCategory) -> Optional[SimulationEngine]:
        """Get an engine instance by category."""
        engine_class = cls._engines.get(category)
        if engine_class:
            return engine_class()
        return None

    @classmethod
    def get_all_engines(cls) -> List[SimulationEngine]:
        """Get instances of all registered engines."""
        return [engine_class() for engine_class in cls._engines.values()]

    @classmethod
    def get_categories(cls) -> List[SimulationCategory]:
        """Get all registered categories."""
        return list(cls._engines.keys())

    @classmethod
    def list_engines(cls) -> List[Dict[str, Any]]:
        """List all registered engines with metadata."""
        engines = []
        for category, engine_class in cls._engines.items():
            engine = engine_class()
            engines.append({
                "category": category.value,
                "name": engine.name,
                "description": engine.description,
                "scenarios": engine.get_scenarios(),
            })
        return engines


def register_engine(engine_class: Type[SimulationEngine]):
    """Decorator to register a simulation engine."""
    SimulationRegistry.register(engine_class)
    return engine_class
