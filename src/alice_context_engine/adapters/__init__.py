"""Infrastructure adapters kept outside the context-engine core."""

from .postgres import PostgresCheckpointStore

__all__ = ["PostgresCheckpointStore"]
