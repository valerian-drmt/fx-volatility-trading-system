import { describe, expect, it } from "vitest";

import { buildNav, filterNav, headingId, pageTitle, rawUrl, resolveImage, resolveLink } from "../docsSource";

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

  it("puts a section's pages in reading order, the unknown ones after by name", () => {
    // Runbooks before Alerting: the order a reader needs, not the alphabet.
    expect(nav.find((g) => g.id === "operations")?.pages.map((p) => p.title)).toEqual(["Runbooks", "Alerting"]);
  });

  it("keeps a section's README as the section's own page, not as an entry called Overview", () => {
    const withHome = buildNav(["docs/flows/README.md", "docs/flows/data-flow.md", "docs/README.md"]);
    const flows = withHome.find((g) => g.id === "flows");
    expect(flows?.home).toBe("flows/README.md");
    expect(flows?.pages.map((p) => p.path)).toEqual(["flows/data-flow.md"]);
    expect(withHome.find((g) => g.id === "")?.home).toBe("README.md");
  });

  it("writes names the way a reader expects them", () => {
    expect(pageTitle("flows/data-flow.md")).toBe("Data flow");
    expect(pageTitle("reference/rest-api.md")).toBe("Rest API");
    expect(pageTitle("operations/ib-session.md")).toBe("IB session");
    expect(pageTitle("flows/fill-to-pnl.md")).toBe("Fill to P&L");
    expect(pageTitle("concepts/risk-and-var.md")).toBe("Risk and VaR");
    expect(pageTitle("decisions/docs-read-from-github.md")).toBe("Docs read from GitHub");
  });

  it("names a component page after its container, as docker-compose.yml does", () => {
    expect(pageTitle("components/api.md")).toBe("api");
    expect(pageTitle("components/ib-gateway.md")).toBe("ib-gateway");
    expect(pageTitle("components/market-data.md")).toBe("market-data");
    expect(pageTitle("components/frontend.md")).toBe("frontend");
  });

  it("finds pages by every word typed, across sections", () => {
    const found = filterNav(nav, "run");
    expect(found.map((g) => g.id)).toEqual(["operations"]);
    expect(found[0]?.pages.map((p) => p.title)).toEqual(["Runbooks"]);
    expect(filterNav(nav, "operations").map((g) => g.pages.length)).toEqual([2]); // a section name keeps all its pages
    expect(filterNav(nav, "zzz")).toEqual([]);
    expect(filterNav(nav, "  ")).toBe(nav);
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
