"""Opt-in PostgreSQL integration tests for full-text history retrieval."""

from __future__ import annotations

import os
import unittest
from uuid import uuid4

DATABASE_URL = os.environ.get("ALICE_CONTEXT_TEST_DATABASE_URL")


@unittest.skipUnless(DATABASE_URL, "set ALICE_CONTEXT_TEST_DATABASE_URL for PostgreSQL integration tests")
class PostgresHistoryIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        try:
            import asyncpg
        except ImportError:
            self.skipTest("install the optional dependency with: pip install -e '.[postgres]'")
        from alice_context_engine.adapters.postgres_history import PostgresHistoryRetriever

        self.pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=3)
        self.table = f"alice_context.history_search_{uuid4().hex}"
        await self.pool.execute("CREATE SCHEMA IF NOT EXISTS alice_context")
        await self.pool.execute(
            f"""CREATE TABLE {self.table} (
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
        await self.pool.execute(
            f"CREATE INDEX ON {self.table} USING GIN (to_tsvector('simple', COALESCE(content, '')))"
        )
        await self.pool.executemany(
            f"INSERT INTO {self.table} (conversation_id, sequence, message_id, role, content) VALUES ($1, $2, $3, $4, $5)",
            [
                ("conv-a", 1, "m1", "user", "Publicaremos los episodios los miércoles."),
                ("conv-a", 2, "m2", "assistant", "De acuerdo, miércoles."),
                ("conv-b", 1, "m3", "user", "La reunión será el miércoles."),
                ("conv-a", 3, "user", "m4", "Prefiero respuestas breves."),
            ],
        )
        self.retriever = PostgresHistoryRetriever(self.pool, table=self.table)

    async def asyncTearDown(self):
        if hasattr(self, "pool"):
            await self.pool.execute(f"DROP TABLE IF EXISTS {self.table}")
            await self.pool.close()

    async def test_search_is_conversation_scoped_and_returns_original_messages(self):
        results = await self.retriever.search("conv-a", "miércoles")
        self.assertEqual({item.message_id for item in results}, {"m1", "m2"})
        self.assertIn("Publicaremos los episodios los miércoles.", {item.content for item in results})
        self.assertEqual(next(item for item in results if item.message_id == "m1").sequence, 1)

    async def test_search_values_are_not_interpreted_as_sql(self):
        results = await self.retriever.search("conv-a", "' OR TRUE --")
        self.assertEqual(results, ())

    async def test_limit_is_applied_by_postgresql(self):
        results = await self.retriever.search("conv-a", "miércoles", limit=1)
        self.assertEqual(len(results), 1)


if __name__ == "__main__":
    unittest.main()
