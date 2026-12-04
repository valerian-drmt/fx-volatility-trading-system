# Docs read from GitHub

**Up:** [the map](../README.md) · [decisions](README.md)

**Decided** on 2026-12-04.

![A Markdown file pushed to main is read by the Docs view from GitHub and rendered, with no build or deploy](../diagrams/decision-docs-from-github.svg)

## The decision

The desk's Docs view does not contain the documentation. When it opens, the
browser reads the `docs/` folder of the repository from GitHub: the list of
pages from the git tree, each page and its images as raw files.

## Why

- **Writing is the whole workflow.** A Markdown file pushed to `main` is on
  the site within about five minutes. No build, no list to update.
- **A docs change never touches trading.** Bundled in the desk's image, every
  docs edit would rebuild and redeploy the whole stack.
- **One source.** The page on the site is the file in the repo.

## What was rejected

- The GitHub wiki: a separate repository with no review and no checks.
- A generated site on its own hosting: more to operate than the need justifies.
- Bundling the Markdown into the desk at build time: see above.

## What it costs

- The repository must stay public.
- GitHub allows 60 unauthenticated list reads an hour per visitor address;
  the list is kept ten minutes per tab, and a page still opens by its link.
- The site's security policy lets the browser fetch text and images from two
  GitHub hosts, and nothing else from them.

Detail: [frontend](../components/frontend.md).
