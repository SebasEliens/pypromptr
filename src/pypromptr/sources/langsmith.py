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

    Returns a string for PromptTemplate / plain text, or a list of
    {"role": ..., "content": ...} dicts for ChatPromptTemplate.
    Raises TypeError for unrecognised prompt types.
    """
    # ChatPromptTemplate — messages-based prompt
    messages_attr = getattr(lc_prompt, "messages", None)
    if messages_attr is not None and isinstance(messages_attr, list):
        result: list[dict[str, str]] = []
        for msg in messages_attr:
            role = getattr(msg, "role", None)
            if role is None:
                # HumanMessage / AIMessage / SystemMessage pattern
                class_name = type(msg).__name__.lower()
                if "human" in class_name or "user" in class_name:
                    role = "user"
                elif "ai" in class_name or "assistant" in class_name:
                    role = "assistant"
                elif "system" in class_name:
                    role = "system"
                else:
                    role = "user"
            content_val = getattr(msg, "content", None) or getattr(msg, "prompt", {})
            if hasattr(content_val, "template"):
                content_str = str(content_val.template)
            else:
                content_str = str(content_val)
            result.append({"role": str(role), "content": content_str})
        return result

    # PromptTemplate — string-based
    template_attr = getattr(lc_prompt, "template", None)
    if template_attr is not None:
        return str(template_attr)

    # Fallback: stringify whatever we got
    return str(lc_prompt)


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
