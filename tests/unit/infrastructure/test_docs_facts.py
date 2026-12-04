"""The counts the README and the architecture docs state match the code (#350,
audit 11#1 / 06#14): ORM classes, engines, built images, routers, migrations.
A new engine or table that forgets the docs fails here."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]


def _facts() -> dict[str, int]:
    from persistence.models import Base

    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    engines = [k for k, v in services.items() if "engines" in (v.get("profiles") or [])]
    core = [k for k, v in services.items() if not v.get("profiles")]
    ib = [k for k, v in services.items() if "ib" in (v.get("profiles") or [])]
    obs = [k for k, v in services.items() if "obs" in (v.get("profiles") or [])]
    build = (ROOT / ".github/workflows/build.yml").read_text(encoding="utf-8")
    images = set(re.findall(r"fx-options-([a-z-]+):sha-", build)) | set(re.findall(r"image: ([a-z-]+)\n\s+dockerfile:", build))
    routers = [p for p in (ROOT / "src/api/routers").glob("*.py") if p.name != "__init__.py"]
    migrations = [p for p in (ROOT / "src/persistence/migrations/versions").glob("*.py") if p.name != "__init__.py"]
    return {
        "orm": len(Base.registry.mappers),
        "engines": len(engines),
        "core": len(core) + len(engines) + len(ib),
        "obs": len(obs),
        "images": len(images - {"${{"}),
        "routers": len(routers),
        "migrations": len(migrations),
    }


def test_readme_counts_match_the_code() -> None:
    f = _facts()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"**{f['core']}-container core stack**" in readme, f
    assert f"optional {f['obs']}-container" in readme, f
    assert f"The {f['engines']} Python engines live behind" in readme, f
    assert f"({f['images']} images → GHCR" in readme, f
    assert f"SQLAlchemy 2 ORM ({f['orm']} classes)" in readme, f
    assert f"main, {f['routers']} routers" in readme, f
    assert f"({f['migrations']} revisions)" in readme, f


def test_architecture_docs_agree() -> None:
    f = _facts()
    overview = (ROOT / "docs/start-here/what-it-does.md").read_text(encoding="utf-8")
    assert f"**core stack is {f['core']} containers**" in overview, f
    assert f"**{f['obs']}-container observability stack**" in overview, f
    backend = (ROOT / "docs/contributing/code-layout.md").read_text(encoding="utf-8")
    assert f"`models.py` ({f['orm']} ORM classes)" in backend and f"{f['routers']} routers" in backend, f
    for doc in ("README.md", "docs/README.md", "docs/contributing/code-layout.md", "docs/start-here/what-it-does.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        for stale in ("scripts/ops/", "scripts/up.ps1", "vol_trading_pca", "ib-gateway:latest"):
            assert stale not in text, (doc, stale)


def test_docs_index_has_no_dead_links() -> None:
    index = (ROOT / "docs/README.md").read_text(encoding="utf-8")
    dead = [link for link in re.findall(r"\]\(([^)#]+\.md)\)", index) if not (ROOT / "docs" / link).exists()]
    assert dead == [], dead


def test_onboarding_works_without_aws_and_limits_are_stated() -> None:
    """#351: a documented no-SSM path and a Known limitations section."""
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert re.search(r"^DB_PASSWORD=\S+", example, re.M), "the one required variable has a placeholder"
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    required = set(re.findall(r"\$\{([A-Z_]+):\?", compose))
    assert required <= {"DB_PASSWORD"}, f"compose requires more than .env.example provides: {required}"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "cp .env.example .env" in readme and "## Known limitations" in readme
    section = readme.split("## Known limitations", 1)[1].split("\n## ", 1)[0]
    assert all(f"| L{i} |" in section for i in range(1, 9))
    assert "real-time web" not in readme.lower()


def test_source_comments_cite_documents_that_exist() -> None:
    """Thirty comments pointed at specs deleted long ago (audit 11, D-11 and
    D-14). Migrations are left as written: they are history."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    cited = re.compile(r"docs/[A-Za-z0-9_./-]+\.md")
    # Exact case: Windows finds `CONVENTIONS.md` for `conventions.md`, Linux does not.
    present = {p.relative_to(root).as_posix() for p in (root / "docs").rglob("*.md")}
    missing: set[str] = set()
    for base, suffixes in ((root / "src", {".py"}), (root / "frontend" / "src", {".ts", ".tsx"})):
        for path in base.rglob("*"):
            if path.suffix not in suffixes or "migrations" in path.parts or path.name == "schema.d.ts":
                continue
            for ref in cited.findall(path.read_text(encoding="utf-8", errors="replace")):
                if ref not in present:
                    missing.add(f"{path.relative_to(root)}: {ref}")
    assert sorted(missing) == []
