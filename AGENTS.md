# AGENTS.md

The single source of instructions for any coding agent (Claude Code, Google Antigravity,
Gemini CLI, Codex, Cursor, etc.). `CLAUDE.md` only imports this file. Keep this file current.

## What this project is

**Zine Room** (https://zineroom.traviszane.com) is a hidden library that hands visitors a random independent zine from
anywhere in the world, in their language. A collector finds openly licensed zines on the Internet
Archive and catalogs their metadata. A daily job has Gemini read the page scans, check that each item
really is an independent zine, pick topics and vibes, write a grounded "About this zine" note, and
translate everything into ten languages. A screen keeps out hate speech and right-wing politics, and
anything else flagged is held; everything that passes publishes automatically after each daily run. The output is a static site on GitHub Pages: a
language/topic/vibe shuffle and a booklet reader that loads scans from the Internet Archive's IIIF
service, plus a library view (`#/library`) that shows every zine's cover with language, topic, vibe,
search and sort controls. It also publishes a documented JSON feed and a read-only MCP server. It costs $0 to run on the
Gemini free tier, under a daily request cap.

## How to run

Python 3.11+ and `make`.

```bash
make setup    # create .venv, install, enable pre-commit test hook
make test     # all tests, offline
make collect  # search the Internet Archive -> data/catalog/ (incremental, polite)
make daily    # read + translate until the daily cap, up to 10 zines (needs APP_PROVIDER=gemini; fake = dry run)
make summary  # summary of zines added since a git ref (zines summary --base <ref>)
.venv/bin/zines health  # is the pipeline still producing zines? (exit 1 + problems if not)
make build    # site + JSON feed -> _site/
make serve    # build, then serve _site/ at http://localhost:8000
make preview  # local review: also shows held zines, marked
make mcp      # start the MCP server on stdio
make eval     # score prompts against evals/examples.jsonl (use APP_PROVIDER=gemini)
```

Real AI calls: `cp .env.example .env`, add `GEMINI_API_KEY`, then prefix a command with
`APP_PROVIDER=gemini`. Keep `provider = "fake"` in `config.toml` so tests and CI stay offline.

## Folder map

| Path | What it holds |
|---|---|
| `config.toml` | Model, request cap, batch size, target languages, curated topics/vibes, collector queries and filters, paths |
| `src/zines/ai.py` | `ask()`: the only way to call an AI model (text + optional page images, counted against the cap) |
| `src/zines/providers/` | One small adapter per provider (`fake.py`, `gemini.py`) plus the registry |
| `src/zines/budget.py` | Daily request cap (`Budget`) and per-day ledger |
| `src/zines/ia.py` | Polite Internet Archive client: search, IIIF manifests, page images |
| `src/zines/licenses.py` | License rules (accept CC0/PD/BY/BY-SA/BY-NC/BY-NC-SA; reject ND/unknown/missing; flag unclear) |
| `src/zines/geo.py` | Language and country normalization (pycountry) |
| `src/zines/collect.py` | `zines collect`: search → license → non-zine filter → IIIF check → catalog |
| `src/zines/daily.py` | `zines daily`: reading → synthesis + grounding → translation, with queue and cap |
| `src/zines/health.py` | `zines health`: checks the pipeline after every daily run; fails the run (GitHub emails the owner) on a stall |
| `src/zines/weekly.py` | Summary of zines added since a git ref (`zines summary`) |
| `src/zines/library.py` | Published zines: per-language counts, shuffle, search |
| `src/zines/site.py` | `zines build`: static site + JSON feed into `_site/` |
| `src/zines/mcp_server.py` | MCP tools `random_zine` and `search_zines` (read-only) |
| `src/zines/cli.py` | The `zines` command |
| `prompts/` | `read_pages.md`, `synthesize.md`, `translate.md` (+ `hello.md` demo); `prompts/fake/` canned replies |
| `schemas/` | AI output schemas (`page_batch`, `synthesis`, `translation`) and feed schemas (`feed_catalog`, `feed_zine`) |
| `site/` | Front end: `index.html`, `about.html`, `app.js`, `i18n.js`, `theme.js` (light/dark toggle), `styles.css`, `fonts/` (self-hosted Anton, OFL), `favicon.ico` (same as traviszane.com), `CNAME` (no build step, no dependencies) |
| `docs/feed.md` | JSON feed documentation (copied to `_site/data/README.md`) |
| `data/catalog/` | `candidates.jsonl` (accepted metadata), `rejected.jsonl` (ids + reasons), `collect_report.json` |
| `data/work/` | Per-zine processing state; the queue for unfinished work |
| `data/usage/` | Gemini requests per day (`requests.json`) and a log of every run (`runs.jsonl`) |
| `library/zines/` | Finished zines (one JSON each). Published if screened and unflagged (or approved); see `library.publishable` |
| `evals/` | `examples.jsonl` and `run_eval.py` |
| `tests/` | pytest suite; fakes for the Internet Archive and Gemini in `conftest.py`; no network |
| `.agents/skills/` | Agent Skills; `.claude/skills` is a symlink to it |
| `private/` | Gitignored. Personal files only; never referenced by committed code |

## Rules

1. **All AI calls go through `zines.ai.ask()`.** Never import an AI SDK anywhere else except in a
   provider adapter in `src/zines/providers/`.
2. **Prompts live in `prompts/`** as `.md` files. No prompt text in Python code.
3. **AI output must be JSON validated against a schema in `schemas/`.** Call
   `ask(prompt, inputs, "<schema_name>")`. Plain-text output (no schema) is only for throwaway
   demos like `hello`.
4. **Tests must pass before every commit.** Run `make test`. The pre-commit hook enforces this
   once `make setup` has run. Tests never touch the network; use the fakes in `tests/conftest.py`.
5. **No scraping of LinkedIn, X or Reddit**, by any method.
6. **Auto-publishing, with a screen.** The owner chose (2026-12-04) to publish finished zines without
   reviewing each one. A zine publishes only if it passed the screen (rule 14) and has no flags.
   Flagged zines stay hidden until a human sets `"review": {"approved": true}`. Nothing else posts
   publicly without the owner's say-so.
7. **Private data never goes in the repo.** Secrets live in `.env` (gitignored) and GitHub Actions
   secrets. Personal files go in `private/`. Never print or log API keys.
8. Models and paths are set in `config.toml`, never hard-coded.
9. $0 to run: free-tier models only unless the owner says otherwise.

### Project rules

10. **Never copy scans into the repo.** Store only metadata and text. Pages are shown from the
    Internet Archive's IIIF image service.
11. **License rule:** accept only CC0, public domain, CC BY, CC BY-SA, CC BY-NC and CC BY-NC-SA.
    Reject any ND license and any unknown or missing license. Record the license URL exactly as the
    uploader stated it, and flag anything unclear for review.
12. **Grounding rule:** origin fields (publisher, collective, city, country, year) and the About
    note use only facts in the zine's pages or its Internet Archive metadata. Unknown stays blank.
    `daily.ground_origin` enforces this in code; don't weaken it.
13. **Daily cap:** `[budget].daily_requests` (default 100) counts every Gemini attempt, retries
    included. The owner's other projects share the same free allowance. Unfinished work is queued.
14. **Content check and screen:** the reading step flags explicit, hateful or personal-information
    content. None of these hold a zine (`[publish].non_blocking_flags`, the owner's choice): explicit
    content and printed contact details publish, and the rough "hateful" flag defers to the screen. The owner's screen (`prompts/screen.md`, one text-only
    request after synthesis, before translation) makes the hate call: it keeps out explicit, harmful
    hate speech (not a stray slur in crude humor or parody) (racist, anti-Black,
    anti-immigrant, antisemitic, homophobic, transphobic, misogynist...) and zines advocating
    Republican, conservative, right-wing, nationalist or reactionary politics. Excluded zines are
    never translated or published. Zines finished before the screen existed are screened at the
    start of the next run and stay unpublished until then. Don't weaken the screen.
15. **Courtesy to the Internet Archive:** a descriptive User-Agent, a delay between requests, honor
    Retry-After. On the site: lazy-load only the pages on screen plus the next spread (library
    covers load lazily as they scroll into view), use screen-sized images, and keep the credit line
    and IA link on every zine. A reader must never be sent to the Internet Archive to see a page
    (owner, 2026-12-08): `sturdyImg` in `site/app.js` tries IIIF, then the same page file from
    archive.org's download service, then retries with backoff, showing the page's text meanwhile.
16. **Site:** non-commercial, no ads, no analytics, no tracking, no third-party fonts or scripts.
17. **Branding:** Zine Room keeps its own riso back-room look, with ties to traviszane.com: the
    shared favicon, The Writer green (`--writer`) as a riso ink, Anton for the wordmark only, and an
    "a project by Travis Zane" footer link. Colors are tokens in `site/styles.css`; light mode
    redefines them (system setting by default, ☀/☾ toggle saved in localStorage).
18. **Visitor safety.** Zine data comes from strangers (IA uploaders) and an AI model, so:
    the site never uses `innerHTML`/`eval`; all text goes in as text (`el()` in `app.js`).
    Links and images pass `safeUrl()` (same-site, or HTTPS on archive.org / creativecommons.org /
    traviszane.com). `site.safe_zine()` checks ids, page image hosts and license URLs at build time
    and rebuilds the IA links from the id. Both pages carry a strict Content-Security-Policy meta
    tag (no inline scripts or styles; images only from self and archive.org); keep it, and update
    it if a new source is ever truly needed. Workflows pin actions to commit SHAs (Dependabot
    updates them) and give the Gemini key to the one step that uses it.
19. **Site copy is the owner's voice, not an AI's** (owner, 2026-12-13). Short, plain, a bit playful
    ("read whatever you fancy!"). No AI tells: no "catches your eye", "dive in", "curated", "whether
    you're…", "not just X but Y", tidy rule-of-three lists or em-dash flourishes. Translations
    should keep the same casual tone. When in doubt, ask the owner for the wording.

## How `ask()` works

`ask(prompt_name, inputs, schema_name=None, *, images=None, budget=None)`:
1. loads `prompts/<prompt_name>.md` and replaces each `{name}` with `inputs["name"]`
   (non-strings are JSON-encoded; a missing input is an error);
2. calls the provider named in `config.toml` (or `APP_PROVIDER`), passing `images`
   (a list of `(bytes, mime_type)`);
3. before every attempt calls `budget.take()`, which raises `CapReached` at the daily cap;
4. retries with exponential backoff on rate limits (`[ai.retry]` in config);
5. if `schema_name` is given, parses the reply as JSON, validates it against
   `schemas/<schema_name>.json` and returns a dict; otherwise returns the text.

To add a prompt: write `prompts/<name>.md`, `schemas/<name>.json`, and a canned
`prompts/fake/<name>.json`.

### Switching providers

Write `src/zines/providers/<name>.py` with
`complete(prompt, *, config, prompt_name, schema, images) -> str`, raise `RateLimitError` for
retryable errors, register it in `PROVIDERS` in `src/zines/providers/__init__.py`, and set
`provider`/`model` in `config.toml`. Nothing else changes.

## The daily pipeline

Per zine, with state in `data/work/<id>.json`:
1. **Reading** (`read_pages`): up to 6 page images per request (IIIF `!1400,1400`). Each request
   returns page text with [bracketed layout notes], a zine/not-zine verdict, topics, vibes, origin
   with evidence, facts and content flags.
2. **Synthesis** (`synthesize`, text only): the final verdict, 1-2 topics, 2-3 vibes, origin,
   a one-line description, and the About note in English and the original language. Origin values
   not found in the sources are blanked. About notes that mention unverified years are flagged.
   `not_zine` → rejected before translation.
2b. **Screen** (`screen`, text only): hate speech or right-wing politics → `excluded` before
   translation.
3. **Translation** (`translate`): `languages_per_request` (3) target languages per request, every
   target except the original. Pages are split into parts only when the estimated output
   (`chars / chars_per_token × languages`) would exceed `output_fill × max_output_tokens`. Partial
   replies are kept; later requests ask only for the missing language/page pairs.
4. The result goes to `library/zines/<id>.json`, with `flags`, `review.approved` (false when
   flagged) and `processing.screen`.

A typical 20-page zine uses 4 + 1 + 1 + 1 + 3 = 10 requests (reading + synthesis + screen + notes +
3 translation requests), so the 100-request cap finishes about 8-10 zines a day.

Page images for reading come from IIIF at `image_size`, or at `max` when the scan is smaller than
that box (IIIF answers HTTP 400 rather than upscale); on errors, `IAClient.image` falls back to
`max`, then to the same file from archive.org's download service. A zine whose images fail in
`max_fetch_failures` runs is marked failed so it stops taking a slot.

## Failures and alerts

**Scheduled jobs must not fail for the wrong reason** (a failed run emails the owner): bot data
commits use `git commit --no-verify` with a `pull --rebase` push retry; the nightly `make test`
only warns (code is tested on every push); tests never depend on today's date or the live
`data/`/`library/` files; anything that can get stuck heals itself. Fail a run only for
something the owner must fix.

- **Gemini overloaded** (503/429 after retries): not counted against the zine; the run stops after
  two of these and keeps the allowance for the next run.
- **Gemini refuses to transcribe a batch** ("blocked the reply", e.g. RECITATION or
  PROHIBITED_CONTENT) twice: those pages are kept with no text (scan only) and the zine continues.
  If more than half the batches are blocked, the zine fails. A blocked reply is retried once
  in the same run, so a refused batch or step is settled the same night, not over several days.
- **Stuck zines** heal themselves: one still in progress after `[daily] give_up_after_days` (5)
  is marked failed (`"gave_up"` in its work file) and the queue moves on, before the health
  check's 7-day limit could fire.
- **Other errors** (invalid JSON, untranslated notes, partial pages with nothing usable) count
  toward `max_step_failures` per step; image downloads toward `max_fetch_failures`.
- **`zines health`** runs at the end of every daily job (`[health]` in config.toml). It fails the run
  when no zine finished in 3 days, requests stay under 50/day for 3 days, no run happened in 36
  hours, a zine is in progress over 7 days, over 40% of the week's zines failed, or the catalog
  backlog drops under 30. GitHub emails the owner about failed runs; the run summary lists the
  problems. When it fires, read the summary, fix the cause, and reset affected
  `data/work/<id>.json` files (`"status"` back to `reading`/`translating`).

## Branches and publishing

- `daily.yml` (13:17 UTC, backup 21:43 UTC): runs `make collect` and `make daily` on `main`,
  commits `data/` and `library/` to `main` (always, even after a failed step, so the request ledger
  is kept), then starts `pages.yml` (pushes made with `GITHUB_TOKEN` don't trigger it).
- `pages.yml` (push to `main` or started by `daily.yml`): `make test && make build`, then deploys
  `_site/` to GitHub Pages.
- `test.yml`: `make setup && make test` on every push and pull request.

To approve a held zine, edit `library/zines/<id>.json` on `main` and set
`"review": {"approved": true, "notes": "why"}`. To drop one, delete the file.

## MCP server

`src/zines/mcp_server.py` uses the official MCP Python SDK v2 (`MCPServer`) over stdio. It reads
`library/zines` (published zines only):

- `random_zine(language, topic=None, vibe=None)`
- `search_zines(query)`: every word must match a country, city, publisher, collective, language,
  year, topic, vibe, subject, title or maker.

Connect it (replace `/ABS/PATH`): `claude mcp add zines -- /ABS/PATH/.venv/bin/python -m zines.mcp_server`,
or add to `.mcp.json` / Gemini CLI / Antigravity / Claude Desktop config:

```json
{"mcpServers": {"zines": {"command": "/ABS/PATH/.venv/bin/python", "args": ["-m", "zines.mcp_server"], "cwd": "/ABS/PATH"}}}
```

Tools that write or post anything would fall under rule 6. Don't add them without the owner's say-so.

## Skills

Skills live in `.agents/skills/<name>/SKILL.md`; `.claude/skills` is a symlink to `../.agents/skills`.

- `start-new-project`: how this repo was created from the template (kept for reference).
