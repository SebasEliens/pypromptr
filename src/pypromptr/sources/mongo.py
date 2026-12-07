"""MongoPrompts: PromptSource backed by a MongoDB collection. Requires pip install pypromptr[mongo]."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from pypromptr._parsing import parse_prompt_text
from pypromptr.prompts import MessagesPrompt, SimplePrompt


def _import_mongo_client():
    try:
        from pymongo import MongoClient
        return MongoClient
    except ImportError as e:
        raise ImportError("Install MongoDB support with: pip install pypromptr[mongo]") from e


class MongoPrompts:
    """PromptSource that reads one prompt per document from a MongoDB collection.

    Document shape (field names configurable)::

        {"key": "welcome", "content": "## system\\n...\\n## user\\nHi {{name}}", "metadata": {...}}

    ``content`` is prompt text parsed like a markdown prompt file (frontmatter,
    ``## role`` sections). ``metadata`` is an optional sub-document whose keys
    override frontmatter keys. Other fields are ignored except those named in
    ``where``, an equality filter (e.g. ``{"env": "prod"}``) applied to every query.
    """

    def __init__(
        self,
        uri: str | None = None,
        *,
        client: Any = None,
        database: str | None = None,
        collection: str = "prompts",
        key_field: str = "key",
        content_field: str = "content",
        metadata_field: str = "metadata",
        where: dict[str, Any] | None = None,
        metadata_model: type[BaseModel] | None = None,
    ) -> None:
        if client is None:
            if uri is None:
                raise ValueError("Either uri or client must be provided")
            client = _import_mongo_client()(uri)
        db = client[database] if database is not None else client.get_default_database()
        self._collection = db[collection]
        self._key_field = key_field
        self._content_field = content_field
        self._metadata_field = metadata_field
        self._where = dict(where or {})
        self._metadata_model = metadata_model

    def keys(self) -> list[str]:
        """Return all prompt keys matching the where filter, without loading bodies."""
        cursor = self._collection.find(self._where, {self._key_field: 1, "_id": 0})
        return [doc[self._key_field] for doc in cursor if self._key_field in doc]

    def get_prompt(self, key: str) -> SimplePrompt | MessagesPrompt:
        """Fetch and parse the prompt for key. Raises KeyError if no document matches."""
        doc = self._collection.find_one(
            {**self._where, self._key_field: key},
            {self._content_field: 1, self._metadata_field: 1, "_id": 0},
        )
        if doc is None:
            raise KeyError(key)
        return parse_prompt_text(
            doc[self._content_field],
            self._metadata_model,
            metadata=doc.get(self._metadata_field) or {},
        )
