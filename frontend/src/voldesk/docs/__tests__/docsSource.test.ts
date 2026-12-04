import { describe, expect, it } from "vitest";

import { buildNav, headingId, pageTitle, rawUrl, resolveImage, resolveLink } from "../docsSource";

describe("docs navigation built from the git tree", () => {
  const nav = buildNav([
    "docs/reference/websockets.md",
    "docs/operations/runbooks.md",
    "docs/operations/alerting.md",
    "docs/flows/data-flow.md",
    "docs/README.md",
    "docs/start-here/what-it-does.md",
    "docs/zz-notes/" + "later.md",
    "docs/diagrams/data-flow.svg", // not Markdown: not a page
    "docs/pictures/README.md", // a note inside an image folder: not a section
    "README.md", // outside docs/: not a page
  ]);

  it("puts the map first, then the sections from the broadest to the most precise", () => {
    expect(nav.map((g) => g.id)).toEqual(["", "start-here", "flows", "operations", "reference", "zz-notes"]);
    expect(nav[0]?.label).toBe("The map");
  });

  it("names pages from their file and sorts them inside a section", () => {
    expect(nav.find((g) => g.id === "operations")?.pages.map((p) => p.title)).toEqual(["Alerting", "Runbooks"]);
    expect(pageTitle("flows/data-flow.md")).toBe("Data flow");
    expect(pageTitle("README.md")).toBe("Overview");
  });
});

describe("links inside a page", () => {
  it("opens another docs page in the view, with its anchor", () => {
    expect(resolveLink("operations/runbooks.md", "alerting.md")).toEqual({
      kind: "doc",
      path: "operations/alerting.md",
      anchor: "",
    });
    expect(resolveLink("operations/runbooks.md", "../flows/data-flow.md#redis")).toEqual({
      kind: "doc",
      path: "flows/data-flow.md",
      anchor: "redis",
    });
    expect(resolveLink("README.md", "operations/runbooks.md")).toEqual({
      kind: "doc",
      path: "operations/runbooks.md",
      anchor: "",
    });
  });

  it("sends a file outside docs/ to GitHub, and leaves web links alone", () => {
    expect(resolveLink("concepts/pricing.md", "../../src/core/pricing/bs.py")).toEqual({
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
    expect(resolveImage("operations/alerting.md", "../diagrams/alerting-paths.svg")).toBe(
      rawUrl("diagrams/alerting-paths.svg"),
    );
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
