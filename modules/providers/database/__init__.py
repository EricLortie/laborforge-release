"""
Database Provider System

Provides a pluggable database provider architecture for LaborForge,
enabling ecosystems to choose their own database technology and configuration.

Architecture:
- System Database: PostgreSQL (users, ecosystem metadata, system agents, providers)
- Ecosystem Databases: Configurable per-ecosystem (PostgreSQL, MySQL, MongoDB, etc.)

Key Components:
- BaseDatabaseProvider: Abstract interface for all database providers
- DatabaseProviderFactory: Creates provider instances
- PostgreSQLDatabaseProvider: PostgreSQL implementation
- DatabaseManager: Routes queries to appropriate database

Data Residency:
- Supports configurable data residency policies for cross-ecosystem interactions
- Handles conversation storage, replication, and access control
"""

from .base import BaseDatabaseProvider
from .factory import DatabaseProviderFactory

# PostgreSQL is always available (core dependency)
from .postgresql import PostgreSQLDatabaseProvider

# Other providers are imported lazily via the factory to avoid
# requiring all dependencies (pymysql, pymongo, etc.) to be installed.

__all__ = [
    'BaseDatabaseProvider',
    'PostgreSQLDatabaseProvider',
    'DatabaseProviderFactory',
]

