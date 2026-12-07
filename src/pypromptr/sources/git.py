"""GitRepoPrompts: PromptSource that reads prompts from a Git repository. Requires pip install pypromptr[git]."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from pypromptr.sources.text import TextPrompts


def _import_git() -> Any:
    try:
        import git
    except ImportError as e:
        raise ImportError("Install Git support with: pip install pypromptr[git]") from e
    return git


class GitRepoPrompts(TextPrompts):
    """Prompts stored as ``<key><extension>`` files under ``path`` at ``ref`` in a Git repository (lazy).

    Give ``local_path`` for an existing checkout, or ``url`` to clone on first use: a shallow
    clone when ``ref`` is ``HEAD``, a full clone otherwise so any tag, branch or commit resolves.
    """

    def __init__(
        self,
        url: str | None = None,
        *,
        ref: str = "HEAD",
        path: str = "",
        extension: str = ".md",
        local_path: str | Path | None = None,
        metadata_model: type[BaseModel] | None = None,
    ) -> None:
        if url is None and local_path is None:
            raise ValueError("Either url or local_path must be provided")
        super().__init__(metadata_model=metadata_model)
        self._url = url
        self._ref = ref
        self._path = path.strip("/")
        self._extension = extension
        self._local_path = Path(local_path) if local_path is not None else None
        self._repo: Any = None

    def _tree(self) -> Any:
        if self._repo is None:
            git = _import_git()
            if self._local_path is not None:
                self._repo = git.Repo(str(self._local_path))
            else:
                tmpdir = tempfile.mkdtemp(prefix="pypromptr-git-")
                depth = {"depth": 1} if self._ref == "HEAD" else {}
                self._repo = git.Repo.clone_from(self._url, tmpdir, **depth)
        try:
            tree = self._repo.commit(self._ref).tree
        except Exception as e:
            raise ValueError(f"Could not resolve ref {self._ref!r}: {e}") from e
        for part in filter(None, self._path.split("/")):
            tree = tree[part]
        return tree

    def keys(self) -> list[str]:
        prefix = f"{self._path}/" if self._path else ""
        return [
            item.path[len(prefix) : -len(self._extension)]
            for item in self._tree().traverse()
            if item.type == "blob" and item.path.endswith(self._extension)
        ]

    def read(self, key: str) -> str:
        try:
            blob = self._tree()[f"{key}{self._extension}"]
        except KeyError:
            raise KeyError(key) from None
        return blob.data_stream.read().decode("utf-8")
