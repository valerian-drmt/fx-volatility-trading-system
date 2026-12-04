# Releases

**Up:** [the map](../README.md) · [contributing](README.md)

The procedure is section 7 of [`.github/WORKFLOW.md`](../../.github/WORKFLOW.md).

In short:

- **Deploys are continuous.** Every merge to `main` is built and deployed. A
  release does not deploy anything.
- **A release is a name on a commit already running.** A tag `vX.Y.Z` on
  `main` relabels the existing images with the version and publishes the
  changelog section as a GitHub Release.
- **One version number**, in `pyproject.toml`; the api's `/health` and the
  desk's footer show it.
- **The changelog** ([`CHANGELOG.md`](../../CHANGELOG.md)) gets its entry in
  the pull request that makes the change.
