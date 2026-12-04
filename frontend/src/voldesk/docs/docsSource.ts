/**
 * Where the Docs view gets its pages: the repo's `docs/` folder on GitHub,
 * read by the browser at view time.
 *
 * Why not bundle the Markdown in the frontend image: a docs-only push would
 * then rebuild and redeploy the whole trading stack. Read from GitHub, a
 * Markdown file pushed to `main` shows on the site within GitHub's raw cache
 * (five minutes), with no build and no deploy.
 *
 * The repo is public, so these reads need no token. The page list comes from
 * the git tree API (60 calls an hour per visitor address, unauthenticated);
 * it is kept in sessionStorage for ten minutes so a visit costs one call.
 */

export const DOCS_REPO = "valerian-drmt/fx-volatility-trading-system";
export const DOCS_BRANCH = "main";
export const DOCS_ROOT = "docs";
export const DOCS_HOME = "README.md";

const RAW = `https://raw.githubusercontent.com/${DOCS_REPO}/${DOCS_BRANCH}`;
const TREE = `https://api.github.com/repos/${DOCS_REPO}/git/trees/${DOCS_BRANCH}?recursive=1`;
const TREE_CACHE_KEY = "voldesk.docs.tree.v1";
const TREE_CACHE_MS = 10 * 60 * 1000;

/**
 * The sections of `docs/`, from the broadest to the most precise (the order
 * the list shows them in). A folder not named here comes after, by name.
 */
export const SECTION_ORDER = [
  "start-here",
  "components",
  "flows",
  "concepts",
  "operations",
  "decisions",
  "reference",
  "contributing",
] as const;

/** Folders that hold images, not pages: a note inside them is not listed. */
const ASSET_FOLDERS = new Set(["diagrams", "pictures"]);

export interface DocPage {
  /** path under `docs/`, e.g. `architecture/overview.md` */
  path: string;
  title: string;
}

export interface DocGroup {
  id: string;
  label: string;
  /** The section's own page (its README), opened by clicking the section. */
  home: string | null;
  /** The pages of the section, without its README. */
  pages: DocPage[];
}

/**
 * The reading order inside a section, where one exists (file names without
 * `.md`). A page not named here comes after, by name: a new file still
 * appears by itself.
 */
const PAGE_ORDER: Record<string, string[]> = {
  "start-here": ["what-it-does", "first-day", "glossary"],
  components: [
    "nginx", "frontend", "api", "market-data", "vol-engine", "risk-engine", "execution-engine",
    "analytics-engine", "db-writer", "redis", "postgres", "ib-gateway", "observability",
  ],
  flows: ["tick-to-signal", "order-to-fill", "fill-to-pnl", "config-change", "data-flow"],
  concepts: [
    "volatility-surface", "forecasting", "pca-signals", "regime", "signals-to-trades", "structures",
    "pricing", "risk-and-var", "greek-limits",
  ],
  operations: ["symptoms", "runbooks", "alerting", "deployment", "secrets", "security", "cost"],
  contributing: ["local-setup", "code-layout", "git-workflow", "tests", "releases", "dependencies"],
};

/** Words a file name writes in lower case and a reader expects otherwise. */
const SPELLING: Record<string, string> = {
  api: "API", ib: "IB", db: "DB", pnl: "P&L", pca: "PCA", var: "VaR", github: "GitHub",
  websockets: "WebSockets", nginx: "nginx", redis: "Redis", postgres: "Postgres",
};

/** Raw URL of a file given its path under `docs/`. */
export function rawUrl(path: string): string {
  return `${RAW}/${DOCS_ROOT}/${path.split("/").map(encodeURIComponent).join("/")}`;
}

/** GitHub page of a file, for the "view on GitHub" link. */
export function githubUrl(path: string): string {
  return `https://github.com/${DOCS_REPO}/blob/${DOCS_BRANCH}/${DOCS_ROOT}/${path}`;
}

function words(s: string): string {
  const parts = s
    .replace(/\.md$/i, "")
    .split(/[-_\s]+/)
    .filter(Boolean)
    .map((w) => SPELLING[w.toLowerCase()] ?? w);
  const t = parts.join(" ");
  // First letter upper case, unless the word has its own spelling (nginx).
  const first = parts[0] ?? "";
  return SPELLING[first.toLowerCase()] ? t : t.charAt(0).toUpperCase() + t.slice(1);
}

/** A page's label in the list: its file name, read as words. */
export function pageTitle(path: string): string {
  const parts = path.split("/");
  const file = parts[parts.length - 1] ?? path;
  if (/^readme\.md$/i.test(file)) return "Overview";
  // A component page is named after its container: shown as the name that
  // docker-compose.yml uses, not turned into words.
  if (parts.length === 2 && parts[0] === "components") return file.replace(/\.md$/i, "");
  return words(file);
}

/** Every Markdown path under `docs/` → the grouped list the view shows. */
export function buildNav(paths: string[]): DocGroup[] {
  const groups = new Map<string, DocPage[]>();
  for (const full of paths) {
    if (!full.startsWith(DOCS_ROOT + "/") || !/\.md$/i.test(full)) continue;
    const path = full.slice(DOCS_ROOT.length + 1);
    const slash = path.indexOf("/");
    const id = slash === -1 ? "" : path.slice(0, slash);
    if (ASSET_FOLDERS.has(id)) continue;
    const list = groups.get(id) ?? [];
    list.push({ path, title: pageTitle(path) });
    groups.set(id, list);
  }
  const out: DocGroup[] = [];
  for (const [id, all] of groups) {
    const prefix = id === "" ? "" : id + "/";
    const isHome = (p: DocPage): boolean => p.path.toLowerCase() === prefix + "readme.md";
    const home = all.find(isHome)?.path ?? null;
    const order = PAGE_ORDER[id] ?? [];
    const rankOf = (p: DocPage): number => {
      const name = p.path.slice(prefix.length).replace(/\.md$/i, "");
      const i = order.indexOf(name);
      return i === -1 ? order.length : i;
    };
    const pages = all.filter((p) => !isHome(p)).sort((a, b) => rankOf(a) - rankOf(b) || a.path.localeCompare(b.path));
    out.push({ id, label: id === "" ? "The map" : words(id), home, pages });
  }
  // The root first, then the sections in their fixed order, then the rest.
  const rank = (g: DocGroup): number => {
    if (g.id === "") return -1;
    const i = (SECTION_ORDER as readonly string[]).indexOf(g.id);
    return i === -1 ? SECTION_ORDER.length : i;
  };
  out.sort((a, b) => rank(a) - rank(b) || a.label.localeCompare(b.label));
  return out;
}

/** The sections and pages whose name holds every word typed, for the search box. */
export function filterNav(groups: DocGroup[], query: string): DocGroup[] {
  const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (terms.length === 0) return groups;
  const hit = (text: string): boolean => terms.every((t) => text.toLowerCase().includes(t));
  return groups
    .map((g) => (hit(g.label) ? g : { ...g, pages: g.pages.filter((p) => hit(`${g.label} ${p.title} ${p.path}`)) }))
    .filter((g) => g.id !== "" && (hit(g.label) || g.pages.length > 0));
}

/** Collapse `a/b/../c` and `./c`; null when the path climbs above `docs/`. */
function normalise(path: string): string | null {
  const out: string[] = [];
  for (const seg of path.split("/")) {
    if (seg === "" || seg === ".") continue;
    if (seg === "..") {
      if (out.length === 0) return null;
      out.pop();
    } else out.push(seg);
  }
  return out.join("/");
}

export type ResolvedLink =
  | { kind: "doc"; path: string; anchor: string }
  | { kind: "anchor"; anchor: string }
  | { kind: "external"; href: string };

/**
 * A link found in the page at `current` (a path under `docs/`): another docs
 * page opens inside the view, anything else opens where it lives.
 */
export function resolveLink(current: string, href: string): ResolvedLink {
  if (href.startsWith("#")) return { kind: "anchor", anchor: href.slice(1) };
  if (/^[a-z][a-z0-9+.-]*:/i.test(href) || href.startsWith("//")) return { kind: "external", href };
  const hash = href.indexOf("#");
  const file = hash === -1 ? href : href.slice(0, hash);
  const anchor = hash === -1 ? "" : href.slice(hash + 1);
  const dir = current.includes("/") ? current.slice(0, current.lastIndexOf("/")) : "";
  const joined = normalise(file.startsWith("/") ? file.slice(1) : dir ? `${dir}/${file}` : file);
  if (joined !== null && /\.md$/i.test(joined)) return { kind: "doc", path: joined, anchor };
  // A file outside docs/ (source code, a workflow) or not Markdown: GitHub shows it.
  const fromRoot = normalise(`${DOCS_ROOT}/${dir}/${file}`);
  const target = file.startsWith("/") ? file.slice(1) : (fromRoot ?? "");
  return { kind: "external", href: `https://github.com/${DOCS_REPO}/blob/${DOCS_BRANCH}/${target}${anchor ? "#" + anchor : ""}` };
}

/** An image `src` in the page at `current` → a URL the browser can load. */
export function resolveImage(current: string, src: string): string {
  if (/^[a-z][a-z0-9+.-]*:/i.test(src) || src.startsWith("//")) return src;
  const dir = current.includes("/") ? current.slice(0, current.lastIndexOf("/")) : "";
  const joined = normalise(dir ? `${dir}/${src}` : src);
  return joined === null ? src : rawUrl(joined);
}

/** The slug GitHub gives a heading, so `#section` links land in the view too. */
export function headingId(text: string): string {
  return text
    .toLowerCase()
    .trim()
    .replace(/[^\p{L}\p{N}\s-]/gu, "")
    .replace(/\s/g, "-");
}

interface TreeResponse {
  tree?: { path?: string; type?: string }[];
}

/** Every Markdown path under `docs/`, from the git tree (cached per tab). */
export async function fetchDocPaths(): Promise<string[]> {
  try {
    const cached = sessionStorage.getItem(TREE_CACHE_KEY);
    if (cached) {
      const { at, paths } = JSON.parse(cached) as { at: number; paths: string[] };
      if (Date.now() - at < TREE_CACHE_MS && Array.isArray(paths)) return paths;
    }
  } catch {
    // unreadable cache: fetch again
  }
  const res = await fetch(TREE);
  if (!res.ok) throw new Error(`GitHub answered ${res.status} for the list of pages`);
  const body = (await res.json()) as TreeResponse;
  const paths = (body.tree ?? [])
    .filter((n) => n.type === "blob" && typeof n.path === "string" && n.path.startsWith(DOCS_ROOT + "/") && /\.md$/i.test(n.path))
    .map((n) => n.path as string);
  try {
    sessionStorage.setItem(TREE_CACHE_KEY, JSON.stringify({ at: Date.now(), paths }));
  } catch {
    // storage full or blocked: the list is simply fetched again next time
  }
  return paths;
}

/** The Markdown text of one page. */
export async function fetchDoc(path: string): Promise<string> {
  const res = await fetch(rawUrl(path));
  if (res.status === 404) throw new Error(`No page at docs/${path}`);
  if (!res.ok) throw new Error(`GitHub answered ${res.status} for docs/${path}`);
  return res.text();
}
