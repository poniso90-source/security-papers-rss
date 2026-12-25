# Security Research Papers RSS Aggregator

A self-contained aggregator that collects **individual research papers** from
major security conferences and workshops, systems and software engineering
conferences, co-located workshops, and research groups such as **VUSec** — and
publishes them as **standard RSS 2.0 feeds** you can add to any reader
(including **Amin's Feed**) with a single URL.

- **One comprehensive feed** covering every venue.
- **One separate feed per conference** and **per workshop** (each workshop is an
  independent venue).
- **Historical coverage** (years of back issues, not just the current year) plus
  automatic discovery of newly published papers via a scheduled GitHub Actions
  job.
- **One RSS item per paper** — never a conference announcement, never a
  duplicate. Papers found by several sources are deduplicated by DOI and
  normalized title.
- **Anti-flood design**: feeds expose the newest N items (main 300, per-venue
  60) so a fresh subscription imports a bounded batch; the complete archive
  lives in the repository data store, not in your reader.
- Runs entirely on **free, official sources** — no API keys required
  (IEEE Xplore adapter is optional).

```
official sites ─┐
Crossref ───────┼─► discover ─► reconcile ─► dedup ─► enrich ─► render ─► docs/feeds/*.xml
(ACM/IEEE/      │   (scrapers,   (merge on   (DOI +   (OpenAlex)  (RSS 2.0,   docs/index.html
 Springer)      │   Crossref,     DOI/title)  fuzzy                per-venue   docs/feeds.opml
 DBLP last ─────┘   DBLP last                title)               caps)
 resort)
```

---

## 1. Quick start (local)

```bash
# Python 3.10+ (3.12 recommended)
pip install -r requirements.txt

# Daily incremental run: fetch new papers, dedup, enrich, render feeds
python -m secrss run --profile default

# One-off deep historical backfill (full Crossref history, every scraper
# edition, full DBLP sweep). Expect 1-3 hours on first use.
python -m secrss run --profile bootstrap

# Inspect what the archive holds
python -m secrss status

# Re-render feeds/site from the local archive (no network)
python -m secrss render

# Validate everything
python -m secrss validate

# Tests
python -m pytest tests/ -q
```

Output lands in `docs/` — ready for GitHub Pages:

```
docs/
├── index.html            # human-readable feed directory
├── feeds.json            # machine-readable feed index
├── feeds.opml            # import ALL per-venue feeds into your reader at once
└── feeds/
    ├── main.xml          # comprehensive feed (all venues)
    ├── sp.xml            # IEEE S&P
    ├── usenix-security.xml
    ├── ccs.xml
    ├── ndss.xml
    ├── ... (one feed per configured venue)
    └── woot.xml
```

## 2. Publish through GitHub Pages (recommended setup)

The repository ships with a workflow (`.github/workflows/update-feeds.yml`)
that runs daily, fetches new papers, commits the updated archive, and
publishes the feeds. Setup takes about two minutes:

1. Create a **public** GitHub repository (e.g. `security-papers-rss`) and push
   this project to it:
   ```bash
   git init && git add -A && git commit -m "Security research papers RSS aggregator"
   git remote add origin https://github.com/<your-username>/security-papers-rss.git
   git push -u origin main
   ```
2. In the repository, open **Settings → Pages → Build and deployment** and set
   **Source = GitHub Actions**.
3. Open the **Actions** tab → enable workflows if asked → select *Update
   security paper feeds* → **Run workflow**. For the first run you may pick
   the `bootstrap` profile to backfill more history (see §6).
4. When the run finishes, your feeds are live at:
   ```
   https://<your-username>.github.io/security-papers-rss/feeds/main.xml
   ```

From then on, everything is automatic: the cron schedule updates the archive
and redeploys the feeds every day. The workflow injects the real Pages URL
into the feeds at render time (you never have to edit a placeholder by hand).

> Prefer the classic branch-based Pages? Set **Settings → Pages → Source =
> Deploy from a branch → main → /docs** and delete the `deploy-pages` job from
> the workflow; the committed `docs/` folder is published directly.

## 3. Using the feeds with Amin's Feed

The project is fully independent of Amin's Feed — you only **add a feed URL**;
nothing on Amin's Feed side needs to change:

| What | URL |
| --- | --- |
| **All papers (recommended)** | `https://<user>.github.io/<repo>/feeds/main.xml` |
| One specific venue | `https://<user>.github.io/<repo>/feeds/<venue-id>.xml` (e.g. `feeds/ndss.xml`) |
| Every per-venue feed at once | import `https://<user>.github.io/<repo>/feeds.opml` |

Every item is a single paper with title, link, DOI, authors, abstract,
publication date, venue, year, publisher, publication type, and PDF link when
publicly available — plain RSS 2.0 with Dublin Core, Content, PRISM (DOI) and
a small project namespace, so ordinary readers display it correctly.

**Anti-flood:** on first subscription a reader imports only the newest items
in the feed file (300 for the main feed, 60 per venue — configurable in
`config/settings.yaml`). New papers appear item-by-item on later refreshes,
and stable GUIDs (DOI links) prevent duplicates when items rotate.

## 4. Sources and priority

Discovery runs per venue in a fixed priority order. Better sources always win;
weaker ones only fill gaps:

1. **Official venue websites** (scrapers) — USENIX (`usenix.org`), NDSS
   (`ndss-symposium.org`), VUSec (`vusec.net` BibTeX export), plus a generic
   config-driven scraper for any other official proceedings page. These
   provide abstracts and public PDF links.
2. **Crossref** — publisher-registered metadata for ACM, IEEE, Springer, De
   Gruyter proceedings (DOI, authors, dates, abstracts where present,
   container titles). Crossref *is* the ACM Digital Library / IEEE Xplore /
   SpringerLink registration layer; dl.acm.org itself blocks automated access,
   so ACM metadata is consumed through the official Crossref records.
3. **OpenAlex** (enrichment only, never a discovery source) — fills missing
   abstracts, topic keywords and open-access PDF URLs by DOI.
4. **DBLP — strictly the last resort.** DBLP has no abstracts or publisher
   data, so it is used only for venue/years that the better sources could not
   cover (e.g. older USENIX editions without DOIs, small workshops). Its
   records never overwrite better metadata. Note: dblp.org is currently
   protected by an anti-bot gateway (Anubis); the adapter makes one polite
   proof-of-work attempt and otherwise skips DBLP gracefully — coverage
   remains intact through the other sources.

Merged records carry provenance: `source` names the discovering source and
`sources` lists every contributor (exposed as `<sec:source>` in the RSS item).

## 5. Venue coverage

Configured in `config/venues.yaml` (49 entries at the time of writing):

- **Security conferences:** IEEE S&P, USENIX Security, ACM CCS, NDSS, AsiaCCS,
  ESORICS, CODASPY, ACSAC, RAID, PETS (PoPETs), EuroS&P, DIMVA, SOUPS, SACMAT,
  WiSec, SecureComm, TrustCom, ICICS, ISC, IFIP SEC.
- **Systems & software conferences:** SOSP, OSDI, USENIX ATC, EuroSys, ASPLOS,
  ISCA, MICRO, PLDI, POPL, OOPSLA, ICSE, FSE (ESEC/FSE), ASE, ISSTA, SANER, MSR.
- **Workshops (each an independent venue with its own feed):** WOOT, EuroSec,
  FOCI, CSET, NDSS BAR, NDSS MADWeb, ACM AISec, WPES, SPMA, MTD, FMSE, HotOS.
- **Research groups:** VUSec — every publication keeps its *actual*
  conference/workshop: recognized venues (CCS, IEEE S&P, USENIX Security,
  NDSS, OSDI, EuroSys, ASPLOS, …) route the paper into that venue's feed and
  deduplication keeps one record; unrecognized venue labels stay in the VUSec
  feed with the original label preserved.

Adding a venue is a YAML entry away — see §8.

## 6. Historical + future coverage and run profiles

Profiles live in `config/settings.yaml`:

| Profile | Crossref history | Scraper editions | DBLP | Use |
| --- | --- | --- | --- | --- |
| `default` | 2018 → (then incremental from last run) | current + next edition | incremental (current + next year) | daily automation |
| `bootstrap` | 2008 → full | every edition back to each venue's `start_year` | full sweep | first deep backfill |
| `sandbox` | 2015 → | 2020–2026 | incremental | fast demo/CI |

New papers are discovered automatically on every scheduled run:

- USENIX/NDSS/VUSec scrapers re-fetch each edition's listing (cached for a
  day) and parse any *new* paper pages.
- Crossref queries each venue from the last successful run minus a 14-day
  overlap window.
- DBLP incremental queries cover the current and next year; a monthly full
  sweep (or the `bootstrap` profile) re-walks complete history.

Venue depth per source is tuned in `config/venues.yaml` via each venue's
`crossref.start_year` and `scraper.start_year` — raise them for deeper or
shallower history.

## 7. What each RSS item contains

For every paper, all available fields are extracted and mapped (unavailable
fields stay empty; nothing is fabricated):

| # | Field | RSS element |
| --- | --- | --- |
| 1 | Paper title | `<title>` |
| 2 | Authors | `<dc:creator>` (one per author) |
| 3 | Abstract | `<description>` + `<content:encoded>` |
| 4 | DOI | `<prism:doi>` (+ DOI link in content) |
| 5 | Direct paper URL | `<link>` / `<guid>` |
| 6 | Official publisher URL | DOI-resolved landing page (content + `sec` fields) |
| 7 | PDF URL (when public) | `<sec:pdf>` (USENIX/NDSS/VUSec/open-access) |
| 8 | Venue name | `<category>` + `<sec:venue>` |
| 9 | Venue acronym | `<sec:acronym>` |
| 10 | Publication year | `<sec:year>` |
| 11 | Exact publication date | `<pubDate>` (RFC-822; month-precision dates use the first of the month, year-only records carry no `pubDate` but expose `<dc:date>`) |
| 12 | Publication type | `<sec:type>` (Conference paper / Workshop paper / Journal paper / …) |
| 13 | Publisher | `<sec:publisher>` |
| 14 | Keywords/topics | `<category domain="keywords">` (when the source provides them) |
| 15 | Citation / bibliographic info | plain-text citation in `<description>` fallback + generated BibTeX stored in the archive (`data/venues/*.json.gz`) |
| 16 | Discovery source | `<sec:source>` (+ full provenance in the archive) |

GUIDs are stable (DOI URL, publisher page, or `urn:secrss:` id), so readers
never duplicate items across refreshes.

## 8. Configuration

### `config/settings.yaml`

| Key | Meaning |
| --- | --- |
| `project.base_url` | Pages base URL; **auto-overridden in GitHub Actions** via `SECRSS_BASE_URL` |
| `project.contact_email` | sent to Crossref/OpenAlex for the polite pool (never published in feeds) |
| `fetch.politeness_delay_ms` | minimum gap between requests to the same host (default 150 ms) |
| `fetch.workers` | concurrent scraper page fetches (default 8) |
| `feeds.main_max_items` / `feeds.venue_max_items` | anti-flood caps (300 / 60) |
| `sources.crossref.rows` / `max_pages` | pagination and safety cap per venue query |
| `sources.openalex.*` | enrichment toggle, minimum year, per-run cap |
| `profiles.*` | the three run profiles described in §6 |

### `config/venues.yaml`

Each venue supports:

- `dblp_stream` — DBLP stream id (e.g. `conf/ccs`, `j/pets`) for the last-resort adapter;
- `crossref.queries[]` — container-title tokens (`container`), DOI `prefixes`,
  `exclude` tokens, PACMPL `issues` codes, and record `type`;
- `scraper` — `engine: usenix` (with `slug` template `…{yy}`/`…{yyyy}`,
  `listing`, `start_year`), `engine: ndss` (+ `start_year`),
  `engine: vusec` (BibTeX export URL + `booktitle_map`),
  or `engine: generic`.

**Adding a conference/workshop:** copy an existing entry, adjust the tokens or
scraper options, and re-run. Workshops are just entries with
`kind: workshop`. To cover an official site without writing code, use the
generic scraper:

```yaml
  - id: my-workshop
    name: Workshop on Example Security
    acronym: EXSEC
    kind: workshop
    field: security
    dblp_stream: conf/exsec
    scraper:
      engine: generic
      publisher: "Example Society"
      listings:
        - url: "https://example.org/exsec2026/papers"
          year: 2026
          item_selector: "li.paper"
          title_selector: "h3"
          link_selector: "a.detail"
          authors_selector: ".authors"
          abstract_selector: ".abstract"
          pdf_selector: 'a[href$=".pdf"]'
          date_text: "2026-06-15"    # optional exact publication date
```

## 9. CLI reference

| Command | Purpose |
| --- | --- |
| `python -m secrss run [--profile P] [--venue a,b] [--source scraper,crossref] [--from-year Y] [--to-year Y] [--no-render|--no-enrich|--no-dedup]` | full pipeline |
| `python -m secrss render` | re-render feeds/site from the local archive |
| `python -m secrss status` | per-venue archive statistics |
| `python -m secrss validate` | validate config, stores and rendered XML (non-zero exit on problems) |

Makefile shortcuts: `make run`, `make bootstrap`, `make render`, `make status`,
`make validate`, `make test`, `make clean-cache`.

## 10. Optional: IEEE Xplore adapter

IEEE proceedings metadata is already covered via Crossref. If you register a
free IEEE Xplore API key and want Xplore-side metadata (document URLs, exact
publication dates) for venues that declare `extra.ieee_punumber`, set the
`IEEE_API_KEY` environment variable before running; the adapter activates
automatically. It is marked experimental because it cannot be exercised
without a key.

## 11. Storage and repository size

The archive is stored per venue as `data/venues/<venue-id>.json.gz`
(deterministic gzip, human-inspectable after gunzip). Only venues whose data
actually changed are rewritten, so daily commits add tiny diffs. Feeds are
capped; the archive is the complete history. `state/state.json` remembers
crossref/DBLP cursors between runs.

## 12. Runtime and politeness

- Every request goes through a per-domain rate limiter (150 ms minimum gap),
  retries with backoff, and a local HTTP cache (`.cache/http`, not committed).
- Crossref uses the polite pool (`mailto` parameter). OpenAlex uses `mailto`
  too and stops gracefully on rate limits.
- Scrapers parse official pages only and skip missing editions (404) silently.
- A daily `default` run typically issues a few hundred requests and finishes
  in 10–30 minutes on GitHub Actions; the one-off `bootstrap` run takes
  longer (1–3 h).

## 13. Troubleshooting

- **DBLP warnings in the log** (`dblp unavailable (anti-bot protection)`) —
  expected when dblp.org challenges datacenter IPs; coverage comes from the
  higher-priority sources. DBLP activates automatically wherever it is
  reachable and always stays last in priority.
- **A venue feed is empty** — check `python -m secrss status`. Common cause:
  wrong Crossref container tokens or DBLP stream id; adjust
  `config/venues.yaml` and re-run that venue:
  `python -m secrss run --venue <id> --profile default`.
- **OpenAlex enrichment stopped early** — rate-limited shared quota; it
  retries on the next scheduled run.
- **Feeds show a placeholder link** — the workflow injects the real Pages URL
  on every run; for local runs export `SECRSS_BASE_URL=https://…/` first.

## 14. Project layout

```
├── config/
│   ├── settings.yaml        # global settings + run profiles
│   └── venues.yaml          # venue catalog (conferences, workshops, groups)
├── secrss/
│   ├── cli.py               # run / render / status / validate
│   ├── config.py            # YAML loading, profiles, env overrides
│   ├── models.py            # Paper record + source ranking
│   ├── normalize.py         # titles, authors, dates, LaTeX cleanup
│   ├── dedup.py             # reconcile + cross-venue dedup + fuzzy pass
│   ├── store.py             # per-venue gzipped JSON archive
│   ├── http.py              # polite client: retries, cache, rate limits
│   ├── bibtex.py            # BibTeX parse/generate, citation strings
│   ├── feeds.py             # RSS 2.0 renderer
│   ├── site.py              # index.html, feeds.json, feeds.opml
│   ├── pipeline.py          # orchestration
│   └── sources/             # crossref, dblp, openalex, usenix, ndss,
│                            # vusec, generic, ieee adapters
├── data/venues/             # committed archive (one gz JSON per venue)
├── docs/                    # GitHub Pages output (feeds, index, OPML)
├── state/                   # run state (cursors, history)
├── tests/                   # unit tests (no network needed)
└── .github/workflows/update-feeds.yml
```

## 15. License

MIT — see [LICENSE](LICENSE).
