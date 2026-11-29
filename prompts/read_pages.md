You are reading scanned pages of a publication from the Internet Archive for a library of
independent zines. You receive {page_count} page images, in order. They are pages {page_numbers}
of {total_pages}.

Catalog metadata (typed by the uploader; may be incomplete or wrong):
{metadata}

For these pages, return JSON only:

- "pages": one entry per image, in order, with "page" (the page number given above) and "text":
  a faithful transcription in the original language and spelling. Keep slang, typos, line breaks
  and the reading order of columns. Put short layout notes in square brackets where they help a
  reader, e.g. "[handwritten]", "[collage: newspaper headline]", "[drawing of a cat]",
  "[upside-down text]". For a page with no text, describe it in one bracketed note.
- "language": ISO 639-1 code of the main language of the text ("" if there is no text).
- "is_zine": "verdict" is "zine" for independent, self-published or small-press work (DIY, art,
  music, poetry, politics, comics, scene zines, fanzines, perzines); "not_zine" for academic
  papers, theses, journals, institutional or corporate newsletters, government documents,
  catalogs or commercial magazines; "unsure" otherwise. "reason": one short sentence.
- "topics": 0-2 topics from this list only: {topics}
- "vibes": 0-3 words from this list only: {vibes}
- "origin": "publisher", "collective" (a band, crew, collective or organization behind it),
  "city", "country", "year". ONLY fill a field when it is written on these pages (cover,
  masthead, colophon, back page, contact address) or in the metadata above. Copy names as
  written. Leave the field "" when unknown. Never guess or infer from style, language or slang.
  "evidence": short quotes showing where each filled field came from, e.g. "page 2: 'Rosario, 1999'".
- "facts": up to 6 short facts stated on these pages about who made it, where, when, and what
  scene, community or moment it came from (each with its page number). No interpretation.
- "content": "explicit" (sexually explicit imagery or text), "hateful" (hate speech or slurs
  used to attack a group), "personal_info" (private phone numbers, home addresses of private
  people, ID numbers; published PO boxes and band contact addresses are fine) as true/false,
  and "notes" naming the page and the issue when any is true.
