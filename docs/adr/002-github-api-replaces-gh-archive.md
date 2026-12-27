# ADR-002: Read GitHub Activity from the GitHub API Instead of GH Archive

- **Status:** Accepted
- **Date:** 2026-12-27
- **Deciders:** Jimin Song
- **Changes:** ADR-001 decisions 3 and 5, for the GitHub signals the site shows and scores

## Context

GH Archive's public files have been missing most events since October 2026 ([gharchive.org #326](https://github.com/igrigorik/gharchive.org/issues/326)). The same hour (14:00 UTC) held 165,773 events on 2026-07-22 and 3,102 on 2026-12-25.

`gh-archive-lakehouse` is not the cause. Its 696 raw files from 2026-11-28 to 2026-12-26 have the same sizes as the public files, and the event counts for December 24 and 25 match its silver table. For the 36 tracked repos together, that left 1 to 4 stars per day.

## Decision

1. Stars, commits, and contributors come from the GitHub REST API and are stored in `github_api_daily_metrics`. Stars use the daily [star history endpoint](https://docs.github.com/en/rest/activity/starring), so past days can be filled in.
2. A contributor is a person who committed to the default branch or opened an issue or pull request that day. Bots are left out. Comments, reviews, and forks no longer count.
3. `github_daily_metrics` is still collected and audited, and never overwritten, but the API and the site no longer read it.
4. The data quality badge shows how many of the last 30 days have GitHub API data.

## Alternatives

- **OpenDigger's mirror of GH Archive:** reported at about 9.6 GB per day, against about 0.1 GB now, to follow 36 repos.
- **Keep GH Archive and show `degraded`:** honest, but the contributor counts would still feed Adoption.

## Consequences

- The Actions token allows 1,000 requests per hour. A daily run stays far below that. A long backfill may stop at the limit and continues when it is run again.
- Commits keep the date they were made, so work merged later raises past days. Each run reads the last 7 days again. The newest days can still look slightly low.
