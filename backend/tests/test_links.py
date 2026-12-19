import httpx
import pytest

from app.providers.links import HttpLinkChecker

PUBLIC = {"docs.example.org": ["93.184.216.34"], "real.example.org": ["93.184.216.35"],
          "redirect.example.org": ["93.184.216.36"]}


def resolver(host: str) -> list[str]:
    if host in PUBLIC:
        return PUBLIC[host]
    if host == "intranet.example.org":
        return ["10.0.0.5"]
    if host == "mixed.example.org":
        return ["93.184.216.40", "127.0.0.1"]
    raise OSError("no such host")


def checker(handler) -> HttpLinkChecker:
    return HttpLinkChecker(resolver=resolver, transport=httpx.MockTransport(handler))


def page(title: str = "LangChain RAG tutorial") -> httpx.Response:
    return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"},
                          content=f"<html><head><title> {title} &amp; more\n</title>".encode())


def test_public_https_page_passes_with_title():
    result = checker(lambda req: page()).check("https://docs.example.org/rag")
    assert result is not None
    assert result.url == "https://docs.example.org/rag"
    assert result.title == "LangChain RAG tutorial & more"


def test_redirects_are_followed_to_the_real_url():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "redirect.example.org":
            return httpx.Response(302, headers={"location": "https://real.example.org/guide"})
        return page("Guide")

    result = checker(handler).check("https://redirect.example.org/grounding-api-redirect/abc")
    assert result is not None and result.url == "https://real.example.org/guide"


@pytest.mark.parametrize("url", [
    "http://docs.example.org/rag",            # not https
    "javascript:alert(1)",
    "https://intranet.example.org/admin",     # private address
    "https://mixed.example.org/",             # one address is loopback
    "https://127.0.0.1/",
    "https://[::1]/",
    "https://docs.example.org:8443/",         # non-standard port
    "https://user:pw@docs.example.org/",      # credentials in URL
    "https://unknown.example.org/",           # does not resolve
    "ftp://docs.example.org/file",
])
def test_unsafe_or_unresolvable_urls_fail_without_a_request(url):
    calls = []

    def handler(req):
        calls.append(req)
        return page()

    assert checker(handler).check(url) is None
    assert calls == []


def test_redirect_to_a_private_address_is_refused():
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"location": "https://intranet.example.org/secret"})

    assert checker(handler).check("https://redirect.example.org/x") is None


def test_redirect_to_http_is_refused():
    def handler(req):
        return httpx.Response(301, headers={"location": "http://real.example.org/"})

    assert checker(handler).check("https://redirect.example.org/x") is None


@pytest.mark.parametrize("status", [404, 403, 500])
def test_error_pages_fail(status):
    assert checker(lambda req: httpx.Response(status)).check("https://docs.example.org/") is None


def test_redirect_loops_stop():
    def handler(req):
        return httpx.Response(302, headers={"location": "https://redirect.example.org/again"})

    assert checker(handler).check("https://redirect.example.org/start") is None


def test_network_errors_fail():
    def handler(req):
        raise httpx.ConnectError("boom")

    assert checker(handler).check("https://docs.example.org/") is None


def test_non_html_passes_without_title():
    pdf = httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.7")
    result = checker(lambda req: pdf).check("https://docs.example.org/paper.pdf")
    assert result is not None and result.title == ""
