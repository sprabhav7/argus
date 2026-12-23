# Argus

**Argus is a recursive web crawler that uses a real Chromium browser to discover every reachable link in a web application.** It launches a visible browser via Playwright, navigates to a seed URL, and follows every link — staying scoped to the target domain and its subdomains.

Unlike static crawlers that parse raw HTML, Argus executes JavaScript, waits for dynamic content, and sees the page the way a real user does.

## Why Argus?

- **Real browser rendering** — Playwright drives an actual Chromium instance, so JS-rendered links, SPAs, and client-side routing are all captured
- **Domain-scoped** — automatically stays within the target domain and subdomains; external links are logged but not followed
- **Auth-wall detection** — recognizes login pages and pauses for you to authenticate before continuing the crawl
- **Depth control** — limit crawl depth or let it run unlimited
- **Structured JSON reports** — every crawl produces a machine-readable report with per-page results, timings, and metadata

## Quick Start

### Install

```bash
git clone https://github.com/sprabhav7/argus.git
cd argus
uv sync
uv run playwright install chromium
```

### Run

```bash
# Crawl a site (opens a visible browser)
uv run argus --url https://example.com

# Limit crawl depth to 3 hops
uv run argus --url https://example.com --depth 3

# Custom report output path
uv run argus --url https://example.com --report results.json

# Disable auth-wall detection
uv run argus --url https://example.com --no-auth-detect
```

## CLI Options

| Option | Description | Default |
|--------|-------------|---------|
| `--url` | Seed URL to crawl (required) | — |
| `--depth` | Max crawl depth in hops from seed | Unlimited |
| `--report` | Output path for JSON report | `./argus-report.json` |
| `--auth-timeout` | Seconds to wait for manual login | `120` |
| `--auth-detect` / `--no-auth-detect` | Toggle auth-wall detection | Enabled |

## How It Works

```
Seed URL → BFS Orchestrator → Playwright Browser
                ↓                      ↓
         Scope Filter          Page Processor
         (domain check)        (navigate, wait for JS, extract links)
                ↓                      ↓
         Link Queue ←────── Normalized URLs
                ↓
         JSON Reporter
```

1. **Scope filtering** — each URL is checked against the target domain and subdomains before navigation
2. **Page processing** — Playwright navigates to the page, waits for network idle, and extracts all `<a>` links
3. **Auth detection** — if a login wall is detected (password fields, login buttons, HTTP 401), the crawl pauses for manual authentication
4. **BFS traversal** — discovered links are normalized, deduplicated, and enqueued for the next depth level
5. **Reporting** — results are written to a structured JSON report with schema versioning

## Report Format

Argus outputs a schema-versioned JSON report:

```json
{
  "schema_version": 2,
  "argus_version": "0.1.0",
  "crawl": { ... },
  "assets": { ... },
  "external": { ... },
  "metadata": { ... }
}
```

## Project Structure

```
argus/
├── cli.py          # Typer CLI with URL validation
├── models.py       # CrawlConfig and CrawlResult dataclasses
├── scope.py        # Domain/subdomain scope filter
├── extractor.py    # URL normalization and link extraction
├── browser.py      # Playwright browser lifecycle
├── processor.py    # Page navigation, JS wait, link scraping
├── crawler.py      # BFS orchestrator
├── auth.py         # Auth-wall classifier
├── auth_pause.py   # Interactive auth pause handler
└── reporter.py     # JSON report generation
```

## Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) for package management

## License

MITNC
