# Zine Room

Zines from all over the world, translated into your language. Pull one at random or browse the
whole library, kind of like digging through the zine pile at a little shop in a city you're only
visiting.

- **Live site:** https://zineroom.traviszane.com/
- **JSON feed:** [`data/catalog.json`](https://zineroom.traviszane.com/data/catalog.json) and
  `data/zines/<id>.json`, documented in [docs/feed.md](docs/feed.md)

Pick a language (each one shows how many zines you can read in it), optionally a topic or a vibe,
and pull one out. Every zine gets a short "About this zine" note, which is the backstory a shop clerk
would give you. It opens in a booklet reader: two-page spreads on desktop, swipeable pages on phones,
arrow keys, and the original scan, the translation, side by side or overlaid.

## How it works

1. **Collect** (`make collect`): searches the Internet Archive for zines and fanzines. It keeps only
   licenses that allow translation (CC0, public domain, CC BY, BY-SA, BY-NC, BY-NC-SA) and skips ND,
   unknown and missing licenses. It drops theses, journals and institutional newsletters, keeps
   4-80 pages, and checks that IIIF page images load. Only metadata is stored.
2. **Read and translate** (`make daily`, GitHub Actions daily): Gemini reads the page images in
   batches, checks the item is really an independent zine, picks topics and vibes, and writes an
   About note from facts in the zine and its metadata only. It then translates the zine into English,
   Spanish, Portuguese, French, German, Italian, Japanese, Chinese, Korean and Arabic, one language per
   request. A hard cap of 100 Gemini requests per day applies, and unfinished work waits for the next run.
3. **Screen**: before translation, one more request checks each zine for hate speech and for
   right-wing politics; those zines are left out. Anything else flagged (explicit or personal
   content, unclear licenses, doubtful zine checks, ungrounded facts) stays hidden until approved.
4. **Publish**: after each daily run, zines that passed go live; GitHub Pages builds the static site
   and JSON feed from `main`.

Scans are never copied. The reader loads them from the Internet Archive's IIIF service. It requests
only the pages on screen plus the next spread, at screen-sized resolutions, and lets the browser cache
them. No ads, no analytics, no tracking.

## Run it

```bash
make setup && make test
cp .env.example .env            # add GEMINI_API_KEY (free: https://aistudio.google.com/apikey)
make collect
APP_PROVIDER=gemini make daily
make serve                      # http://localhost:8000
```

Agents and contributors: read [AGENTS.md](AGENTS.md) first.

## To do once the site is live

- **Email the Internet Archive** (info@archive.org) to tell them about the project. Say how it uses
  their IIIF image service (lazy, screen-sized, cached, credited) and offer a contact for any concerns.
- Custom domain: `site/CNAME` holds `zineroom.traviszane.com`; DNS needs a CNAME record
  `zineroom` → `traviszane.github.io`. HTTPS is enforced in the repo's
  Pages settings.

## Open this in any coding agent

This repo works the same in Google Antigravity, Gemini CLI, Claude Code or any agent that reads
`AGENTS.md`. Nothing here needs a Claude account.

- **Instructions:** [AGENTS.md](AGENTS.md) holds everything an agent needs. `CLAUDE.md` is a
  one-line pointer to it. Skills live in `.agents/skills/<name>/SKILL.md`, which Antigravity
  reads directly (`.claude/skills` is a link to the same folder).
- **Test command:** `make setup && make test`. It runs offline and needs no keys.
- **AI calls:** every model call goes through `ask()` in `src/zines/ai.py`, on the Gemini free
  tier. Put `GEMINI_API_KEY` in `.env` locally (copy `.env.example`); GitHub Actions read the
  repo secret of the same name.
- **MCP server:** `make mcp` starts it on stdio. To add it in Antigravity, see "MCP server" in
  AGENTS.md.
- **Schedules:** the daily pipeline runs in GitHub Actions (`.github/workflows/daily.yml`), not in any agent.

## License

Code: MIT, see [LICENSE](LICENSE). Each zine keeps its own license, linked on its page. Translations of
share-alike zines are shared under the same license.
