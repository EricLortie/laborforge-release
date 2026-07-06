# Reset Script Refactoring Roadmap

## 🎯 **Overview**

This document tracks the refactoring of the monolithic `scripts/complete_reset_optimized.py` script (1195 lines) into a modular, maintainable architecture that integrates cleanly with the installer system.

## 🚨 **Current Issues**

The existing `complete_reset_optimized.py` script has grown to **1195 lines** and handles multiple responsibilities:
- Docker container management
- Database operations  
- Health monitoring
- CSV validation
- Vector dependency management
- Environment logging
- Command execution

**Problems:**
- Hard to maintain and debug
- Difficult to test individual components
- Challenging to reuse specific functionality
- Complex to extend with new features
- Monolithic structure makes installer integration complex

## 🏗️ **Target Architecture**

### **Module Structure**
```
scripts/
├── reset/
│   ├── __init__.py
│   ├── reset_orchestrator.py      # Main orchestrator
│   ├── docker_manager.py          # Docker operations
│   ├── database_manager.py        # Database operations
│   ├── health_monitor.py          # Health monitoring
│   ├── seed_manager.py            # Data seeding
│   ├── reset_config.py            # Configuration
│   ├── exceptions.py              # Custom exceptions
│   └── utils.py                   # Shared utilities
├── complete_reset_optimized.py    # Legacy CLI wrapper (to be removed)
└── reset_cli.py                   # New CLI interface
```

### **Class Responsibilities**

#### **1. ResetOrchestrator** (`reset_orchestrator.py`)
- **Purpose**: Main coordinator for the reset process
- **Responsibilities**: 
  - Execute reset workflow
  - Coordinate between modules
  - Handle rollback scenarios
  - Provide progress reporting

#### **2. DockerManager** (`docker_manager.py`)
- **Purpose**: Handle all Docker-related operations
- **Responsibilities**:
  - Container lifecycle management
  - Volume management
  - Docker environment logging
  - Docker cleanup operations

#### **3. DatabaseManager** (`database_manager.py`)
- **Purpose**: Manage database operations
- **Responsibilities**:
  - Database reset/recreation
  - Migration execution
  - Schema verification
  - Connection management

#### **4. HealthMonitor** (`health_monitor.py`)
- **Purpose**: Monitor service health and readiness
- **Responsibilities**:
  - Container health checks
  - Service readiness verification
  - Progress monitoring
  - Timeout handling

#### **5. SeedManager** (`seed_manager.py`)
- **Purpose**: Handle data seeding and validation
- **Responsibilities**:
  - CSV file validation
  - Database seeding
  - Test data import
  - Retry logic

#### **6. ResetConfig** (`reset_config.py`)
- **Purpose**: Configuration management
- **Responsibilities**:
  - Profile-to-config mapping
  - Validation
  - Default values
  - Environment overrides

## 📋 **Implementation Phases**

### **Phase 1: Foundation & Core Classes** 
**Timeline**: Week 1-2
**Status**: 🔴 Not Started

#### **Tasks:**
- [ ] Create `scripts/reset/` directory structure
- [ ] Create `ResetConfig` dataclass with profile mapping
- [ ] Create custom exception classes in `exceptions.py`
- [ ] Create `DockerManager` class with core Docker operations
- [ ] Create `DatabaseManager` class with database operations
- [ ] Create `HealthMonitor` class with health checking logic
- [ ] Create `SeedManager` class with seeding operations
- [ ] Create `ResetOrchestrator` class as main coordinator

#### **Deliverables:**
- Basic class structure with method stubs
- Configuration management system
- Exception handling framework

---

### **Phase 2: Core Functionality Migration**
**Timeline**: Week 3-4
**Status**: 🔴 Not Started

#### **Tasks:**
- [ ] Migrate Docker operations from legacy script to `DockerManager`
- [ ] Migrate database operations to `DatabaseManager`
- [ ] Migrate health monitoring to `HealthMonitor`
- [ ] Migrate seeding operations to `SeedManager`
- [ ] Implement `ResetOrchestrator.execute_reset()` workflow
- [ ] Add comprehensive logging throughout all modules
- [ ] Implement error handling and rollback logic

#### **Deliverables:**
- All core functionality migrated to new modules
- Working reset workflow in orchestrator
- Comprehensive error handling

---

### **Phase 3: Testing & Validation**
**Timeline**: Week 5-6
**Status**: 🔴 Not Started

#### **Tasks:**
- [ ] Create unit tests for each module
- [ ] Create integration tests for complete workflow
- [ ] Test with various configuration profiles
- [ ] Validate error scenarios and rollback
- [ ] Performance testing and optimization
- [ ] Memory usage analysis

#### **Deliverables:**
- Complete test suite
- Performance benchmarks
- Bug fixes and optimizations

---

### **Phase 4: Installer Integration**
**Timeline**: Week 7-8
**Status**: ✅ Complete

#### **Tasks:**
- [x] Update `installer/core/reset_integration.py` to use new modules
- [x] Implement profile-to-config mapping
- [x] Add better error reporting and recovery
- [x] Update installer CLI to use new reset system
- [x] Test installer integration thoroughly
- [x] Update installer documentation

#### **Deliverables:**
- ✅ Installer fully integrated with new reset system
- ✅ Improved error handling and user experience
- ✅ Updated documentation

---

### **Phase 5: CLI Refactoring & Cleanup**
**Timeline**: Week 9-10
**Status**: 🔴 Not Started

#### **Tasks:**
- [ ] Create new `reset_cli.py` with improved interface
- [ ] Migrate command-line argument handling
- [ ] Add better progress reporting
- [ ] Implement interactive mode improvements
- [ ] Remove legacy `complete_reset_optimized.py`
- [ ] Update all documentation and scripts

#### **Deliverables:**
- New CLI interface
- Legacy script removed
- Complete documentation update

---

### **Phase 6: Documentation & Deployment**
**Timeline**: Week 11-12
**Status**: 🔴 Not Started

#### **Tasks:**
- [ ] Update all relevant documentation
- [ ] Create migration guide for users
- [ ] Update development setup instructions
- [ ] Create troubleshooting guide
- [ ] Final testing and validation
- [ ] Deploy to development environment

#### **Deliverables:**
- Complete documentation
- Migration guide
- Production-ready code

## 🔧 **Technical Implementation Details**

### **Configuration Management**
```python
@dataclass
class ResetConfig:
    """Configuration for the reset process."""
    
    # Core options
    include_test_data: bool = False
    with_vector_deps: bool = False
    light_mode: bool = True
    backend_only: bool = False
    
    # Performance options
    verbose: bool = False
    skip_csv_validation: bool = False
    skip_docker_env_log: bool = False
    
    # Timing options
    health_check_timeout: int = 120
    health_check_interval: float = 1.0
    
    @classmethod
    def from_profile(cls, profile: Dict[str, Any]) -> 'ResetConfig':
        """Create config from installer profile."""
        return cls(
            include_test_data=profile.get('include_test_data', False),
            with_vector_deps=profile.get('with_vector_deps', False),
            light_mode=not profile.get('backend_only', False),
            verbose=profile.get('verbose', False),
            # ... other mappings
        )
```

### **Error Handling Strategy**
```python
class ResetError(Exception):
    """Base exception for reset operations."""
    pass

class DockerError(ResetError):
    """Docker operation failed."""
    pass

class DatabaseError(ResetError):
    """Database operation failed."""
    pass

class HealthCheckError(ResetError):
    """Health check failed."""
    pass
```

### **Progress Reporting**
```python
class ProgressReporter:
    """Reports progress during reset operations."""
    
    def __init__(self, verbose: bool = False):
        self.verbose = verbose
        self.current_step = 0
        self.total_steps = 0
    
    def start_operation(self, operation: str, total_steps: int):
        """Start a new operation."""
        self.current_step = 0
        self.total_steps = total_steps
        self._log(f"🚀 Starting: {operation}")
    
    def update_progress(self, step: str, current: int = None):
        """Update progress."""
        if current is not None:
            self.current_step = current
        
        if self.verbose:
            self._log(f"  [{self.current_step}/{self.total_steps}] {step}")
        else:
            self._log(f"  {step}")
```

## 🧪 **Testing Strategy**

### **Unit Tests**
- Test each module in isolation
- Mock external dependencies (Docker, database)
- Test error scenarios and edge cases
- Validate configuration handling

### **Integration Tests**
- Test complete reset workflow
- Test with real Docker environment
- Test error recovery and rollback
- Performance testing with various configurations

### **Test Coverage Goals**
- **Unit Tests**: 90%+ coverage
- **Integration Tests**: All major workflows
- **Error Scenarios**: All exception paths
- **Performance**: Baseline measurements

## 📊 **Success Metrics**

### **Code Quality**
- [ ] Reduce main script from 1195 lines to <200 lines
- [ ] Achieve 90%+ test coverage
- [ ] Zero critical security vulnerabilities
- [ ] All modules follow single responsibility principle

### **Performance**
- [ ] Maintain or improve reset performance
- [ ] Reduce memory usage during reset
- [ ] Faster startup time for individual components
- [ ] Better error recovery time

### **Maintainability**
- [ ] Reduce bug fix time by 50%
- [ ] Reduce feature development time by 30%
- [ ] Improve code review efficiency
- [ ] Better separation of concerns

### **User Experience**
- [ ] Improved error messages and recovery
- [ ] Better progress reporting
- [ ] Cleaner installer integration
- [ ] Reduced troubleshooting time

## 🚀 **Risk Mitigation**

### **High Risk Areas**
1. **Database Operations**: Critical data loss potential
2. **Docker Operations**: System-level changes
3. **Error Handling**: Complex rollback scenarios

### **Mitigation Strategies**
1. **Comprehensive Testing**: Extensive test coverage
2. **Gradual Migration**: Phase-by-phase implementation
3. **Rollback Capability**: Always maintain working fallback
4. **User Communication**: Clear documentation and warnings

## 📚 **Documentation Updates**

### **Files to Update**
- [ ] `README.md` - New reset system overview
- [ ] `docs/INSTALLER_IMPLEMENTATION_STATUS.md` - Integration status
- [ ] `docs/BUILD_OPTIMIZATION_GUIDE.md` - Reset process details
- [ ] `docs/API_DOCUMENTATION.md` - New module APIs
- [ ] `docs/ARCHITECTURE.md` - Updated system architecture

### **New Documentation**
- [ ] `docs/RESET_SYSTEM_ARCHITECTURE.md` - Detailed module design
- [ ] `docs/RESET_SYSTEM_MIGRATION.md` - User migration guide
- [ ] `docs/RESET_SYSTEM_TROUBLESHOOTING.md` - Common issues and solutions

## 👥 **Team Responsibilities**

### **Primary Developer**
- [ ] Lead the refactoring effort
- [ ] Implement core modules
- [ ] Coordinate testing and validation
- [ ] Update documentation

### **Reviewers**
- [ ] Code review for each phase
- [ ] Architecture validation
- [ ] Security review
- [ ] Performance validation

### **Testers**
- [ ] Unit test validation
- [ ] Integration test execution
- [ ] User acceptance testing
- [ ] Performance testing

## 📅 **Timeline Summary**

| Phase | Duration | Key Deliverables | Status |
|-------|----------|------------------|---------|
| 1 | Week 1-2 | Foundation & Core Classes | 🔴 Not Started |
| 2 | Week 3-4 | Core Functionality Migration | 🔴 Not Started |
| 3 | Week 5-6 | Testing & Validation | 🔴 Not Started |
| 4 | Week 7-8 | Installer Integration | 🔴 Not Started |
| 5 | Week 9-10 | CLI Refactoring & Cleanup | 🔴 Not Started |
| 6 | Week 11-12 | Documentation & Deployment | 🔴 Not Started |

**Total Duration**: 12 weeks
**Target Completion**: [To be determined]

## 🔄 **Progress Tracking**

### **Weekly Updates**
- [ ] Phase 1 completion review
- [ ] Phase 2 completion review  
- [ ] Phase 3 completion review
- [ ] Phase 4 completion review
- [ ] Phase 5 completion review
- [ ] Phase 6 completion review

### **Milestone Reviews**
- [ ] Foundation complete (Week 2)
- [ ] Core functionality working (Week 4)
- [ ] Testing complete (Week 6)
- [ ] Installer integrated (Week 8)
- [ ] CLI refactored (Week 10)
- [ ] Production ready (Week 12)

---

**Last Updated**: [Current Date]
**Next Review**: [Weekly]
**Status**: 🔴 Planning Phase 