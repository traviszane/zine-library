# Zine Room

A hidden library that hands you a random independent zine from anywhere in the world, in your
language. It's like finding a zine in a shop in a country you've never visited.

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
3. **Review** (Sundays): finished zines collect on the `review` branch and arrive as one pull request
   per week with a summary. Merging it publishes them. Anything flagged (explicit, hateful or personal
   content, unclear licenses, doubtful zine checks, ungrounded facts) stays hidden until approved.
4. **Publish**: GitHub Pages builds the static site and JSON feed from `main`.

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
  `zineroom` → `traviszane.github.io`. Turn on "Enforce HTTPS" in the repo's Pages settings once
  the certificate is issued.

## License

Code: MIT, see [LICENSE](LICENSE). Each zine keeps its own license, linked on its page. Translations of
share-alike zines are shared under the same license.
