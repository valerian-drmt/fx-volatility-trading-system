import { describe, expect, it } from "vitest";

import { buildNav, headingId, pageTitle, rawUrl, resolveImage, resolveLink } from "../docsSource";

describe("docs navigation built from the git tree", () => {
  const nav = buildNav([
    "docs/README.md",
    "docs/ops/runbooks.md",
    "docs/ops/alerting.md",
    "docs/architecture/data-flow.md",
    "docs/hot-cold-path/01-problems.md",
    "docs/hot-cold-path/README.md",
    "docs/diagrams/data-flow.svg", // not Markdown: not a page
    "README.md", // outside docs/: not a page
  ]);

  it("puts the root first, living folders by name, finished campaigns last and marked", () => {
    expect(nav.map((g) => [g.id, g.archive])).toEqual([
      ["", false],
      ["architecture", false],
      ["ops", false],
      ["hot-cold-path", true],
    ]);
  });

  it("lists a folder's README first and names pages from their file", () => {
    expect(nav.find((g) => g.id === "hot-cold-path")?.pages.map((p) => p.path)).toEqual([
      "hot-cold-path/README.md",
      "hot-cold-path/01-problems.md",
    ]);
    expect(nav.find((g) => g.id === "ops")?.pages.map((p) => p.title)).toEqual(["Alerting", "Runbooks"]);
    expect(pageTitle("architecture/data-flow.md")).toBe("Data flow");
    expect(pageTitle("README.md")).toBe("Overview");
  });
});

describe("links inside a page", () => {
  it("opens another docs page in the view, with its anchor", () => {
    expect(resolveLink("ops/runbooks.md", "alerting.md")).toEqual({ kind: "doc", path: "ops/alerting.md", anchor: "" });
    expect(resolveLink("ops/runbooks.md", "../architecture/data-flow.md#redis")).toEqual({
      kind: "doc",
      path: "architecture/data-flow.md",
      anchor: "redis",
    });
    expect(resolveLink("README.md", "ops/runbooks.md")).toEqual({ kind: "doc", path: "ops/runbooks.md", anchor: "" });
  });

  it("sends a file outside docs/ to GitHub, and leaves web links alone", () => {
    expect(resolveLink("strategy/risk.md", "../../src/core/pricing/bs.py")).toEqual({
      kind: "external",
      href: "https://github.com/valerian-drmt/fx-volatility-trading-system/blob/main/src/core/pricing/bs.py",
    });
    expect(resolveLink("README.md", "https://example.org/x")).toEqual({ kind: "external", href: "https://example.org/x" });
    expect(resolveLink("README.md", "#how-the-diagrams-are-drawn")).toEqual({
      kind: "anchor",
      anchor: "how-the-diagrams-are-drawn",
    });
  });

  it("never treats a script URL as a page", () => {
    expect(resolveLink("README.md", "javascript:alert(1)").kind).toBe("external");
  });
});

describe("images and headings", () => {
  it("loads a relative image from the raw host", () => {
    expect(resolveImage("ops/alerting.md", "../diagrams/alerting-paths.svg")).toBe(rawUrl("diagrams/alerting-paths.svg"));
    expect(resolveImage("README.md", "diagrams/system-context.svg")).toBe(
      "https://raw.githubusercontent.com/valerian-drmt/fx-volatility-trading-system/main/docs/diagrams/system-context.svg",
    );
    expect(resolveImage("README.md", "https://example.org/a.png")).toBe("https://example.org/a.png");
  });

  it("gives a heading the slug GitHub gives it", () => {
    expect(headingId("How the diagrams are drawn")).toBe("how-the-diagrams-are-drawn");
    expect(headingId("3.2 Real restore over the live database")).toBe("32-real-restore-over-the-live-database");
  });
});
