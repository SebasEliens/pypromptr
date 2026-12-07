# Releasing pypromptr

Pushing a tag `v<version>` runs `.github/workflows/publish.yml`. The workflow checks that the tag matches the version in `pyproject.toml`, runs the tests, builds the sdist and the wheel once, checks them with `twine check`, and uploads them to PyPI through trusted publishing. No API token is stored anywhere.

## One-time setup

Do these steps before the first release.

1. Sign in to [pypi.org](https://pypi.org) and open **Your account** > **Publishing**.
2. Under **Add a new pending publisher**, select **GitHub** and enter these values:

	| Field | Value |
	|-------|-------|
	| PyPI Project Name | `pypromptr` |
	| Owner | `SebasEliens` |
	| Repository name | `pypromptr` |
	| Workflow name | `publish.yml` |
	| Environment name | `pypi` |

3. On GitHub, open the repository **Settings** > **Environments** and create an environment named `pypi`. To approve each upload by hand, add yourself under **Required reviewers**.

After the first upload, the pending publisher becomes a normal trusted publisher of the project.

## Each release

1. Make sure CI on `main` is green.
2. Set `version` in `pyproject.toml`, for example `0.1.0`. Run `uv lock` so that `uv.lock` records it.
3. In `CHANGELOG.md`, replace `Unreleased` in the version heading with today's date, for example `## [0.1.0] - 2027-01-15`. For later releases, start a new `## [Unreleased]` section above it.
4. Commit and merge these changes to `main` through a pull request.
5. Tag the merge commit and push the tag:

	```bash
	git switch main && git pull
	git tag -a v0.1.0 -m "v0.1.0"
	git push origin v0.1.0
	```

6. Watch the **Publish to PyPI** run in the **Actions** tab. If the `pypi` environment has required reviewers, approve the `publish` job.
7. Verify the release:

	```bash
	uv run --isolated --with pypromptr==0.1.0 --no-project python -c "import pypromptr; print(pypromptr.__all__[:3])"
	```

	Open <https://pypi.org/project/pypromptr/> and check that the README renders and that the version, license and Python versions are correct.

8. Optional: create a GitHub release from the tag with the changelog section as its notes.

## If the publish run fails

- **Tag does not match the package version.** Delete the tag (`git push --delete origin v0.1.0` and `git tag -d v0.1.0`), fix `version`, merge, and tag again.
- **Trusted publishing is rejected.** Compare the publisher on PyPI with the table above. The workflow file name and the environment name must match exactly.
- **The upload succeeded but something is wrong.** PyPI never accepts the same version twice. Yank the release on PyPI, then release a new patch version.
