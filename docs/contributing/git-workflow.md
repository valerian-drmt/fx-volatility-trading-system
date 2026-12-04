# Git workflow

**Up:** [the map](../README.md) · [contributing](README.md)

The rules live next to the code they govern, under `.github/`:

| File | Covers |
|---|---|
| [`.github/CONTRIBUTING.md`](../../.github/CONTRIBUTING.md) | The entry point. |
| [`.github/WORKFLOW.md`](../../.github/WORKFLOW.md) | The loop: issue, branch, commits, pull request, squash merge, deploy. |
| [`.github/ISSUE_PROTOCOL.md`](../../.github/ISSUE_PROTOCOL.md) | How an issue is written. |
| [`.github/PROJECT_BOARD.md`](../../.github/PROJECT_BOARD.md) | The board and its fields. |

In short: work is tracked as GitHub issues on the project board; a change
reaches `main` through a pull request whose checks all pass; a merge to
`main` builds the images and deploys them ([deployment](../operations/deployment.md)).
Commits follow Conventional Commits, in English.
