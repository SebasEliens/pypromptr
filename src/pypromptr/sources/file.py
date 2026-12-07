"""FilePrompts: PromptSource that loads prompts from a directory of files (lazy)."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from pypromptr.sources.text import TextPrompts


class FilePromptMetadata(BaseModel):
    """Default metadata for file-loaded prompts; frontmatter keys become attributes. Accepts extra fields."""

    model_config = ConfigDict(extra="allow")
    title: str | None = None
    description: str | None = None


class FilePrompts(TextPrompts):
    """Prompts stored as files named ``<key><extension>`` in one directory."""

    def __init__(
        self,
        path: Path | str,
        *,
        extension: str = ".md",
        metadata_model: type[BaseModel] = FilePromptMetadata,
    ) -> None:
        super().__init__(metadata_model=metadata_model)
        self._path = Path(path)
        self._extension = extension

    def keys(self) -> list[str]:
        if not self._path.is_dir():
            return []
        return sorted(p.stem for p in self._path.iterdir() if p.is_file() and p.suffix == self._extension)

    def read(self, key: str) -> str:
        try:
            return (self._path / f"{key}{self._extension}").read_text()
        except (FileNotFoundError, IsADirectoryError):
            raise KeyError(key) from None
