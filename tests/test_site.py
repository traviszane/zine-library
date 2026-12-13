

def test_unsafe_addresses_never_reach_the_site():
    from zines.site import safe_zine
    base = {"id": "z1", "license": {"url": "http://creativecommons.org/licenses/by/4.0/"},
            "source_url": "javascript:alert(1)", "manifest_url": "x",
            "pages": [{"image": "https://iiif.archive.org/iiif/3/z1%2Fp1.jp2", "width": 800, "height": "1;x"}]}
    z = safe_zine(base)
    assert z["license"]["url"] == "https://creativecommons.org/licenses/by/4.0/"
    assert z["source_url"] == "https://archive.org/details/z1" and z["pages"][0]["height"] is None
    assert safe_zine({**base, "license": {"url": "javascript:alert(1)"}})["license"]["url"] == ""
    assert safe_zine({**base, "license": {"url": "https://creativecommons.org.evil.com/x"}})["license"]["url"] == ""
    assert safe_zine({**base, "id": "../../index"}) is None
    assert safe_zine({**base, "pages": [{"image": "https://evil.example/iiif/x"}]}) is None
    assert safe_zine({**base, "pages": [{"image": 'https://iiif.archive.org/iiif/x"onerror="'}]}) is None


def test_pages_have_a_strict_content_security_policy():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "site"
    for name in ("index.html", "about.html"):
        html = (root / name).read_text()
        assert "default-src 'none'; script-src 'self'" in html, name
        assert "unsafe-inline" not in html and "unsafe-eval" not in html
        assert "<script>" not in html and " style=\"" not in html and " onclick=" not in html
    js = (root / "app.js").read_text()
    assert "innerHTML" not in js and "eval(" not in js and "function safeUrl" in js
