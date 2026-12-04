import httpx
import respx

from bdagent.sources.web import fetch_page, html_to_text, site_pages

HTML = """<html><head><title>Fixit</title><script>var x = 'SECRET';</script><style>.a{}</style></head>
<body><h1>Fixit Mobile Repair</h1><p>Founded by Ravi Kumar, Owner.</p>
<a href="/about-us">About</a> <a href="https://fixit.in/contact">Contact</a>
<a href="https://facebook.com/fixit">FB</a> <a href="/products/case">Case</a></body></html>"""


def test_html_to_text_drops_scripts_and_styles():
    t = html_to_text(HTML)
    assert "Ravi Kumar, Owner" in t and "SECRET" not in t and ".a{}" not in t


@respx.mock
def test_fetch_caches_and_reuses(store):
    route = respx.get("https://fixit.in/").mock(return_value=httpx.Response(200, html=HTML))
    with httpx.Client() as c:
        t1 = fetch_page("https://fixit.in/", store, c)
        t2 = fetch_page("https://fixit.in/", store, c)
    assert "Ravi Kumar" in t1 and t1 == t2
    assert route.call_count == 1
    assert store.page("https://fixit.in/") == t1


@respx.mock
def test_fetch_404_returns_empty(store):
    respx.get("https://fixit.in/x").mock(return_value=httpx.Response(404))
    with httpx.Client() as c:
        assert fetch_page("https://fixit.in/x", store, c) == ""


@respx.mock
def test_fetch_network_error_returns_empty(store):
    respx.get("https://down.in/").mock(side_effect=httpx.ConnectError("boom"))
    with httpx.Client() as c:
        assert fetch_page("https://down.in/", store, c) == ""


def test_site_pages_same_domain_matching_only():
    pages = site_pages("https://fixit.in/", HTML)
    assert "https://fixit.in/about-us" in pages and "https://fixit.in/contact" in pages
    assert not any("facebook" in p for p in pages)
    assert not any("products" in p for p in pages)
