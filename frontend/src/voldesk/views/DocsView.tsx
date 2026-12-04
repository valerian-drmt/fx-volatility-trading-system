/**
 * VOLDESK — Docs: the repo's `docs/` folder, read from GitHub and rendered
 * here. A Markdown file pushed to `main` appears without a build or a deploy
 * (see `../docs/docsSource.ts` for why and how).
 *
 * The Markdown is rendered by react-markdown, which builds React elements
 * and never injects HTML: raw HTML in a page is shown as text, not run.
 */
import { type JSX, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

import {
  buildNav,
  DOCS_HOME,
  type DocGroup,
  fetchDoc,
  fetchDocPaths,
  filterNav,
  githubUrl,
  headingId,
  resolveImage,
  resolveLink,
} from "../docs/docsSource";

type Load<T> = { state: "loading" } | { state: "ready"; data: T } | { state: "error"; message: string };

function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (node && typeof node === "object" && "props" in node) {
    return textOf((node as { props: { children?: ReactNode } }).props.children);
  }
  return "";
}

function NavList({
  groups,
  current,
  open,
}: {
  groups: DocGroup[];
  current: string;
  open: (path: string) => void;
}): JSX.Element {
  // A section is open when the reader opened it, or when it holds the page
  // shown. Everything else stays folded: eight section names fit on a screen,
  // seventy page names do not.
  const [opened, setOpened] = useState<Set<string>>(() => new Set());
  // The section that holds the page shown is open by itself. The reader may
  // fold it: that holds for as long as the same page is shown, and opening
  // another page unfolds it again.
  const [foldedAt, setFoldedAt] = useState<{ id: string; page: string } | null>(null);
  const [query, setQuery] = useState("");
  const root = groups.find((g) => g.id === "");
  const sections = filterNav(groups, query).filter((g) => g.id !== "");
  const searching = query.trim() !== "";
  const holds = (g: DocGroup): boolean => g.home === current || g.pages.some((p) => p.path === current);
  const setOpen = (id: string, on: boolean): void =>
    setOpened((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  const isFolded = (g: DocGroup): boolean => foldedAt?.id === g.id && foldedAt.page === current;
  const isOpenNow = (g: DocGroup): boolean => (holds(g) ? !isFolded(g) : opened.has(g.id));
  // One click, one meaning: an open section folds, a folded one opens. Opening
  // a section the reader is not in also shows its own page.
  const clickSection = (g: DocGroup): void => {
    if (isOpenNow(g)) {
      if (holds(g)) setFoldedAt({ id: g.id, page: current });
      setOpen(g.id, false);
      return;
    }
    if (holds(g)) {
      setFoldedAt(null);
      return;
    }
    setOpen(g.id, true);
    if (g.home) open(g.home);
  };
  return (
    <nav className="docs-nav" aria-label="Documentation pages">
      <input
        className="docs-search"
        type="search"
        placeholder="Find a page…"
        aria-label="Find a page"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      {root?.home && !searching && (
        <button
          className={"docs-nav-map " + (current === root.home ? "on" : "")}
          aria-current={current === root.home ? "page" : undefined}
          onClick={() => open(root.home as string)}
        >
          <span aria-hidden="true">◈</span> The map
        </button>
      )}
      {sections.map((g) => {
        const isOpen = searching || isOpenNow(g);
        return (
          <div key={g.id} className={"docs-section " + (holds(g) ? "current" : "")}>
            <button
              className={"docs-section-head " + (g.home === current ? "on" : "")}
              aria-expanded={isOpen}
              aria-current={g.home === current ? "page" : undefined}
              onClick={() => clickSection(g)}
              title={g.home ? `docs/${g.home}` : g.label}
            >
              <span className="docs-caret" aria-hidden="true">
                {isOpen ? "▾" : "▸"}
              </span>
              <span className="docs-section-name">{g.label}</span>
              <span className="docs-count">{g.pages.length}</span>
            </button>
            {isOpen && (
              <ul>
                {g.pages.map((p) => (
                  <li key={p.path}>
                    <button
                      className={"docs-nav-item " + (p.path === current ? "on" : "")}
                      aria-current={p.path === current ? "page" : undefined}
                      onClick={() => open(p.path)}
                      title={`docs/${p.path}`}
                    >
                      {p.title}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
      {searching && sections.length === 0 && <p className="dim docs-empty">No page matches.</p>}
    </nav>
  );
}

export function DocsView({ path, go }: { path: string; go: (route: string) => void }): JSX.Element {
  const current = path || DOCS_HOME;
  const [nav, setNav] = useState<Load<DocGroup[]>>({ state: "loading" });
  // The loaded page is kept with the path it belongs to: while another path
  // is being fetched, what is held is for the previous one and reads "loading".
  const [loaded, setLoaded] = useState<{ path: string; result: Load<string> } | null>(null);
  const page: Load<string> = loaded && loaded.path === current ? loaded.result : { state: "loading" };
  const [anchor, setAnchor] = useState("");
  const bodyRef = useRef<HTMLDivElement>(null);

  const open = (p: string, a = ""): void => {
    setAnchor(a);
    go(`docs/${p}`);
  };

  useEffect(() => {
    let alive = true;
    fetchDocPaths()
      .then((paths) => alive && setNav({ state: "ready", data: buildNav(paths) }))
      .catch((e: unknown) => alive && setNav({ state: "error", message: e instanceof Error ? e.message : String(e) }));
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    let alive = true;
    fetchDoc(current)
      .then((text) => alive && setLoaded({ path: current, result: { state: "ready", data: text } }))
      .catch(
        (e: unknown) =>
          alive &&
          setLoaded({ path: current, result: { state: "error", message: e instanceof Error ? e.message : String(e) } }),
      );
    return () => {
      alive = false;
    };
  }, [current]);

  // After a page renders: go to the heading a link named, or back to the top.
  useEffect(() => {
    if (loaded?.path !== current || loaded.result.state !== "ready") return;
    const target = anchor ? document.getElementById(anchor) : null;
    if (target) target.scrollIntoView?.();
    else bodyRef.current?.scrollTo?.(0, 0);
  }, [loaded, current, anchor]);

  const components = useMemo(() => {
    const heading =
      (Tag: "h1" | "h2" | "h3" | "h4") =>
      ({ children }: { children?: ReactNode | undefined }): JSX.Element => (
        <Tag id={headingId(textOf(children))}>{children}</Tag>
      );
    return {
      h1: heading("h1"),
      h2: heading("h2"),
      h3: heading("h3"),
      h4: heading("h4"),
      a: ({ href, children }: { href?: string | undefined; children?: ReactNode | undefined }): JSX.Element => {
        const link = resolveLink(current, href ?? "");
        if (link.kind === "doc") {
          return (
            <a
              href={`#docs/${link.path}`}
              onClick={(e) => {
                e.preventDefault();
                open(link.path, link.anchor);
              }}
            >
              {children}
            </a>
          );
        }
        if (link.kind === "anchor") {
          return (
            <a
              href={`#docs/${current}`}
              onClick={(e) => {
                e.preventDefault();
                document.getElementById(link.anchor)?.scrollIntoView?.();
              }}
            >
              {children}
            </a>
          );
        }
        return (
          <a href={link.href} target="_blank" rel="noopener noreferrer">
            {children}
          </a>
        );
      },
      img: ({ src, alt }: { src?: string | Blob | undefined; alt?: string | undefined }): JSX.Element => (
        <img src={resolveImage(current, typeof src === "string" ? src : "")} alt={alt ?? ""} loading="lazy" />
      ),
      table: ({ children }: { children?: ReactNode | undefined }): JSX.Element => (
        <div className="docs-table-wrap">
          <table>{children}</table>
        </div>
      ),
    };
    // `open` only closes over setAnchor and go; `current` is what matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current]);

  return (
    <div className="docs-grid">
      <aside className="docs-side">
        {nav.state === "loading" && <p className="dim">Loading the list of pages…</p>}
        {nav.state === "error" && (
          <p className="dim" role="status">
            The list of pages could not be read ({nav.message}). The page on the right still loads; every page is
            also on{" "}
            <a href={githubUrl("")} target="_blank" rel="noopener noreferrer">
              GitHub
            </a>
            .
          </p>
        )}
        {nav.state === "ready" && <NavList groups={nav.data} current={current} open={open} />}
      </aside>
      <article className="docs-body" ref={bodyRef}>
        <div className="docs-path">
          <span className="mono dim">docs/{current}</span>
          <a href={githubUrl(current)} target="_blank" rel="noopener noreferrer">
            View on GitHub
          </a>
        </div>
        {page.state === "loading" && <p className="dim">Loading…</p>}
        {page.state === "error" && (
          <p role="alert">
            This page could not be loaded: {page.message}.{" "}
            <a
              href={`#docs/${DOCS_HOME}`}
              onClick={(e) => {
                e.preventDefault();
                open(DOCS_HOME);
              }}
            >
              Back to the overview
            </a>
          </p>
        )}
        {page.state === "ready" && (
          <div className="docs-md">
            <Markdown remarkPlugins={[remarkGfm]} components={components}>
              {page.data}
            </Markdown>
          </div>
        )}
      </article>
    </div>
  );
}
