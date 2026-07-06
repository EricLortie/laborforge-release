"""
MongoDB Database Provider

Implementation of BaseDatabaseProvider for MongoDB databases.
Uses an adapter pattern to provide SQLAlchemy-like interface compatibility.
"""

from typing import Dict, Any, List, Optional
import logging
import subprocess
import os
from datetime import datetime

logger = logging.getLogger(__name__)


class MongoSessionAdapter:
    """
    Adapter that makes MongoDB work with SQLAlchemy-like interface.

    Provides a minimal session-like API for compatibility with code
    expecting SQLAlchemy sessions.
    """

    def __init__(self, client, database_name: str):
        """
        Initialize the MongoDB session adapter.

        Args:
            client: PyMongo MongoClient instance
            database_name: Name of the database to use
        """
        from pymongo import MongoClient

        self._client: MongoClient = client
        self._database_name = database_name
        self._db = client[database_name]

    @property
    def db(self):
        """Get the database instance."""
        return self._db

    def collection(self, name: str):
        """Get a collection by name."""
        return self._db[name]

    def query(self, collection_name: str):
        """
        Get a collection for querying (SQLAlchemy-like interface).

        Returns the collection directly for MongoDB operations.
        """
        return self._db[collection_name]

    def add(self, collection_name: str, document: Dict[str, Any]) -> str:
        """
        Insert a document (SQLAlchemy-like add).

        Args:
            collection_name: Name of the collection
            document: Document to insert

        Returns:
            The inserted document's ID as string
        """
        result = self._db[collection_name].insert_one(document)
        return str(result.inserted_id)

    def add_all(self, collection_name: str, documents: List[Dict[str, Any]]) -> List[str]:
        """
        Insert multiple documents.

        Args:
            collection_name: Name of the collection
            documents: Documents to insert

        Returns:
            List of inserted document IDs as strings
        """
        result = self._db[collection_name].insert_many(documents)
        return [str(oid) for oid in result.inserted_ids]

    def commit(self):
        """
        Commit transaction (no-op for MongoDB in default mode).

        MongoDB uses implicit commits for individual operations.
        For true transactions, use start_session() with start_transaction().
        """
        pass

    def rollback(self):
        """
        Rollback transaction (no-op for MongoDB in default mode).

        For true transactions, use start_session() with abort_transaction().
        """
        pass

    def close(self):
        """Close the session (no-op, client manages connection)."""
        pass

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        if exc_type:
            self.rollback()
        self.close()


class MongoDBDatabaseProvider:
    """
    MongoDB database provider implementation.

    Note: This provider does NOT inherit from BaseDatabaseProvider because
    MongoDB is a document database with fundamentally different semantics.
    However, it provides a similar interface for consistency.

    Features:
    - Connection pooling via PyMongo
    - TLS/SSL support
    - MongoDB Atlas compatibility
    - mongodump/mongorestore for backups
    - No migrations (schemaless)

    Connection Config:
        {
            "connection_string": "mongodb+srv://user:pass@cluster.mongodb.net/db",
            # OR individual fields:
            "host": "localhost",
            "port": 27017,
            "database": "mydb",
            "username": "user",
            "password": "pass",
            "auth_source": "admin",
            "tls": True,
            "tls_ca_file": "/path/to/ca.pem",
            "max_pool_size": 10,
            "min_pool_size": 1,
            "server_selection_timeout_ms": 5000
        }
    """

    def __init__(self, ecosystem_id: int, connection_config: Dict[str, Any]):
        """
        Initialize MongoDB provider.

        Args:
            ecosystem_id: ID of the ecosystem this provider serves
            connection_config: Provider-specific connection configuration
        """
        self.ecosystem_id = ecosystem_id
        self.connection_config = connection_config
        self.client = None
        self.database_name: Optional[str] = None
        self._session_adapter: Optional[MongoSessionAdapter] = None
        self._initialize_connection()

    def _initialize_connection(self):
        """Initialize MongoDB connection."""
        from pymongo import MongoClient
        from pymongo.errors import ConnectionFailure

        try:
            # Check if using connection string method
            connection_string = self.connection_config.get("connection_string")

            if connection_string:
                # Use provided connection string directly
                self.client = MongoClient(
                    connection_string,
                    maxPoolSize=self.connection_config.get("max_pool_size", 10),
                    minPoolSize=self.connection_config.get("min_pool_size", 1),
                    serverSelectionTimeoutMS=self.connection_config.get(
                        "server_selection_timeout_ms", 5000
                    ),
                )
                # Extract database name from connection string
                from urllib.parse import urlparse

                parsed = urlparse(connection_string)
                self.database_name = parsed.path.strip("/") or self.connection_config.get(
                    "database", "laborforge"
                )
            else:
                # Build connection from individual fields
                host = self.connection_config.get("host", "localhost")
                port = self.connection_config.get("port", 27017)
                database = self.connection_config.get("database")
                username = self.connection_config.get("username")
                password = self.connection_config.get("password")
                auth_source = self.connection_config.get("auth_source", "admin")

                if not database:
                    raise ValueError(
                        f"Missing required MongoDB 'database' parameter for ecosystem {self.ecosystem_id}"
                    )

                self.database_name = database

                # Build connection args
                client_args = {
                    "host": host,
                    "port": port,
                    "maxPoolSize": self.connection_config.get("max_pool_size", 10),
                    "minPoolSize": self.connection_config.get("min_pool_size", 1),
                    "serverSelectionTimeoutMS": self.connection_config.get(
                        "server_selection_timeout_ms", 5000
                    ),
                }

                if username and password:
                    client_args["username"] = username
                    client_args["password"] = password
                    client_args["authSource"] = auth_source

                # TLS configuration
                if self.connection_config.get("tls"):
                    client_args["tls"] = True
                    if self.connection_config.get("tls_ca_file"):
                        client_args["tlsCAFile"] = self.connection_config["tls_ca_file"]
                    if self.connection_config.get("tls_cert_key_file"):
                        client_args["tlsCertificateKeyFile"] = self.connection_config[
                            "tls_cert_key_file"
                        ]

                self.client = MongoClient(**client_args)

            # Test connection
            self.client.admin.command("ping")

            logger.info(
                f"MongoDB provider initialized for ecosystem {self.ecosystem_id}: "
                f"database={self.database_name}"
            )

        except ConnectionFailure as e:
            logger.error(
                f"Failed to connect to MongoDB for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            raise ConnectionError(f"Could not connect to MongoDB: {e}")
        except Exception as e:
            logger.error(
                f"Failed to initialize MongoDB provider for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            raise

    def create_schema(self, models: List[Any]) -> bool:
        """
        Create collections for models (optional in MongoDB).

        MongoDB is schemaless, so this creates empty collections
        and optional indexes.

        Args:
            models: List of model classes with __collection_name__ and optional __indexes__

        Returns:
            True if creation succeeded
        """
        try:
            db = self.client[self.database_name]
            created = []

            for model in models:
                # Get collection name from model
                collection_name = getattr(model, "__collection_name__", None)
                if not collection_name:
                    continue

                # Create collection if it doesn't exist
                if collection_name not in db.list_collection_names():
                    db.create_collection(collection_name)
                    created.append(collection_name)

                # Create indexes if defined
                indexes = getattr(model, "__indexes__", [])
                if indexes:
                    collection = db[collection_name]
                    for index in indexes:
                        collection.create_index(index)

            logger.info(
                f"Created {len(created)} collections for ecosystem {self.ecosystem_id}: "
                f"{created}"
            )

            return True

        except Exception as e:
            logger.error(
                f"Failed to create schema for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            return False

    def run_migrations(self, migration_path: str) -> bool:
        """
        Run migrations (no-op for MongoDB).

        MongoDB is schemaless, so traditional migrations don't apply.
        For data migrations, use custom scripts.

        Args:
            migration_path: Not used for MongoDB

        Returns:
            True (always succeeds as there's nothing to migrate)
        """
        logger.info(
            f"MongoDB is schemaless - no migrations needed for ecosystem {self.ecosystem_id}"
        )
        return True

    def backup(self, backup_path: str) -> bool:
        """
        Create MongoDB backup using mongodump.

        Args:
            backup_path: Path where backup should be saved (directory or archive)

        Returns:
            True if backup succeeded
        """
        try:
            # Determine if using connection string or individual fields
            connection_string = self.connection_config.get("connection_string")

            cmd = ["mongodump"]

            if connection_string:
                cmd.extend(["--uri", connection_string])
            else:
                host = self.connection_config.get("host", "localhost")
                port = self.connection_config.get("port", 27017)
                username = self.connection_config.get("username")
                password = self.connection_config.get("password")
                auth_source = self.connection_config.get("auth_source", "admin")

                cmd.extend(["--host", host, "--port", str(port)])

                if username and password:
                    cmd.extend(
                        [
                            "--username",
                            username,
                            "--password",
                            password,
                            "--authenticationDatabase",
                            auth_source,
                        ]
                    )

                # TLS options
                if self.connection_config.get("tls"):
                    cmd.append("--tls")
                    if self.connection_config.get("tls_ca_file"):
                        cmd.extend(["--tlsCAFile", self.connection_config["tls_ca_file"]])

            # Add database and output options
            cmd.extend(
                [
                    "--db",
                    self.database_name,
                    "--archive=" + backup_path,
                    "--gzip",
                ]
            )

            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=1800  # 30 minute timeout
            )

            if result.returncode == 0:
                logger.info(
                    f"Backup created for ecosystem {self.ecosystem_id}: {backup_path}"
                )
                return True
            else:
                logger.error(
                    f"Backup failed for ecosystem {self.ecosystem_id}: {result.stderr}"
                )
                return False

        except subprocess.TimeoutExpired:
            logger.error(f"Backup timeout for ecosystem {self.ecosystem_id}")
            return False
        except Exception as e:
            logger.error(
                f"Failed to create backup for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            return False

    def restore(self, backup_path: str) -> bool:
        """
        Restore MongoDB backup using mongorestore.

        Args:
            backup_path: Path to backup archive

        Returns:
            True if restore succeeded

        Warning:
            This will overwrite existing data (with --drop option).
        """
        try:
            if not os.path.exists(backup_path):
                logger.error(f"Backup file not found: {backup_path}")
                return False

            connection_string = self.connection_config.get("connection_string")

            cmd = ["mongorestore"]

            if connection_string:
                cmd.extend(["--uri", connection_string])
            else:
                host = self.connection_config.get("host", "localhost")
                port = self.connection_config.get("port", 27017)
                username = self.connection_config.get("username")
                password = self.connection_config.get("password")
                auth_source = self.connection_config.get("auth_source", "admin")

                cmd.extend(["--host", host, "--port", str(port)])

                if username and password:
                    cmd.extend(
                        [
                            "--username",
                            username,
                            "--password",
                            password,
                            "--authenticationDatabase",
                            auth_source,
                        ]
                    )

                if self.connection_config.get("tls"):
                    cmd.append("--tls")
                    if self.connection_config.get("tls_ca_file"):
                        cmd.extend(["--tlsCAFile", self.connection_config["tls_ca_file"]])

            # Add restore options
            cmd.extend(
                [
                    "--db",
                    self.database_name,
                    "--archive=" + backup_path,
                    "--gzip",
                    "--drop",  # Drop existing collections before restoring
                ]
            )

            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=1800  # 30 minute timeout
            )

            if result.returncode == 0:
                logger.info(
                    f"Restore completed for ecosystem {self.ecosystem_id} from {backup_path}"
                )
                return True
            else:
                logger.error(
                    f"Restore failed for ecosystem {self.ecosystem_id}: {result.stderr}"
                )
                return False

        except subprocess.TimeoutExpired:
            logger.error(f"Restore timeout for ecosystem {self.ecosystem_id}")
            return False
        except Exception as e:
            logger.error(
                f"Failed to restore backup for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            return False

    def get_health_status(self) -> Dict[str, Any]:
        """
        Get MongoDB database health metrics.

        Returns:
            Dictionary with health information
        """
        try:
            start_time = datetime.now()

            # Test connection
            self.client.admin.command("ping")

            response_time = (datetime.now() - start_time).total_seconds() * 1000

            # Get database stats
            db = self.client[self.database_name]
            stats = db.command("dbStats")

            # Get server info
            server_info = self.client.server_info()

            # Get connection pool status
            # Note: PyMongo doesn't expose detailed pool stats easily
            # We can get server status for connection count
            try:
                server_status = self.client.admin.command("serverStatus")
                current_connections = server_status.get("connections", {}).get(
                    "current", 0
                )
                available_connections = server_status.get("connections", {}).get(
                    "available", 0
                )
            except Exception:
                current_connections = 0
                available_connections = 0

            # Determine health status
            status = "healthy"
            if response_time > 1000:  # > 1 second
                status = "degraded"

            return {
                "status": status,
                "response_time_ms": round(response_time, 2),
                "current_connections": current_connections,
                "available_connections": available_connections,
                "size_mb": round(stats.get("dataSize", 0) / (1024 * 1024), 2),
                "collections_count": stats.get("collections", 0),
                "document_count": stats.get("objects", 0),
                "mongodb_version": server_info.get("version", "unknown"),
                "provider": "mongodb",
                "ecosystem_id": self.ecosystem_id,
            }

        except Exception as e:
            logger.error(
                f"Failed to get health status for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            return {
                "status": "unhealthy",
                "error": str(e),
                "provider": "mongodb",
                "ecosystem_id": self.ecosystem_id,
            }

    def test_connection(self) -> Dict[str, Any]:
        """
        Test database connectivity with detailed diagnostics.

        Returns:
            Dictionary with connection test results
        """
        import time

        try:
            start_time = time.time()

            # Test connection with ping
            self.client.admin.command("ping")

            # Calculate latency
            latency = (time.time() - start_time) * 1000  # ms

            # Get server info
            server_info = self.client.server_info()

            return {
                "status": "success",
                "latency_ms": round(latency, 2),
                "database": self.database_name,
                "mongodb_version": server_info.get("version", "unknown"),
                "provider": self.__class__.__name__,
                "ecosystem_id": self.ecosystem_id,
            }

        except Exception as e:
            logger.error(f"Connection test failed for ecosystem {self.ecosystem_id}: {e}")
            return {
                "status": "failed",
                "error": str(e),
                "error_type": type(e).__name__,
                "provider": self.__class__.__name__,
                "ecosystem_id": self.ecosystem_id,
            }

    def get_session(self) -> MongoSessionAdapter:
        """
        Get a MongoDB session adapter.

        Returns:
            MongoSessionAdapter instance

        Note:
            Unlike SQLAlchemy sessions, this is a lightweight adapter.
            The underlying connection is managed by the MongoClient.
        """
        return MongoSessionAdapter(self.client, self.database_name)

    def close(self):
        """Close MongoDB connection."""
        if self.client:
            self.client.close()
            logger.info(f"MongoDB provider for ecosystem {self.ecosystem_id} closed")

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - ensures cleanup."""
        self.close()
