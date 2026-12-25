PYTHON ?= python3

.PHONY: run render status validate test bootstrap clean-cache

## Daily update (fetch new papers, dedup, enrich, render feeds)
run:
	$(PYTHON) -m secrss run --profile default

## One-off deep backfill: full Crossref history + every scraper edition + DBLP sweep
bootstrap:
	$(PYTHON) -m secrss run --profile bootstrap

## Re-render feeds and site from the local archive (no network)
render:
	$(PYTHON) -m secrss render

## Per-venue archive statistics
status:
	$(PYTHON) -m secrss status

## Validate config, archive stores and rendered feeds
validate:
	$(PYTHON) -m secrss validate

## Run the unit tests
test:
	$(PYTHON) -m pytest tests/ -q

## Clear the local HTTP cache
clean-cache:
	$(PYTHON) -c "from pathlib import Path; from secrss.config import load_settings; from secrss.http import HttpClient; s=load_settings(Path('.')); print('removed', HttpClient(s).clear_cache(), 'cache entries')"
