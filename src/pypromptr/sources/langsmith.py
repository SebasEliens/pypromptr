"""LangSmithPrompts: PromptSource that fetches prompts from LangSmith Hub. Requires pip install pypromptr[langsmith]."""

from __future__ import annotations

import re
from typing import Any

from pypromptr._parsing import prompt_from_content
from pypromptr.prompts import MessagesPrompt, PromptMetadata, SimplePrompt


def _langsmith_client(api_key: str | None, api_url: str | None) -> Any:
    try:
        from langsmith import Client
    except ImportError as e:
        raise ImportError("Install LangSmith support with: pip install pypromptr[langsmith]") from e
    return Client(api_key=api_key, api_url=api_url)


def _not_found_error() -> type[Exception]:
    from langsmith.utils import LangSmithNotFoundError

    return LangSmithNotFoundError


def _langchain_to_mustache(template: str) -> str:
    """Convert LangChain {var} syntax to pypromptr {{var}} syntax.

    LangChain uses single braces for variables ({name}) and double braces for
    literal brace characters ({{). pypromptr uses double braces for variables
    ({{name}}). This function converts between the two representations.
    """
    # Stash escaped braces so they aren't touched by the variable substitution
    result = template.replace("{{", "\x00LBRACE\x00").replace("}}", "\x00RBRACE\x00")
    result = re.sub(r"\{(\w+)\}", r"{{\1}}", result)
    # Restore escaped braces as literal characters (no longer template variables)
    return result.replace("\x00LBRACE\x00", "{").replace("\x00RBRACE\x00", "}")


def _extract_content(lc_prompt: object) -> str | list[dict[str, str]]:
    """Extract raw content from a LangChain prompt object.

    Returns the template string of a PromptTemplate, or a list of
    {"role": ..., "content": ...} dicts for a ChatPromptTemplate whose messages
    are system/human/AI/chat messages or message templates with a string
    template. Raises TypeError for anything else.
    """
    from langchain_core.prompts import ChatPromptTemplate, PromptTemplate

    if isinstance(lc_prompt, PromptTemplate):
        return lc_prompt.template
    if isinstance(lc_prompt, ChatPromptTemplate):
        return [_extract_message(m) for m in lc_prompt.messages]
    raise TypeError(f"Unsupported LangSmith prompt type: {type(lc_prompt).__name__}")


def _extract_message(message: object) -> dict[str, str]:
    from langchain_core.messages import AIMessage, ChatMessage, HumanMessage, SystemMessage
    from langchain_core.prompts import (
        AIMessagePromptTemplate,
        ChatMessagePromptTemplate,
        HumanMessagePromptTemplate,
        PromptTemplate,
        SystemMessagePromptTemplate,
    )

    roles = {
        SystemMessage: "system",
        HumanMessage: "user",
        AIMessage: "assistant",
        SystemMessagePromptTemplate: "system",
        HumanMessagePromptTemplate: "user",
        AIMessagePromptTemplate: "assistant",
    }
    if isinstance(message, (ChatMessage, ChatMessagePromptTemplate)):
        role = message.role
    else:
        role = roles.get(type(message))
    if role is not None:
        if isinstance(message, (SystemMessage, HumanMessage, AIMessage, ChatMessage)):
            if isinstance(message.content, str):
                return {"role": role, "content": message.content}
        elif isinstance(message.prompt, PromptTemplate):
            return {"role": role, "content": message.prompt.template}
    raise TypeError(f"Unsupported LangSmith chat message: {type(message).__name__}")


class LangSmithPrompts:
    """PromptSource that fetches prompts from LangSmith Hub (lazy).

    Mapping keys are simple strings; values are LangSmith identifiers in the
    form ``"owner/repo-name"`` or ``"owner/repo-name:commit-hash"``. Pass
    ``client`` to reuse a ``langsmith.Client``; otherwise one is built from
    ``api_key`` and ``api_url``.

    Example::

        from pypromptr.sources.langsmith import LangSmithPrompts

        source = LangSmithPrompts({
            "welcome": "myorg/welcome-prompt",
            "system":  "myorg/system-prompt:abc123",
        })
    """

    def __init__(
        self,
        mapping: dict[str, str],
        *,
        client: Any = None,
        api_key: str | None = None,
        api_url: str | None = None,
    ) -> None:
        self._mapping = dict(mapping)
        self._client = client if client is not None else _langsmith_client(api_key, api_url)

    def keys(self) -> list[str]:
        """Return mapping keys. No API call."""
        return list(self._mapping)

    def get_prompt(self, key: str) -> SimplePrompt | MessagesPrompt:
        """Pull the prompt mapped to key. Raises KeyError if key is unmapped or LangSmith has no such prompt."""
        identifier = self._mapping[key]
        try:
            lc_prompt = self._client.pull_prompt(identifier)
        except _not_found_error() as e:
            raise KeyError(key) from e
        content = _extract_content(lc_prompt)
        if isinstance(content, str):
            content = _langchain_to_mustache(content)
        else:
            content = [{"role": m["role"], "content": _langchain_to_mustache(m["content"])} for m in content]
        return prompt_from_content(content, PromptMetadata())
