"""SqlPrompts: PromptSource backed by a SQL table via SQLAlchemy. Requires pip install pypromptr[sql]."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel

from pypromptr._parsing import parse_prompt_text
from pypromptr.prompts import MessagesPrompt, SimplePrompt


def _import_sqlalchemy():
    try:
        from sqlalchemy import create_engine, text
        return create_engine, text
    except ImportError as e:
        raise ImportError("Install SQL support with: pip install pypromptr[sql]") from e


class SqlPrompts:
    """PromptSource that queries prompts from a SQL table via SQLAlchemy (lazy)."""

    def __init__(
        self,
        url: str | None = None,
        *,
        engine: Any = None,
        table: str = "prompts",
        key_column: str = "key",
        content_column: str = "content",
        metadata_column: str = "metadata",
        where: dict[str, Any] | None = None,
        metadata_model: type[BaseModel] | None = None,
    ) -> None:
        if engine is not None:
            self._engine = engine
        elif url is not None:
            create_engine, _ = _import_sqlalchemy()
            self._engine = create_engine(url, future=True)
        else:
            raise ValueError("Either url or engine must be provided")
        self._table = table
        self._key_column = key_column
        self._content_column = content_column
        self._metadata_column = metadata_column
        self._where = where  # dict of column → value for simple equality filters
        self._metadata_model = metadata_model

    def _build_where_clause(self) -> str:
        """Build a WHERE clause from the where dict (equality conditions only)."""
        if not self._where:
            return ""
        conditions = " AND ".join(f"{col} = :{col}" for col in self._where)
        return f" WHERE {conditions}"

    def _where_params(self) -> dict[str, Any]:
        return dict(self._where) if self._where else {}

    def keys(self) -> list[str]:
        """Return all prompt keys matching the where filter."""
        _, text = _import_sqlalchemy()
        where_clause = self._build_where_clause()
        sql = text(f"SELECT {self._key_column} FROM {self._table}{where_clause}")
        params = self._where_params()
        with self._engine.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [row[0] for row in rows]

    def get_prompt(self, key: str) -> SimplePrompt | MessagesPrompt:
        """Fetch and parse the prompt for key. Raises KeyError if no row found."""
        _, text = _import_sqlalchemy()
        where_clause = self._build_where_clause()
        key_condition = f"{self._key_column} = :__key"
        if where_clause:
            full_where = f"{where_clause} AND {key_condition}"
        else:
            full_where = f" WHERE {key_condition}"
        sql = text(
            f"SELECT {self._content_column}, {self._metadata_column} "
            f"FROM {self._table}{full_where}"
        )
        params = {**self._where_params(), "__key": key}
        with self._engine.connect() as conn:
            row = conn.execute(sql, params).fetchone()
        if row is None:
            raise KeyError(key)
        content, metadata = row[0], row[1]
        return parse_prompt_text(content, self._metadata_model, metadata=_metadata_dict(key, metadata))


def _metadata_dict(key: str, value: Any) -> dict[str, Any]:
    """Metadata column value as a dict: NULL, JSON text, or a dict a JSON/JSONB driver already decoded."""
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError as e:
        raise ValueError(f"Prompt {key!r} has invalid JSON in its metadata column: {e}") from e
