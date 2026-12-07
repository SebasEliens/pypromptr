"""MongoPrompts: PromptSource backed by a MongoDB collection. Requires pip install pypromptr[mongo]."""

from __future__ import annotations

import asyncio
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

    Connect with ``uri`` or a pymongo ``client`` (``MongoClient``) for the sync
    methods, and/or an ``async_client`` (pymongo's ``AsyncMongoClient``) that
    ``aget_prompt`` and ``akeys`` await on the event loop. Without an
    ``async_client`` they run the sync methods in a thread. With only an
    ``async_client``, ``get_prompt`` and ``keys`` raise TypeError.
    """

    def __init__(
        self,
        uri: str | None = None,
        *,
        client: Any = None,
        async_client: Any = None,
        database: str | None = None,
        collection: str = "prompts",
        key_field: str = "key",
        content_field: str = "content",
        metadata_field: str = "metadata",
        where: dict[str, Any] | None = None,
        metadata_model: type[BaseModel] | None = None,
    ) -> None:
        if client is None and uri is not None:
            client = _import_mongo_client()(uri)
        if client is None and async_client is None:
            raise ValueError("Provide uri, client or async_client")

        def collection_of(c: Any) -> Any:
            if c is None:
                return None
            db = c[database] if database is not None else c.get_default_database()
            return db[collection]

        self._collection = collection_of(client)
        self._async_collection = collection_of(async_client)
        self._key_field = key_field
        self._content_field = content_field
        self._metadata_field = metadata_field
        self._where = dict(where or {})
        self._metadata_model = metadata_model

    def _sync_collection(self) -> Any:
        if self._collection is None:
            raise TypeError("MongoPrompts has only an async_client; use aget_prompt() and akeys().")
        return self._collection

    def _keys_query(self) -> tuple[dict[str, Any], dict[str, Any]]:
        return self._where, {self._key_field: 1, "_id": 0}

    def _prompt_query(self, key: str) -> tuple[dict[str, Any], dict[str, Any]]:
        return (
            {**self._where, self._key_field: key},
            {self._content_field: 1, self._metadata_field: 1, "_id": 0},
        )

    def _parse(self, key: str, doc: dict[str, Any] | None) -> SimplePrompt | MessagesPrompt:
        if doc is None:
            raise KeyError(key)
        return parse_prompt_text(
            doc[self._content_field],
            self._metadata_model,
            metadata=doc.get(self._metadata_field) or {},
        )

    def keys(self) -> list[str]:
        """Return all prompt keys matching the where filter, without loading bodies."""
        cursor = self._sync_collection().find(*self._keys_query())
        return [doc[self._key_field] for doc in cursor if self._key_field in doc]

    async def akeys(self) -> list[str]:
        """Async keys(): native with an async_client, else keys() in a thread."""
        if self._async_collection is None:
            return await asyncio.to_thread(self.keys)
        cursor = self._async_collection.find(*self._keys_query())
        return [doc[self._key_field] async for doc in cursor if self._key_field in doc]

    def get_prompt(self, key: str) -> SimplePrompt | MessagesPrompt:
        """Fetch and parse the prompt for key. Raises KeyError if no document matches."""
        return self._parse(key, self._sync_collection().find_one(*self._prompt_query(key)))

    async def aget_prompt(self, key: str) -> SimplePrompt | MessagesPrompt:
        """Async get_prompt: native with an async_client, else get_prompt in a thread."""
        if self._async_collection is None:
            return await asyncio.to_thread(self.get_prompt, key)
        return self._parse(key, await self._async_collection.find_one(*self._prompt_query(key)))
