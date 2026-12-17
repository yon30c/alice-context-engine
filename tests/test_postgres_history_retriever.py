import unittest
from datetime import datetime, timezone

from alice_context_engine.adapters.postgres_history import PostgresHistoryRetriever


class FakeConnection:
    def __init__(self, rows=()):
        self.rows = rows
        self.calls = []

    async def fetch(self, query, *args):
        self.calls.append((query, args))
        return self.rows


class Acquire:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *args):
        return False


class FakePool:
    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return Acquire(self.connection)


def row(**overrides):
    value = {
        "conversation_id": "conv-1",
        "sequence": 12,
        "message_id": "msg-12",
        "role": "user",
        "content": "Alice debe publicar los miércoles.",
        "created_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
        "message_type": "user",
        "request_id": "req-12",
        "request_status": "completed",
    }
    value.update(overrides)
    return value


class PostgresHistoryRetrieverTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_original_messages_with_provenance(self):
        connection = FakeConnection([row()])
        retriever = PostgresHistoryRetriever(FakePool(connection), table="alice_chat.messages")

        results = await retriever.search("conv-1", "publicar miércoles", limit=5)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].message_id, "msg-12")
        self.assertEqual(results[0].sequence, 12)
        self.assertEqual(results[0].content, "Alice debe publicar los miércoles.")
        self.assertEqual(results[0].request_id, "req-12")
        self.assertEqual(results[0].request_status, "completed")
        self.assertEqual(connection.calls[0][1], ("conv-1", "publicar miércoles", 5))

    async def test_uses_parameterized_websearch_and_relevance_ranking(self):
        connection = FakeConnection()
        retriever = PostgresHistoryRetriever(FakePool(connection), table="alice_chat.messages")

        await retriever.search("conv-1", "calendar Friday")

        sql, _ = connection.calls[0]
        self.assertIn("websearch_to_tsquery", sql)
        self.assertIn("ts_rank_cd", sql)
        self.assertIn("WHERE", sql)
        self.assertIn("LIMIT $3", sql)
        self.assertIn('"alice_chat"."messages"', sql)

    async def test_empty_query_does_not_hit_database(self):
        connection = FakeConnection()
        retriever = PostgresHistoryRetriever(FakePool(connection), table="messages")

        self.assertEqual(await retriever.search("conv-1", "   "), ())
        self.assertEqual(connection.calls, [])

    async def test_rejects_invalid_limit(self):
        retriever = PostgresHistoryRetriever(FakePool(FakeConnection()), table="messages")
        for limit in (0, 101):
            with self.subTest(limit=limit):
                with self.assertRaisesRegex(ValueError, "between 1 and 100"):
                    await retriever.search("conv-1", "query", limit=limit)

    async def test_rejects_unsafe_table_identifier(self):
        with self.assertRaisesRegex(ValueError, "invalid SQL identifier"):
            PostgresHistoryRetriever(FakePool(FakeConnection()), table="messages; DROP TABLE users")

    async def test_rejects_unsafe_text_search_configuration(self):
        with self.assertRaisesRegex(ValueError, "invalid SQL identifier"):
            PostgresHistoryRetriever(
                FakePool(FakeConnection()),
                table="messages",
                text_search_config="simple; DROP TABLE messages",
            )

    async def test_optional_source_columns_can_be_disabled(self):
        connection = FakeConnection([row(created_at=None, message_type=None, request_id=None, request_status=None)])
        retriever = PostgresHistoryRetriever(
            FakePool(connection),
            table="messages",
            created_at_column=None,
            message_type_column=None,
            request_id_column=None,
            request_status_column=None,
        )

        results = await retriever.search("conv-1", "Alice")

        self.assertIsNone(results[0].created_at)
        self.assertIsNone(results[0].message_type)
        self.assertIsNone(results[0].request_id)
        self.assertIsNone(results[0].request_status)
        sql, _ = connection.calls[0]
        self.assertIn('NULL::timestamptz AS "created_at"', sql)
        self.assertIn('NULL::text AS "message_type"', sql)


if __name__ == "__main__":
    unittest.main()
