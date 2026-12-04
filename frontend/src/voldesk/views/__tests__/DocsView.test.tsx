import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { server } from "../../../tests/mocks/handlers";
import { DocsView } from "../DocsView";

const RAW = "https://raw.githubusercontent.com/valerian-drmt/fx-volatility-trading-system/main/docs";
const TREE = "https://api.github.com/repos/valerian-drmt/fx-volatility-trading-system/git/trees/main";

const HOME = `# Documentation

See the [runbooks](operations/runbooks.md#rollback) and the [source](../src/api/main.py).

![The desk and its neighbours](diagrams/system-context.svg)

<script>window.__pwned = true</script>

| Doc | Covers |
|---|---|
| a | b |
`;

function mockGithub(): void {
  server.use(
    http.get(TREE, () =>
      HttpResponse.json({
        tree: [
          { path: "docs/README.md", type: "blob" },
          { path: "docs/operations/runbooks.md", type: "blob" },
          { path: "docs/decisions/hot-and-cold-paths.md", type: "blob" },
          { path: "docs/diagrams/system-context.svg", type: "blob" },
        ],
      }),
    ),
    http.get(`${RAW}/README.md`, () => HttpResponse.text(HOME)),
    http.get(`${RAW}/operations/runbooks.md`, () => HttpResponse.text("# Runbooks\n\n## Rollback\n\nSteps.")),
    http.get(`${RAW}/missing.md`, () => new HttpResponse(null, { status: 404 })),
  );
}

describe("DocsView", () => {
  beforeEach(() => {
    sessionStorage.clear();
    mockGithub();
  });

  it("lists the pages of docs/ and renders the overview", async () => {
    render(<DocsView path="" go={vi.fn()} />);
    expect(await screen.findByRole("heading", { level: 1, name: "Documentation" })).toBeInTheDocument();
    const nav = await screen.findByRole("navigation", { name: /documentation pages/i });
    // Sections are folded: their names show, their pages do not, until one is opened.
    const operations = await screen.findByRole("button", { name: /operations/i });
    expect(operations).toHaveAttribute("aria-expanded", "false");
    expect(nav).not.toHaveTextContent("Runbooks");
    expect(nav).not.toHaveTextContent("system-context"); // an image is not a page
    // The search box opens whatever matches.
    fireEvent.change(screen.getByRole("searchbox", { name: /find a page/i }), { target: { value: "runb" } });
    expect(nav).toHaveTextContent("Runbooks");
    expect(screen.getByRole("table")).toBeInTheDocument();
  });

  it("opens a docs link inside the view and other files on GitHub", async () => {
    const go = vi.fn();
    render(<DocsView path="" go={go} />);
    fireEvent.click(await screen.findByRole("link", { name: "runbooks" }));
    expect(go).toHaveBeenCalledWith("docs/operations/runbooks.md");
    const source = screen.getByRole("link", { name: "source" });
    expect(source).toHaveAttribute(
      "href",
      "https://github.com/valerian-drmt/fx-volatility-trading-system/blob/main/src/api/main.py",
    );
    expect(source).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("loads images from the raw host and never runs HTML found in a page", async () => {
    const { container } = render(<DocsView path="" go={vi.fn()} />);
    const img = await screen.findByAltText("The desk and its neighbours");
    expect(img).toHaveAttribute("src", `${RAW}/diagrams/system-context.svg`);
    expect(container.querySelector("script")).toBeNull();
    expect((window as unknown as { __pwned?: boolean }).__pwned).toBeUndefined();
  });

  it("renders the page named in the route and says so when it does not exist", async () => {
    const { rerender } = render(<DocsView path="operations/runbooks.md" go={vi.fn()} />);
    expect(await screen.findByRole("heading", { level: 2, name: "Rollback" })).toHaveAttribute("id", "rollback");
    // The section that holds the page shown is open, and the page is marked.
    expect(await screen.findByRole("button", { name: /operations/i })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Runbooks" })).toHaveAttribute("aria-current", "page");
    rerender(<DocsView path="missing.md" go={vi.fn()} />);
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/No page at .*missing.md/));
  });

  it("folds an open section on a click and opens it again on the next", async () => {
    // Reported on prod: a click opened a section and no click closed it.
    const go = vi.fn();
    const { rerender } = render(<DocsView path="" go={go} />);
    const head = await screen.findByRole("button", { name: /operations/i });
    fireEvent.click(head); // folded -> opens, and shows the section's first stop
    expect(head).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Runbooks" })).toBeInTheDocument();
    fireEvent.click(head); // open -> folds
    expect(head).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: "Runbooks" })).toBeNull();

    // The section that holds the page shown folds too, and unfolds on the next click.
    rerender(<DocsView path="operations/runbooks.md" go={go} />);
    const current = await screen.findByRole("button", { name: /operations/i });
    await waitFor(() => expect(current).toHaveAttribute("aria-expanded", "true"));
    fireEvent.click(current);
    expect(current).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(current);
    expect(current).toHaveAttribute("aria-expanded", "true");
  });

  it("still shows the page when the list of pages cannot be read", async () => {
    server.use(http.get(TREE, () => new HttpResponse(null, { status: 403 })));
    render(<DocsView path="" go={vi.fn()} />);
    expect(await screen.findByRole("heading", { level: 1, name: "Documentation" })).toBeInTheDocument();
    expect(await screen.findByRole("status")).toHaveTextContent("403");
  });
});
