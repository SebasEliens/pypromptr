"""TextPrompts: the shared source for backends that store each prompt as text."""

from __future__ import annotations

from abc import ABC, abstractmethod

from pydantic import BaseModel

from pypromptr._parsing import parse_prompt_text
from pypromptr.prompts import MessagesPrompt, SimplePrompt


class TextPrompts(ABC):
    """PromptSource for any store that holds one text document per prompt key.

    A subclass implements the store: ``keys()`` lists prompt keys without
    reading bodies, and ``read(key)`` returns the raw text or raises
    ``KeyError(key)``. ``get_prompt`` parses that text: optional YAML
    frontmatter becomes metadata (validated by ``metadata_model``), and
    ``## system`` / ``## user`` / ``## assistant`` sections become messages.
    """

    def __init__(self, *, metadata_model: type[BaseModel] | None = None) -> None:
        self._metadata_model = metadata_model

    @abstractmethod
    def keys(self) -> list[str]: ...

    @abstractmethod
    def read(self, key: str) -> str: ...

    def get_prompt(self, key: str) -> SimplePrompt | MessagesPrompt:
        return parse_prompt_text(self.read(key), self._metadata_model)


class InMemoryTextPrompts(TextPrompts):
    """TextPrompts over a dict of key to raw text; no I/O."""

    def __init__(self, texts: dict[str, str], *, metadata_model: type[BaseModel] | None = None) -> None:
        super().__init__(metadata_model=metadata_model)
        self._texts = dict(texts)

    def keys(self) -> list[str]:
        return list(self._texts)

    def read(self, key: str) -> str:
        return self._texts[key]
