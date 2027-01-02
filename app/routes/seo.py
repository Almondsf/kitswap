"""robots.txt, sitemap.xml and the legacy /favicon.ico path."""

from fastapi import APIRouter, Request, Response
from fastapi.responses import PlainTextResponse, RedirectResponse

from app.web import app_settings

router = APIRouter()

PUBLIC_PAGES = ("/", "/join", "/login")
PRIVATE_PREFIXES = ("/me", "/reset-password", "/forgot-password", "/logout", "/admin")
# Link-preview fetchers (they build WhatsApp/social previews, they don't index search).
# They obey robots.txt, so a test site that blocks everyone would get no previews.
PREVIEW_BOTS = ("facebookexternalhit", "WhatsApp", "Twitterbot", "LinkedInBot", "TelegramBot")


@router.get("/robots.txt", response_class=PlainTextResponse)
def robots_txt(request: Request) -> str:
    settings = app_settings(request)
    if not settings.indexing_allowed:
        # Test and dev sites stay out of search results, but shared links still preview.
        preview_rules = "".join(f"User-agent: {bot}\nAllow: /\n\n" for bot in PREVIEW_BOTS)
        return preview_rules + "User-agent: *\nDisallow: /\n"
    base_url = settings.public_base_url.rstrip("/")
    lines = ["User-agent: *"]
    lines += [f"Allow: {page}" for page in PUBLIC_PAGES if page != "/"]
    lines += [f"Disallow: {prefix}" for prefix in PRIVATE_PREFIXES]
    lines += ["", f"Sitemap: {base_url}/sitemap.xml"]
    return "\n".join(lines) + "\n"


@router.get("/sitemap.xml")
def sitemap_xml(request: Request) -> Response:
    base_url = app_settings(request).public_base_url.rstrip("/")
    urls = "".join(f"<url><loc>{base_url}{page}</loc></url>" for page in PUBLIC_PAGES)
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    )
    return Response(body, media_type="application/xml")


@router.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    """Browsers and crawlers ask for /favicon.ico regardless of the <link> tag."""
    return RedirectResponse("/static/favicon.svg", status_code=301)
