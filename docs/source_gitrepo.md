# GitRepoPrompts reference

`GitRepoPrompts` reads prompt files from a Git repository at a branch, tag or commit. Each file is parsed in the [prompt format](../README.md#prompt-format).

## Install

```bash
pip install "pypromptr[git]"   # adds GitPython; needs the git executable
```

## Constructor

```python
from pypromptr.sources.git import GitRepoPrompts

source = GitRepoPrompts(
    "https://github.com/org/prompts.git",  # url: clone on first use
    ref="HEAD",            # branch, tag or commit SHA
    path="prompts",        # directory inside the repository; "" is the root
    extension=".md",       # files with this suffix are prompts
    local_path=None,       # an existing checkout to read instead of cloning url
    metadata_model=None,   # Pydantic model that validates frontmatter
)
```

Give `url`, `local_path`, or both. When `local_path` is set, the source reads that checkout and never clones. Otherwise the first `keys()` or `get_prompt()` call makes a shallow clone (depth 1) of the default branch into a temporary directory. The source keeps that clone for its lifetime and does not fetch again.

A shallow clone holds only the tip of the default branch. With `url`, `ref` must therefore name that commit, for example `HEAD`, the default branch, or a tag on its tip. To read an older tag, another branch, or an older commit, clone the repository yourself and pass `local_path`.

Private repositories use your usual Git credentials: an SSH URL, a credential helper, or a token in the URL.

## Behavior

- `keys()` lists every file under `path` at `ref` whose name ends with `extension`. A file in a subdirectory gets a key with its relative path, for example `team/welcome` for `prompts/team/welcome.md`.
- `get_prompt(key)` reads `<path>/<key><extension>` at `ref`. It raises `KeyError(key)` when the file does not exist.
- A `ref` that does not resolve raises `ValueError`.

## Example

```python
from pypromptr import PromptRegistry
from pypromptr.sources.git import GitRepoPrompts

registry = PromptRegistry(GitRepoPrompts(local_path="/srv/prompts", ref="v2.0.0", path="prompts"))
rendered = registry.get("welcome", name="Alice")
```
