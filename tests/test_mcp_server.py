import asyncio
import json

from zines import mcp_server

from test_library import put, zine


def test_random_zine_filters(project):
    put(project, zine("punk", topics=["Music & Punk"], vibes=["gritty"]),
        zine("poems", topics=["Poetry & Lit"], vibes=["dreamy"], about={"en": "a", "es": "una"}),
        zine("held", flags=["content: explicit"], topics=["Poetry & Lit"]))
    for _ in range(20):
        r = mcp_server.random_zine("es", topic="Poetry & Lit")
        assert r["found"] and r["id"] == "poems" and r["about"] == "una" and r["about_language"] == "es"
    assert r["read_url"] == "https://example.test/zines/#/z/poems/es"
    assert mcp_server.random_zine("es", vibe="gritty")["id"] == "punk"
    assert mcp_server.random_zine("es", topic="Photography") == {"found": False, "language": "es", "topic": "Photography", "vibe": None}


def test_search_zines(project):
    put(project, zine("a", city="Rosario"), zine("b", "en", city="Leeds", country="United Kingdom"))
    r = mcp_server.search_zines("Leeds")
    assert r["count"] == 1 and r["results"][0]["id"] == "b"
    assert mcp_server.search_zines("Argentina")["count"] == 1


def test_tools_via_mcp_protocol_are_read_only(project):
    put(project, zine("a"))

    async def call():
        tools = await mcp_server.mcp.list_tools()
        result = await mcp_server.mcp.call_tool("random_zine", {"language": "fr"})
        search = await mcp_server.mcp.call_tool("search_zines", {"query": "rosario"})
        return tools, result, search

    tools, result, search = asyncio.run(call())
    assert {t.name for t in tools} == {"random_zine", "search_zines"}
    assert all(t.annotations.read_only_hint for t in tools)
    assert not result.is_error and json.loads(result.content[0].text)["id"] == "a"
    assert json.loads(search.content[0].text)["count"] == 1
