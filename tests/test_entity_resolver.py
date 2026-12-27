"""Unit tests for StackPulse seed catalog loading and deterministic entity resolution."""

from pathlib import Path

from stackpulse import EntityResolver, extract_topic_tags, load_seed_catalog
from stackpulse.entity_resolver import normalize_url

SEED_PATH = Path(__file__).resolve().parent.parent / "seed" / "projects.yaml"


def _resolver() -> EntityResolver:
    return EntityResolver(load_seed_catalog(SEED_PATH))


def test_seed_catalog_loads_36_unique_projects() -> None:
    catalog = load_seed_catalog(SEED_PATH)
    assert len(catalog.projects) == 36
    assert len(catalog.by_id()) == 36
    assert "duckdb" in catalog.by_id()
    assert "apache-iceberg" in catalog.by_id()


def test_normalize_url_strips_www_query_and_trailing_slash() -> None:
    assert (
        normalize_url("https://www.GitHub.com/duckdb/duckdb/?tab=readme#top")
        == "github.com/duckdb/duckdb"
    )
    assert normalize_url("github.com/apache/iceberg/releases/") == "github.com/apache/iceberg/releases"


def test_github_url_match_has_highest_confidence() -> None:
    resolver = _resolver()
    matches = resolver.resolve(
        text="Check out DuckDB 2.0 release notes!",
        urls=["https://github.com/duckdb/duckdb/releases/tag/v2.0.0"],
        hashtags=["duckdb"],
    )
    assert len(matches) == 1
    m = matches[0]
    assert m.project_id == "duckdb"
    assert m.match_method == "github_url"
    assert m.match_confidence == 1.00
    assert "release" in m.topic_tags


def test_url_prefix_boundary_avoids_repo_collision() -> None:
    resolver = _resolver()
    matches = resolver.resolve(
        text="Great extension",
        urls=["https://github.com/duckdb/duckdb-wasm"],
    )
    # Must NOT match unrelated prefix like github.com/duckdb/duckdb-other as exact duckdb/duckdb repo
    assert matches == []


def test_package_url_matches_pypi_and_npm() -> None:
    resolver = _resolver()
    matches = resolver.resolve(
        text="Benchmarking pyiceberg and duckdb-wasm throughput today",
        urls=[
            "https://pypi.org/project/pyiceberg/0.8.0/",
            "https://www.npmjs.com/package/@duckdb/duckdb-wasm",
        ],
    )
    by_id = {m.project_id: m for m in matches}
    assert by_id["apache-iceberg"].match_method == "package_url"
    assert by_id["apache-iceberg"].match_confidence == 0.95
    assert by_id["duckdb"].match_method == "package_url"
    assert "benchmark" in by_id["duckdb"].topic_tags


def test_ambiguous_keywords_require_context() -> None:
    resolver = _resolver()
    assert resolver.resolve(text="Fresh iceberg lettuce salad for lunch") == []
    assert resolver.resolve(text="Saw a cute redpanda at the zoo") == []
    assert resolver.resolve(text="Reading Kafka's Metamorphosis again") == []

    # With technical context, ambiguous terms match with keyword_ctx confidence (0.70)
    matches = resolver.resolve(text="Tuning our Apache Kafka streaming pipeline lag on Iceberg tables")
    by_id = {m.project_id: m for m in matches}
    assert by_id["apache-kafka"].match_method == "keyword"
    assert by_id["apache-iceberg"].match_method == "keyword"
    assert by_id["apache-iceberg"].match_confidence == 0.70


def test_hashtag_matches_with_085_confidence() -> None:
    resolver = _resolver()
    matches = resolver.resolve(
        text="Anyone seeing OOM crash with #cnpg operator after upgrade?",
        hashtags=["cnpg"],
    )
    assert len(matches) == 1
    assert matches[0].project_id == "cloudnative-pg"
    assert matches[0].match_method == "hashtag"
    assert matches[0].match_confidence == 0.85
    assert set(matches[0].topic_tags) >= {"incident", "release"}


def test_extract_topic_tags_multiple_categories() -> None:
    tags = extract_topic_tags("v1.2 release benchmark shows 3x faster p99 latency after fixing CVE-2026-1234")
    assert tags == ("benchmark", "incident", "release")
