"""Favicon, search-engine and link-preview metadata."""

import struct
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import get_settings
from app.db import get_session
from app.main import create_app

pytestmark = pytest.mark.integration

BASE = "https://testserver"


def make_client(session: Session, **overrides: object) -> TestClient:
    settings = get_settings().model_copy(update=overrides)
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app, base_url=BASE, follow_redirects=False)


@pytest.fixture
def indexable(session: Session) -> Iterator[TestClient]:
    with make_client(session, allow_indexing=True, public_base_url="https://kitswap.ng") as c:
        yield c


@pytest.fixture
def hidden(session: Session) -> Iterator[TestClient]:
    with make_client(session, allow_indexing=False, public_base_url="https://kitswap.ng") as c:
        yield c


def test_favicon_is_served_and_linked(indexable: TestClient) -> None:
    icon = indexable.get("/static/favicon.svg")
    assert icon.status_code == 200
    assert icon.headers["content-type"].startswith("image/svg+xml")
    legacy = indexable.get("/favicon.ico")
    assert legacy.status_code == 301
    assert legacy.headers["location"] == "/static/favicon.svg"
    assert (
        '<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">'
        in indexable.get("/join").text
    )


def test_join_page_has_title_description_canonical_and_previews(indexable: TestClient) -> None:
    page = indexable.get("/join").text
    assert "<title>Swap your wrong-size NYSC kit · KitSwap</title>" in page
    assert '<meta name="description" content="Got the wrong size' in page
    assert '<link rel="canonical" href="https://kitswap.ng/join">' in page
    assert '<meta property="og:title" content="Swap your wrong-size NYSC kit">' in page
    assert '<meta property="og:url" content="https://kitswap.ng/join">' in page
    assert '<meta name="robots" content="index, follow">' in page


def test_private_pages_are_never_indexed(indexable: TestClient) -> None:
    for path in ("/forgot-password", "/forgot-password/sent", "/reset-password?token=x"):
        assert '<meta name="robots" content="noindex, nofollow">' in indexable.get(path).text


def test_robots_txt_allows_public_pages_when_indexing(indexable: TestClient) -> None:
    robots = indexable.get("/robots.txt")
    assert robots.headers["content-type"].startswith("text/plain")
    text = robots.text
    assert "Allow: /join" in text
    for private in ("/me", "/reset-password", "/forgot-password"):
        assert f"Disallow: {private}" in text
    assert "Sitemap: https://kitswap.ng/sitemap.xml" in text


def test_sitemap_lists_public_pages(indexable: TestClient) -> None:
    sitemap = indexable.get("/sitemap.xml")
    assert sitemap.headers["content-type"].startswith("application/xml")
    assert "<loc>https://kitswap.ng/join</loc>" in sitemap.text
    assert "<loc>https://kitswap.ng/</loc>" in sitemap.text
    assert "/me" not in sitemap.text


def test_test_sites_keep_search_engines_out(hidden: TestClient) -> None:
    assert hidden.get("/robots.txt").text.strip().endswith("User-agent: *\nDisallow: /")
    assert '<meta name="robots" content="noindex, nofollow">' in hidden.get("/join").text


@pytest.mark.parametrize(("env", "expected"), [("dev", False), ("staging", False), ("prod", True)])
def test_indexing_defaults_to_production_only(env: str, expected: bool) -> None:
    settings = get_settings().model_copy(update={"env": env, "allow_indexing": None})
    assert settings.indexing_allowed is expected


def test_link_previews_have_an_image(indexable: TestClient) -> None:
    page = indexable.get("/").text
    assert '<meta property="og:image" content="https://kitswap.ng/static/og-image.png">' in page
    assert '<meta property="og:image:width" content="1200">' in page
    assert '<meta property="og:image:height" content="630">' in page
    assert '<meta name="twitter:card" content="summary_large_image">' in page


def test_preview_image_is_a_small_1200x630_png(indexable: TestClient) -> None:
    image = indexable.get("/static/og-image.png")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    width, height = struct.unpack(">II", image.content[16:24])
    assert (width, height) == (1200, 630)
    assert len(image.content) < 300 * 1024  # WhatsApp skips larger preview images


def test_test_sites_still_let_link_preview_bots_in(hidden: TestClient) -> None:
    robots = hidden.get("/robots.txt").text
    for bot in ("facebookexternalhit", "WhatsApp", "Twitterbot"):
        assert f"User-agent: {bot}\nAllow: /" in robots
    assert robots.strip().endswith("User-agent: *\nDisallow: /")
