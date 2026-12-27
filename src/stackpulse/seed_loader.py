"""Load and validate seed/projects.yaml for StackPulse entity resolution."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class KeywordRule:
    term: str
    requires_ctx: bool = False


@dataclass(frozen=True)
class SeedProject:
    project_id: str
    display_name: str
    category: str
    github: str
    pypi: tuple[str, ...] = ()
    npm: tuple[str, ...] = ()
    crates: tuple[str, ...] = ()
    dockerhub: tuple[str, ...] = ()
    hashtags: tuple[str, ...] = ()
    keywords: tuple[KeywordRule, ...] = ()

    @property
    def github_url_prefixes(self) -> tuple[str, ...]:
        slug = self.github.strip("/").lower()
        return (f"github.com/{slug}",)

    @property
    def package_url_prefixes(self) -> tuple[str, ...]:
        urls: list[str] = []
        for pkg in self.pypi:
            urls.append(f"pypi.org/project/{pkg.lower()}")
        for pkg in self.npm:
            urls.append(f"npmjs.com/package/{pkg.lower()}")
        for pkg in self.crates:
            urls.append(f"crates.io/crates/{pkg.lower()}")
        for img in self.dockerhub:
            urls.append(f"hub.docker.com/r/{img.lower()}")
        return tuple(urls)


@dataclass(frozen=True)
class SeedCatalog:
    version: int
    context_terms: tuple[str, ...]
    projects: tuple[SeedProject, ...] = field(default_factory=tuple)

    def by_id(self) -> dict[str, SeedProject]:
        return {p.project_id: p for p in self.projects}


def _validate_and_build(raw: dict[str, Any]) -> SeedCatalog:
    version = int(raw.get("version", 1))
    context_terms = tuple(str(t).strip().lower() for t in raw.get("context_terms", []) if str(t).strip())
    raw_projects = raw.get("projects", [])
    if not isinstance(raw_projects, list) or not raw_projects:
        raise ValueError("seed/projects.yaml must contain a non-empty 'projects' list")

    seen_ids: set[str] = set()
    projects: list[SeedProject] = []
    for entry in raw_projects:
        pid = str(entry["project_id"]).strip()
        if not pid:
            raise ValueError("project_id cannot be empty")
        if pid in seen_ids:
            raise ValueError(f"Duplicate project_id: {pid}")
        seen_ids.add(pid)

        github = str(entry["github"]).strip()
        if "/" not in github:
            raise ValueError(f"Invalid github slug '{github}' for project '{pid}'")

        keywords: list[KeywordRule] = []
        for kw in entry.get("keywords", []) or []:
            term = str(kw["term"]).strip().lower()
            if not term:
                raise ValueError(f"Empty keyword term for project '{pid}'")
            keywords.append(KeywordRule(term=term, requires_ctx=bool(kw.get("requires_ctx", False))))

        projects.append(
            SeedProject(
                project_id=pid,
                display_name=str(entry["display_name"]).strip(),
                category=str(entry["category"]).strip(),
                github=github,
                pypi=tuple(str(x).strip() for x in (entry.get("pypi") or ())),
                npm=tuple(str(x).strip() for x in (entry.get("npm") or ())),
                crates=tuple(str(x).strip() for x in (entry.get("crates") or ())),
                dockerhub=tuple(str(x).strip() for x in (entry.get("dockerhub") or ())),
                hashtags=tuple(str(x).strip().lstrip("#").lower() for x in (entry.get("hashtags") or ())),
                keywords=tuple(keywords),
            )
        )

    return SeedCatalog(version=version, context_terms=context_terms, projects=tuple(projects))


def load_seed_catalog(path: str | Path = "seed/projects.yaml") -> SeedCatalog:
    """Load and validate the StackPulse seed catalog YAML file."""
    import yaml  # imported lazily to keep core package import lightweight

    raw_text = Path(path).read_text(encoding="utf-8")
    raw = yaml.safe_load(raw_text)
    if not isinstance(raw, dict):
        raise ValueError(f"Expected mapping at root of {path}")
    return _validate_and_build(raw)
