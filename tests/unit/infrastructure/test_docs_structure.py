"""The docs keep their shape (2026-12-04): eight sections read from the
broadest to the most precise, generated block diagrams that match their
specs, no link to a page that is not there, and a way up from every page."""
from __future__ import annotations

import posixpath
import re
import subprocess
import sys
import xml.dom.minidom
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs"
SECTIONS = ("start-here", "components", "flows", "concepts", "operations", "decisions", "reference", "contributing")
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)")


def _pages() -> list[Path]:
    # The repo's front page links into docs/ too: it is checked with them.
    return [ROOT / "README.md", *sorted(DOCS.rglob("*.md"))]


def test_the_sections_are_the_eight_and_the_desk_lists_them_in_that_order() -> None:
    folders = {p.name for p in DOCS.iterdir() if p.is_dir()} - {"diagrams", "pictures"}
    assert folders == set(SECTIONS), folders ^ set(SECTIONS)
    source = (ROOT / "frontend/src/voldesk/docs/docsSource.ts").read_text(encoding="utf-8")
    listed = re.findall(r'"([a-z-]+)",', source.split("SECTION_ORDER = [", 1)[1].split("]", 1)[0])
    assert tuple(listed) == SECTIONS


def test_block_diagrams_match_their_specs_and_are_valid_svg() -> None:
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "docs" / "gen_diagrams.py"), "--check"],
        capture_output=True, text=True, cwd=ROOT,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    for svg in (DOCS / "diagrams").glob("*.svg"):
        xml.dom.minidom.parse(str(svg))


def test_no_page_links_to_a_file_that_is_not_there() -> None:
    dead: list[str] = []
    for page in _pages():
        text = page.read_text(encoding="utf-8")
        text = re.sub(r"`[^`\n]*`", "", text)  # a link shown as an example inside code is not a link
        for href in LINK.findall(text):
            if re.match(r"^[a-z][a-z0-9+.-]*:", href, re.I) or href.startswith(("#", "/")):
                continue
            target = href.split("#", 1)[0]
            if not target:
                continue
            resolved = ROOT / posixpath.normpath(posixpath.join(page.parent.relative_to(ROOT).as_posix(), target))
            if not resolved.exists():
                dead.append(f"{page.relative_to(ROOT).as_posix()} -> {href}")
    assert dead == []


def test_every_component_page_has_the_same_outline_and_a_diagram() -> None:
    """Read one, know where to look in the others. The four pages that existed
    before the outline keep their own body and carry the diagram and the way up."""
    older = {"frontend.md", "execution-engine.md", "ib-gateway.md", "redis.md", "README.md"}
    for page in sorted((DOCS / "components").glob("*.md")):
        text = page.read_text(encoding="utf-8")
        if page.name != "README.md":
            assert "](../diagrams/component-" in text, page.name
            assert "**Up:** [the map](../README.md)" in text, page.name
        if page.name in older:
            continue
        heads = re.findall(r"^## (.+)$", text, re.M)
        assert heads == ["What it does", "What it talks to", "Settings", "How it fails", "Where the code is"], (page.name, heads)


def test_the_map_links_every_component_and_flow_page() -> None:
    index = (DOCS / "README.md").read_text(encoding="utf-8")
    for folder in ("components", "flows"):
        for page in (DOCS / folder).glob("*.md"):
            if page.name == "README.md":
                continue
            assert f"({folder}/{page.name})" in index, f"{folder}/{page.name} is not on the map page"


def test_a_box_drawn_as_a_container_carries_a_real_compose_service_name() -> None:
    """A rounded box is something that runs: its name is the one in
    docker-compose.yml (`frontend`, not "desk"). What is not a container takes
    another shape, so a concept cannot be mistaken for a service (2026-12-04)."""
    import yaml

    sys.path.insert(0, str(ROOT / "scripts" / "docs"))
    try:
        import blocks
        import gen_diagrams
    finally:
        sys.path.pop(0)
    services = set(yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"])
    wrong: list[str] = []
    for diagram in gen_diagrams.DIAGRAMS:
        for node in diagram.nodes:
            if blocks.ROLES[node.role][0] == "container" and node.title not in services:
                wrong.append(f"{diagram.name}: {node.title!r}")
    assert wrong == []
    # every service is on the map, and every component page is a container or the zone
    on_map = {n.title for n in next(d for d in gen_diagrams.DIAGRAMS if d.name == "map-system").nodes}
    assert services <= on_map, services - on_map
    pages = {p.stem for p in (DOCS / "components").glob("*.md")} - {"README", "observability"}
    assert pages <= services, pages - services
