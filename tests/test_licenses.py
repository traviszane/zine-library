import pytest

from zines import licenses


@pytest.mark.parametrize("url,code", [
    ("https://creativecommons.org/publicdomain/zero/1.0/", "cc0"),
    ("http://creativecommons.org/publicdomain/mark/1.0/", "pd"),
    ("https://creativecommons.org/licenses/by/4.0/", "by"),
    ("http://creativecommons.org/licenses/by-sa/3.0/", "by-sa"),
    ("https://creativecommons.org/licenses/by-nc/4.0/deed.es", "by-nc"),
    ("https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode", "by-nc-sa"),
])
def test_accepted(url, code):
    lic = licenses.classify(url)
    assert lic.accepted and lic.code == code and lic.url == url and lic.flags == []


@pytest.mark.parametrize("url,reason", [
    ("https://creativecommons.org/licenses/by-nd/4.0/", "NoDerivatives"),
    ("https://creativecommons.org/licenses/by-nc-nd/3.0/", "NoDerivatives"),
    ("https://creativecommons.org/licenses/nd/1.0/", "NoDerivatives"),
    ("https://www.gnu.org/licenses/gpl-3.0.html", "unknown license"),
    ("https://creativecommons.org/licenses/sampling+/1.0/", "unknown"),
    ("All rights reserved", "unknown license"),
    (None, "missing license"),
    ("", "missing license"),
    ([], "missing license"),
])
def test_rejected(url, reason):
    lic = licenses.classify(url)
    assert not lic.accepted and reason in lic.reason


def test_url_recorded_exactly_and_unclear_cases_flagged():
    raw = " http://creativecommons.org/licenses/by-sa/2.5/ar/ "
    lic = licenses.classify(raw)
    assert lic.code == "by-sa" and lic.url == raw
    assert any("whitespace" in f for f in lic.flags)
    assert any("ported" in f for f in lic.flags)
    assert any("no version" in f for f in licenses.classify("https://creativecommons.org/licenses/by/").flags)
    assert any("several licenses" in f for f in licenses.classify(
        ["https://creativecommons.org/licenses/by/4.0/", "https://creativecommons.org/licenses/by-sa/4.0/"]).flags)
    assert any("conflict" in f for f in licenses.classify(
        "https://creativecommons.org/licenses/by/4.0/", rights="© 1998 All rights reserved").flags)


def test_share_alike():
    assert licenses.share_alike("by-nc-sa") and not licenses.share_alike("by")
