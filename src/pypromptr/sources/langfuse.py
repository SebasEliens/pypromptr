"""LangFuse as a PromptSource. Requires pip install pypromptr[langfuse]."""

from __future__ import annotations

from typing import Any

from pypromptr._parsing import prompt_from_content
from pypromptr.prompts import MessagesPrompt, PromptMetadata, SimplePrompt


def _import_langfuse():
    try:
        from langfuse import Langfuse
        return Langfuse
    except ImportError as e:
        raise ImportError("Install LangFuse support with: pip install pypromptr[langfuse]") from e


def _not_found_error() -> type[Exception]:
    from langfuse.api import NotFoundError

    return NotFoundError


class LangFusePrompts:
    """PromptSource that lists and fetches prompts from LangFuse (lazy)."""

    def __init__(
        self,
        *,
        client: Any = None,
        secret_key: str | None = None,
        public_key: str | None = None,
        host: str | None = None,
    ) -> None:
        if client is not None:
            self._client = client
        else:
            Langfuse = _import_langfuse()
            kwargs: dict[str, str] = {}
            if secret_key is not None:
                kwargs["secret_key"] = secret_key
            if public_key is not None:
                kwargs["public_key"] = public_key
            if host is not None:
                kwargs["host"] = host
            self._client = Langfuse(**kwargs)

    def keys(self) -> list[str]:
        """Return prompt names from LangFuse; no prompt bodies loaded."""
        data = self._client.prompts.list()
        names = []
        for item in data:
            name = getattr(item, "name", None) or getattr(item, "slug", None)
            if name is not None:
                names.append(str(name))
        return sorted(names)

    def get_prompt(self, key: str) -> SimplePrompt | MessagesPrompt:
        """Fetch prompt by name from LangFuse and map to pypromptr prompt type."""
        try:
            lf = self._client.get_prompt(key)
        except _not_found_error() as e:
            raise KeyError(key) from e
        metadata = PromptMetadata.model_validate(lf.config or {})
        return prompt_from_content(lf.prompt, metadata)
