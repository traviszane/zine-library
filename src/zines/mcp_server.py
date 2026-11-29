"""Local MCP server (stdio) with read-only tools over the published zine library.

Run: python -m zines.mcp_server  (or: make mcp)
"""

from __future__ import annotations

import random

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import library
from .config import load_config

mcp = MCPServer("zines")
_rng = random.Random()


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def random_zine(language: str, topic: str | None = None, vibe: str | None = None) -> dict:
    """Hand over one random published zine readable in `language` (ISO 639-1 code: en, es, pt,
    fr, de, it, ja, zh, ko, ar), optionally matching a topic (e.g. "Music & Punk") and/or a
    vibe word (e.g. "gritty"). Returns title, origin, topics, vibes, the About note in that
    language, license and links. Returns {"found": false} when nothing matches."""
    config = load_config()
    z = library.shuffle(library.published(config), language, topic, vibe, rng=_rng)
    if z is None:
        return {"found": False, "language": language, "topic": topic, "vibe": vibe}
    return {"found": True, **library.summary(z, language, config.section("site").get("url", ""))}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def search_zines(query: str) -> dict:
    """Search published zines by country, city, publisher or collective, language (code or
    name), year, topic, vibe, subject, title or maker. Every word must match. Example queries:
    "Argentina 1997", "punk gritty", "Spanish", "Rosario". Returns up to 50 results."""
    config = load_config()
    results = library.search(library.published(config), query)
    site = config.section("site").get("url", "")
    return {"query": query, "count": len(results),
            "results": [library.summary(z, None, site) for z in results[:50]]}


def main() -> None:
    mcp.run()  # stdio transport


if __name__ == "__main__":
    main()
