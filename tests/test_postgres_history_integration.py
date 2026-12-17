"""Opt-in PostgreSQL integration tests for full-text history retrieval."""

from __future__ import annotations

import os
import unittest
from uuid import uuid4

DATABASE_URL = os.environ.get("ALICE_CONTEXT_TEST_DATABASE_URL")


class _HeldConnectionAcquire:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *args):
        return False


class _HeldConnectionPool:
    """Expose one held connection so its session-local temp table stays visible."""

    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return _HeldConnectionAcquire(self.connection)


@unittest.skipUnless(DATABASE_URL, "set ALICE_CONTEXT_TEST_DATABASE_URL for PostgreSQL integration tests")
class PostgresHistoryIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        try:
            import asyncpg
        except ImportError:
            self.skipTest("install the optional dependency with: pip install -e '.[postgres]'")
        from alice_context_engine.adapters.postgres_history import PostgresHistoryRetriever

        self.pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=1)
        self.connection = await self.pool.acquire()
        self.table = f"history_search_{uuid4().hex}"
        await self.connection.execute(
            f"""CREATE TEMP TABLE {self.table} (
                conversation_id TEXT NOT NULL,
                sequence BIGINT NOT NULL,
                message_id TEXT PRIMARY KEY,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMPTZ,
                message_type TEXT,
                request_id TEXT,
                request_status TEXT
            )"""
        )
        await self.connection.execute(
            f"CREATE INDEX ON {self.table} USING GIN (to_tsvector('simple', COALESCE(content, '')))"
        )
        await self.connection.executemany(
            f"INSERT INTO {self.table} (conversation_id, sequence, message_id, role, content) VALUES ($1, $2, $3, $4, $5)",
            [
                ("conv-a", 1, "m1", "user", "Publicaremos los episodios los miércoles."),
                ("conv-a", 2, "m2", "assistant", "De acuerdo, miércoles."),
                ("conv-b", 1, "m3", "user", "La reunión será el miércoles."),
                ("conv-a", 3, "m4", "user", "Prefiero respuestas breves."),
                ("conv-a", 4, "m5", "user", "Los miércoles, después de revisar el calendario editorial, publicaremos los episodios."),
                ("conv-a", 5, "m6", "user", "Los episodios nuevos se publican cada semana."),
            ],
        )
        self.retriever = PostgresHistoryRetriever(
            _HeldConnectionPool(self.connection),
            table=self.table,
        )

    async def asyncTearDown(self):
        if hasattr(self, "connection"):
            await self.connection.execute(f"DROP TABLE IF EXISTS {self.table}")
            await self.pool.release(self.connection)
            await self.pool.close()

    async def test_search_is_conversation_scoped_and_returns_original_messages(self):
        results = await self.retriever.search("conv-a", "miércoles")
        self.assertEqual({item.message_id for item in results}, {"m1", "m2", "m5"})
        self.assertIn("Publicaremos los episodios los miércoles.", {item.content for item in results})
        self.assertEqual(next(item for item in results if item.message_id == "m1").sequence, 1)

    async def test_search_values_are_not_interpreted_as_sql(self):
        results = await self.retriever.search("conv-a", "' OR TRUE --")
        self.assertEqual(results, ())

    async def test_multi_term_query_excludes_partial_matches_and_ranks_closer_terms_first(self):
        results = await self.retriever.search("conv-a", "episodios miércoles")

        self.assertEqual({item.message_id for item in results}, {"m1", "m5"})
        self.assertEqual(results[0].message_id, "m1")

    async def test_limit_is_applied_by_postgresql(self):
        results = await self.retriever.search("conv-a", "miércoles", limit=1)
        self.assertEqual(len(results), 1)


if __name__ == "__main__":
    unittest.main()
