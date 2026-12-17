"""PostgreSQL full-text search over an existing canonical transcript table.

The adapter reads source messages in place. It never copies transcript data into
the Context Engine schema and does not require asyncpg at import time.
"""
from __future__ import annotations

import re
from typing import Any

from ..contracts import Message


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _quote_identifier(value: str, *, qualified: bool = False) -> str:
    parts = value.split(".") if qualified else [value]
    if not parts or any(not _IDENTIFIER.fullmatch(part) for part in parts):
        raise ValueError(f"invalid SQL identifier: {value!r}")
    return ".".join(f'"{part}"' for part in parts)


class PostgresHistoryRetriever:
    """Search an existing transcript table using PostgreSQL full-text search.

    Required columns are conversation_id, sequence, message_id, role and
    content by default. Optional source columns can be disabled with None.
    SQL identifiers are validated and quoted; search values are parameters.
    """

    def __init__(
        self,
        pool: Any,
        *,
        table: str,
        text_search_config: str = "simple",
        conversation_id_column: str = "conversation_id",
        sequence_column: str = "sequence",
        message_id_column: str = "message_id",
        role_column: str = "role",
        content_column: str = "content",
        created_at_column: str | None = "created_at",
        message_type_column: str | None = "message_type",
        request_id_column: str | None = "request_id",
        request_status_column: str | None = "request_status",
    ) -> None:
        self._pool = pool
        self._table = _quote_identifier(table, qualified=True)
        _quote_identifier(text_search_config)  # validate before interpolation
        self._config = text_search_config
        self._columns = {
            "conversation_id": _quote_identifier(conversation_id_column),
            "sequence": _quote_identifier(sequence_column),
            "message_id": _quote_identifier(message_id_column),
            "role": _quote_identifier(role_column),
            "content": _quote_identifier(content_column),
            "created_at": self._optional_column(created_at_column, "created_at", "timestamptz"),
            "message_type": self._optional_column(message_type_column, "message_type"),
            "request_id": self._optional_column(request_id_column, "request_id"),
            "request_status": self._optional_column(request_status_column, "request_status"),
        }

    @staticmethod
    def _optional_column(value: str | None, alias: str, sql_type: str = "text") -> str:
        return f'{_quote_identifier(value)} AS "{alias}"' if value else f'NULL AS "{alias}"'

    async def search(
        self,
        conversation_id: str,
        query: str,
        *,
        limit: int = 10,
    ) -> tuple[Message, ...]:
        """Return matching original messages, ordered by FTS relevance."""
        if not conversation_id:
            raise ValueError("conversation_id must not be empty")
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        if not query or not query.strip():
            return ()

        c = self._columns
        sql = f"""
            WITH search_terms AS (
                SELECT websearch_to_tsquery('{self._config}', $2) AS query
            )
            SELECT
                {c['conversation_id']} AS conversation_id,
                {c['sequence']} AS sequence,
                {c['message_id']} AS message_id,
                {c['role']}::text AS role,
                COALESCE({c['content']}, '') AS content,
                {c['created_at']},
                {c['message_type']}::text AS message_type,
                {c['request_id']}::text AS request_id,
                {c['request_status']}::text AS request_status
            FROM {self._table}, search_terms
            WHERE {c['conversation_id']} = $1
              AND to_tsvector('{self._config}', COALESCE({c['content']}, ''))
                  @@ search_terms.query
            ORDER BY
                ts_rank_cd(
                    to_tsvector('{self._config}', COALESCE({c['content']}, '')),
                    search_terms.query
                ) DESC,
                {c['sequence']} DESC
            LIMIT $3
        """

        async with self._pool.acquire() as connection:
            rows = await connection.fetch(sql, conversation_id, query, limit)

        return tuple(
            Message(
                conversation_id=row["conversation_id"],
                sequence=row["sequence"],
                message_id=row["message_id"],
                role=row["role"],
                content=row["content"],
                created_at=row["created_at"],
                message_type=row["message_type"],
                request_id=row["request_id"],
                request_status=row["request_status"],
            )
            for row in rows
        )
