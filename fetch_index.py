#!/usr/bin/env python3
"""Build a package/version APK link index without downloading APK binaries."""
import argparse
import concurrent.futures
import gzip
import html
import json
import os
import re
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from providers import PROVIDERS

ROOT = os.path.dirname(os.path.abspath(__file__))
USER_AGENT = "apk-download-index/1.1 (+https://github.com/mwbra130/apk-download-index)"
TIMEOUT = 20
DELAY = 1.0
BLOCK_MARKERS = (
    "just a moment", "attention required", "checking your browser",
    "verify you are human", "cf-challenge", "challenges.cloudflare.com",
    "turnstile",
)
ANCHOR_RE = re.compile(
    r"""<a\b[^>]*href\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""",
    re.IGNORECASE | re.DOTALL,
)
TAG_RE = re.compile(r"<[^>]+>")
SKIP_PATHS = (
    "/login", "/signup", "/search", "/orgs", "/topics", "/features",
    "/pricing", "/category", "/tag", "/page/",
)
TRANSIENT_STATUSES = {
    "blocked", "network_error", "endpoint_error", "parse_error", "unchecked",
}
SERVER_SKIP_PROVIDERS = ("apkmirror", "apkcombo", "aptoide", "apkfab", "apkgk")
STATUS_ORDER = (
    "found", "app_found", "unverified", "not_listed", "blocked",
    "endpoint_error", "network_error", "parse_error", "unchecked",
)
README_START = "<!-- status:start -->"
README_END = "<!-- status:end -->"
SLUG_CACHE_PATH = os.path.join(ROOT, "slug_cache.json")
APKMIRROR_SLUG_CACHE = None
APKMIRROR_SLUG_CACHE_DIRTY = False


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(url, accept="text/html,application/xhtml+xml,application/json"):
    req = urllib.request.Request(url)
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Accept", accept)
    req.add_header("Accept-Encoding", "gzip")
    req.add_header("Accept-Language", "en-US,en;q=0.8")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read(2_000_000)
            if resp.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            charset = resp.headers.get_content_charset() or "utf-8"
            return resp.status, resp.geturl(), raw.decode(charset, errors="replace"), None
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(500_000)
            if exc.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
        except Exception:
            raw = b""
        return exc.code, exc.geturl(), raw.decode("utf-8", errors="replace"), None
    except (TimeoutError, urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return None, url, "", f"{type(exc).__name__}: {reason}"
    except Exception as exc:
        return None, url, "", f"{type(exc).__name__}: {exc}"


def classify_response(status, body, error):
    if error:
        return "network_error", error
    if status in (401, 403, 412, 429):
        return "blocked", f"HTTP {status}: automated request denied or rate limited"
    if status in (404, 410):
        return "endpoint_error", f"HTTP {status}: configured endpoint is missing or retired"
    if status is None or status >= 500:
        return "endpoint_error", f"HTTP {status}: provider server failure"
    if status != 200:
        return "endpoint_error", f"unexpected HTTP {status}"
    lowered = body.lower()
    if any(marker in lowered for marker in BLOCK_MARKERS):
        return "blocked", "provider returned an automated-access challenge"
    if not body.strip():
        return "parse_error", "provider returned an empty response"
    return None, None


def version_in(text, version):
    pattern = r"(?<![0-9.])" + re.escape(version) + r"(?![0-9.])"
    if re.search(pattern, text):
        return True
    dashed = version.replace(".", "-")
    # Hyphens delimit version tokens in APKMirror slugs; only digits should
    # block a match so "app-2-26-49-80-release" matches 2.26.49.80.
    pattern = r"(?<![0-9])" + re.escape(dashed) + r"(?![0-9])"
    return bool(re.search(pattern, text))


def normalize_words(value):
    return re.findall(r"[a-z0-9]+", (value or "").lower())


def candidate_links(text, base_url, provider, app):
    """Find app-detail candidates by package, app title, and slug—not package URL alone."""
    package = app["package"].lower()
    title_words = set(normalize_words(app["name"]))
    title_slug = "-".join(normalize_words(app["name"]))
    found = {}
    hint = provider.get("hint")
    for raw, anchor in ANCHOR_RE.findall(text):
        href = html.unescape(raw.strip())
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        absolute = urllib.parse.urljoin(base_url, href)
        parts = urllib.parse.urlsplit(absolute)
        host = (parts.hostname or "").lower()
        if host != provider["host"] and not host.endswith("." + provider["host"]):
            continue
        path = parts.path.lower()
        if any(path.startswith(skip) for skip in SKIP_PATHS):
            continue
        anchor_text = html.unescape(TAG_RE.sub(" ", anchor))
        haystack = (path + " " + anchor_text).lower()
        words = set(normalize_words(haystack))
        package_hit = package in haystack
        title_hit = bool(title_words) and title_words.issubset(words)
        partial_title_hit = bool(title_words & words)
        hint_hit = bool(hint and re.search(hint, path))
        if not (package_hit or title_hit or partial_title_hit):
            continue
        clean = urllib.parse.urlunsplit(
            (parts.scheme, parts.netloc, parts.path, parts.query, "")
        )
        score = 0
        if package_hit:
            score += 100
        if title_hit:
            score += 40
        elif partial_title_hit:
            score += 12
        if title_slug and title_slug in path:
            score += 25
        if hint_hit:
            score += 5
        if any(version_in(haystack, v) for v in app["versions"]):
            score += 20
        score -= path.count("/") * 0.1
        found[clean] = max(score, found.get(clean, -1))
    return [url for url, _ in sorted(found.items(), key=lambda item: item[1], reverse=True)]


def package_is_proven(text, package):
    """Require package-level evidence, not just a similar app title."""
    lower = html.unescape(text).lower()
    if package.lower() in lower:
        return True
    escaped = re.escape(package)
    patterns = (
        rf'["\'](?:package_name|packagename|package|app_id|appid)["\']\s*:\s*["\']{escaped}["\']',
        rf'[?&]id={escaped}(?:[&#"\'])',
        rf'play\.google\.com/store/apps/details\?id={escaped}',
    )
    return any(re.search(pattern, lower) for pattern in patterns)


def check_github(provider, app):
    package = app["package"]
    url = provider["url"].format(package=urllib.parse.quote(package, safe=""))
    status, final_url, body, error = fetch(url, accept="application/vnd.github+json")
    time.sleep(DELAY)
    failure, reason = classify_response(status, body, error)
    if failure:
        return {v: (failure, None, reason) for v in app["versions"]}
    try:
        items = json.loads(body).get("items", [])
    except (ValueError, AttributeError):
        return {v: ("parse_error", None, "GitHub API response was not valid search JSON") for v in app["versions"]}
    match = None
    for item in items:
        haystack = " ".join(str(item.get(k) or "") for k in ("full_name", "description", "homepage")).lower()
        if package.lower() in haystack:
            match = item
            break
    if not match:
        return {v: ("not_listed", None, "no public repository matched the exact package identifier") for v in app["versions"]}
    description = str(match.get("description") or "")
    return {
        v: (
            "found" if version_in(description, v) else "app_found",
            match.get("html_url"),
            "package and version in repository description" if version_in(description, v)
            else "package-matching repository found; requested version not verified",
        )
        for v in app["versions"]
    }


def check_fdroid_api(provider, app):
    package = app["package"]
    url = provider["url"].format(package=urllib.parse.quote(package, safe=""))
    status, final_url, body, error = fetch(url, accept="application/json")
    time.sleep(DELAY)
    failure, reason = classify_response(status, body, error)
    if failure:
        if status == 404:
            return {v: ("not_listed", None, "package is not in this repository") for v in app["versions"]}
        return {v: (failure, None, reason) for v in app["versions"]}
    try:
        data = json.loads(body)
        available = {str(item.get("versionName") or "").strip() for item in data.get("packages", [])}
    except (ValueError, AttributeError, TypeError):
        return {v: ("parse_error", None, "repository returned an unexpected JSON structure") for v in app["versions"]}
    app_page = f"https://apt.izzysoft.de/packages/{urllib.parse.quote(package, safe='')}/"
    return {
        v: (
            "found" if v in available else "app_found",
            app_page,
            "exact versionName in repository API" if v in available
            else "package is listed, requested version is not",
        )
        for v in app["versions"]
    }


def exact_version_link(text, base_url, provider, version):
    """Return a same-provider version detail URL, never a direct APK binary."""
    matches = []
    for raw, anchor in ANCHOR_RE.findall(text):
        href = html.unescape(raw.strip())
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        absolute = urllib.parse.urljoin(base_url, href)
        parts = urllib.parse.urlsplit(absolute)
        host = (parts.hostname or "").lower()
        if host != provider["host"] and not host.endswith("." + provider["host"]):
            continue
        label = html.unescape(TAG_RE.sub(" ", anchor))
        if not (version_in(parts.path + " " + parts.query, version) or version_in(label, version)):
            continue
        path = parts.path.lower()
        if path.endswith((".apk", ".xapk", ".apkm", ".zip")) or any(
            token in path for token in ("/download", "/download-file", "/install")
        ):
            continue
        clean = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))
        score = 0
        if version_in(parts.path, version):
            score += 10
        if version_in(label, version):
            score += 5
        if any(token in path for token in ("/version", "/versions", "/changelog")):
            score += 2
        matches.append((score, clean))
    return max(matches, default=(0, None))[1]



def apkmirror_release_links(text, base_url, app, version):
    """Extract real APKMirror release-page URLs from search results."""
    matches = {}
    for raw, anchor in ANCHOR_RE.findall(text):
        href = html.unescape(raw.strip())
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        absolute = urllib.parse.urljoin(base_url, href)
        parts = urllib.parse.urlsplit(absolute)
        host = (parts.hostname or "").lower()
        if host != "apkmirror.com" and not host.endswith(".apkmirror.com"):
            continue
        path = parts.path.rstrip("/")
        match = re.fullmatch(r"/apk/([^/]+)/([^/]+)/([^/]+-release)", path, re.IGNORECASE)
        if not match:
            continue
        label = html.unescape(TAG_RE.sub(" ", anchor))
        if not version_in(path + " " + label, version):
            continue
        clean = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        matches[clean] = label
    return list(matches)


def apkmirror_variant_links(text, base_url):
    """Extract actual APK/APKM variant download-page links from a release page."""
    matches = []
    seen = set()
    for raw, anchor in ANCHOR_RE.findall(text):
        href = html.unescape(raw.strip())
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        absolute = urllib.parse.urljoin(base_url, href)
        parts = urllib.parse.urlsplit(absolute)
        host = (parts.hostname or "").lower()
        if host != "apkmirror.com" and not host.endswith(".apkmirror.com"):
            continue
        path = parts.path.rstrip("/") + "/"
        if not re.search(r"-(?:android-apk|android-apkm)-download/$", path, re.IGNORECASE):
            continue
        clean = urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, "", ""))
        if clean in seen:
            continue
        seen.add(clean)
        label = html.unescape(TAG_RE.sub(" ", anchor)).strip()
        # Prefer a standalone APK when both APK and APKM variants are listed;
        # still accept APKM when it is the only available package format.
        is_bundle = "-android-apkm-download/" in path.lower()
        score = 0 if is_bundle else 10
        lowered = (label + " " + path).lower()
        if "universal" in lowered:
            score += 4
        if "arm64" in lowered or "arm64-v8a" in lowered:
            score += 2
        matches.append((score, clean))
    return [url for _, url in sorted(matches, key=lambda item: item[0], reverse=True)]



def apkmirror_app_links(text, base_url, app):
    """Extract real APKMirror app-page URLs from ordinary WordPress search."""
    matches = {}
    wanted = set(normalize_words(app["name"]))
    for raw, anchor in ANCHOR_RE.findall(text):
        href = html.unescape(raw.strip())
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        absolute = urllib.parse.urljoin(base_url, href)
        parts = urllib.parse.urlsplit(absolute)
        host = (parts.hostname or "").lower()
        if host != "apkmirror.com" and not host.endswith(".apkmirror.com"):
            continue
        path = parts.path.rstrip("/")
        if not re.fullmatch(r"/apk/[^/]+/[^/]+", path, re.IGNORECASE):
            continue
        label = html.unescape(TAG_RE.sub(" ", anchor))
        words = set(normalize_words(path + " " + label))
        if wanted and not wanted.intersection(words):
            continue
        clean = urllib.parse.urlunsplit((parts.scheme, parts.netloc, path + "/", "", ""))
        matches[clean] = label
    return list(matches)


def apkmirror_feed_release_links(text, base_url, version, app=None):
    """Read exact release URLs from an app's public RSS feed."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    found = []
    for item in root.iter():
        if not item.tag.lower().endswith("item"):
            continue
        title = ""
        link = ""
        for child in item:
            tag = child.tag.lower().split("}")[-1]
            if tag == "title":
                title = child.text or ""
            elif tag == "link":
                link = child.text or ""
        if not link or not version_in(title, version):
            continue
        if app:
            title_words = set(normalize_words(title))
            if not set(normalize_words(app["name"])).intersection(title_words):
                continue
        absolute = urllib.parse.urljoin(base_url, link.strip())
        parts = urllib.parse.urlsplit(absolute)
        host = (parts.hostname or "").lower()
        if (host == "apkmirror.com" or host.endswith(".apkmirror.com")) and re.search(
            r"-release/?$", parts.path, re.IGNORECASE
        ):
            found.append(urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")))
    return list(dict.fromkeys(found))

def apkmirror_rss_search_url(provider, query):
    template = provider.get("rss_search_url")
    if not template:
        return None
    return template.format(query=urllib.parse.quote(query, safe=""))



def load_apkmirror_slug_cache():
    global APKMIRROR_SLUG_CACHE
    if APKMIRROR_SLUG_CACHE is None:
        try:
            with open(SLUG_CACHE_PATH, encoding="utf-8") as fh:
                APKMIRROR_SLUG_CACHE = json.load(fh)
        except (OSError, ValueError):
            APKMIRROR_SLUG_CACHE = {}
    return APKMIRROR_SLUG_CACHE


def remember_apkmirror_slugs(app, url):
    global APKMIRROR_SLUG_CACHE_DIRTY
    match = re.search(r"/apk/([^/]+)/([^/]+)/", urllib.parse.urlsplit(url).path)
    if not match:
        return
    cache = load_apkmirror_slug_cache()
    entry = {"developer": match.group(1), "slug": match.group(2)}
    if cache.get(app["package"]) != entry:
        cache[app["package"]] = entry
        APKMIRROR_SLUG_CACHE_DIRTY = True


def apkmirror_search_index_links(app, version):
    query = f'apkmirror {app["name"]} {version} release'
    url = "https://search.brave.com/search?q=" + urllib.parse.quote(query)
    status, final_url, body, error = fetch(url)
    time.sleep(DELAY)
    failure, _ = classify_response(status, body, error)
    if not failure:
        links = []
        for path in re.findall(r"apkmirror\.com(/apk/[^/\s\"']+/[^/\s\"']+/[^/\s\"']+-release)/?", body):
            if version_in(path, version):
                links.append("https://www.apkmirror.com" + path + "/")
        if links:
            return list(dict.fromkeys(links))
    query = f'site:apkmirror.com/apk/ "{app["name"]} {version}"'
    url = "https://www.bing.com/search?format=rss&q=" + urllib.parse.quote(query)
    status, final_url, body, error = fetch(url, accept="application/rss+xml,*/*")
    time.sleep(DELAY)
    failure, _ = classify_response(status, body, error)
    if failure:
        return []
    links = []
    for raw in re.findall(r"<link>([^<]+)</link>", body):
        link = html.unescape(raw.strip())
        parts = urllib.parse.urlsplit(link)
        host = (parts.hostname or "").lower()
        if host != "apkmirror.com" and not host.endswith(".apkmirror.com"):
            continue
        if re.fullmatch(r"/apk/[^/]+/[^/]+/[^/]+-release/?", parts.path, re.IGNORECASE) and version_in(parts.path, version):
            links.append(link)
    return list(dict.fromkeys(links))


def check_apkmirror_search(provider, app):
    """Resolve public search -> app RSS feed -> exact release -> variant page.

    All slugs and links are extracted from APKMirror pages or its public RSS
    feed. No Cloudflare challenge solving, session-cookie replay, or proxying.
    """
    def request_search(query, fallback=False):
        template = provider.get("fallback_url") if fallback else provider["url"]
        url = template.format(
            query=urllib.parse.quote(query, safe=""),
            package=urllib.parse.quote(app["package"], safe=""),
        )
        status, final_url, body, error = fetch(url)
        time.sleep(DELAY)
        failure, reason = classify_response(status, body, error)
        return failure, reason, final_url, body

    failure, reason, final_url, body = request_search(app["name"])
    if failure:
        # This is a second normal public search route, not a challenge bypass.
        failure2, reason2, final2, body2 = request_search(app["name"], fallback=True)
        if failure2:
            reason = f"public search routes unavailable: {reason}; fallback: {reason2}"
            return {v: (failure2 if failure2 == "blocked" else failure, None, reason)
                    for v in app["versions"]}
        final_url, body = final2, body2

    candidates = {v: [] for v in app["versions"]}
    for version in app["versions"]:
        candidates[version].extend(
            apkmirror_release_links(body, final_url, app, version)
        )

    # The ordinary ?s= search can return app pages rather than release pages.
    # Follow each real app-page link's public RSS feed to find exact releases.
    feed_blocked = {}
    if not any(candidates.values()):
        app_pages = apkmirror_app_links(body, final_url, app)
        if not app_pages:
            failure2, reason2, final2, body2 = request_search(app["package"], fallback=True)
            if not failure2:
                final_url, body = final2, body2
                for version in app["versions"]:
                    candidates[version].extend(
                        apkmirror_release_links(body, final_url, app, version)
                    )
                app_pages = apkmirror_app_links(body, final_url, app)
            elif failure2 == "blocked":
                return {v: ("blocked", None, reason2) for v in app["versions"]}

        for app_page in app_pages[:3]:
            feed_url = urllib.parse.urljoin(app_page, "feed/")
            feed_status, feed_final, feed_body, feed_error = fetch(feed_url)
            time.sleep(random.uniform(5, 10))
            feed_failure, feed_reason = classify_response(
                feed_status, feed_body, feed_error
            )
            if feed_failure:
                if feed_failure == "blocked":
                    for version in app["versions"]:
                        feed_blocked[version] = feed_reason
                continue
            for version in app["versions"]:
                candidates[version].extend(
                    apkmirror_feed_release_links(feed_body, feed_final, version)
                )

    ordered_releases = []
    release_versions = {}
    for version in app["versions"]:
        for release_url in dict.fromkeys(candidates[version]):
            if release_url not in release_versions:
                release_versions[release_url] = []
                ordered_releases.append(release_url)
            release_versions[release_url].append(version)

    results = {}
    for release_url in ordered_releases[:6]:
        status2, final2, detail, error2 = fetch(release_url)
        time.sleep(DELAY)
        failure2, reason2 = classify_response(status2, detail, error2)
        if failure2:
            if failure2 == "blocked":
                for version in release_versions[release_url]:
                    results[version] = ("blocked", None, reason2)
            continue

        package_proven = package_is_proven(detail, app["package"])
        variants = apkmirror_variant_links(detail, final2)
        for version in release_versions[release_url]:
            version_seen = version_in(
                detail + " " + urllib.parse.urlsplit(final2).path, version
            )
            if not package_proven or not version_seen:
                continue
            if variants:
                results[version] = (
                    "found", variants[0],
                    "exact package and version verified; variant URL extracted from APKMirror release page",
                )
            else:
                results[version] = (
                    "app_found", final2,
                    "exact package and version verified, but no APK/APKM variant download link was present",
                )

    output = {}
    for version in app["versions"]:
        if version in results:
            output[version] = results[version]
        elif not candidates[version]:
            if version in feed_blocked:
                output[version] = ("blocked", None, feed_blocked[version])
            else:
                output[version] = (
                    "not_listed", None,
                    "public search and RSS feed loaded, but no release matching this version was found",
                )
        else:
            output[version] = (
                "unverified", None,
                "candidate release URL found, but exact package and version could not both be verified",
            )
    return output



def check_apkmirror(provider, app):
    results = {}
    blocked = []

    def try_feed(url, label):
        status, final_url, body, error = fetch(
            url, accept="application/rss+xml,application/xml,text/xml,*/*"
        )
        time.sleep(random.uniform(5, 10))
        failure, reason = classify_response(status, body, error)
        if failure:
            if failure == "blocked":
                blocked.append(f"{label}: {reason}")
            return
        for version in app["versions"]:
            if version in results:
                continue
            links = apkmirror_feed_release_links(body, final_url, version, app)
            if not links:
                continue
            release_url = links[0]
            remember_apkmirror_slugs(app, release_url)
            found_url = release_url
            evidence = f"exact version release linked by APKMirror {label} RSS feed"
            r_status, r_final, r_body, r_error = fetch(release_url)
            time.sleep(random.uniform(5, 10))
            r_failure, _ = classify_response(r_status, r_body, r_error)
            if not r_failure and package_is_proven(r_body, app["package"]) and version_in(r_body + " " + urllib.parse.urlsplit(r_final).path, version):
                variants = apkmirror_variant_links(r_body, r_final)
                if variants:
                    found_url = variants[0]
                    evidence = "exact package and version verified; release discovered through APKMirror RSS feed"
            results[version] = ("found", found_url, evidence)

    cached = load_apkmirror_slug_cache().get(app["package"])
    if cached:
        try_feed(
            f"https://www.apkmirror.com/apk/{cached['developer']}/{cached['slug']}/feed/",
            "app",
        )
        if len(results) < len(app["versions"]):
            try_feed(
                f"https://www.apkmirror.com/apk/{cached['developer']}/feed/",
                "developer",
            )
    if len(results) < len(app["versions"]):
        rss_url = apkmirror_rss_search_url(provider, app["name"])
        if rss_url:
            try_feed(rss_url, "search")
    if len(results) == len(app["versions"]):
        return results

    search_results = check_apkmirror_search(provider, app)
    for version in app["versions"]:
        if version in results:
            continue
        status, url, evidence = search_results[version]
        if status == "found" and url:
            remember_apkmirror_slugs(app, url)
            results[version] = (status, url, evidence)
            continue
        if status == "app_found":
            results[version] = (status, url, evidence)
            continue
        index_links = apkmirror_search_index_links(app, version)
        if index_links:
            remember_apkmirror_slugs(app, index_links[0])
            results[version] = (
                "unverified", index_links[0],
                "search index lists this exact APKMirror release page; direct APKMirror check did not verify it",
            )
        elif blocked:
            results[version] = ("blocked", None, "; ".join(blocked + [evidence]))
        else:
            results[version] = (status, url, evidence)
    return results

def apkpure_app_slug(app_url, package):
    """Extract APKPure's real slug from /{slug}/{package}/ app URLs."""
    parts = urllib.parse.urlsplit(app_url)
    host = (parts.hostname or "").lower()
    if host != "apkpure.com" and not host.endswith(".apkpure.com"):
        return None
    segments = [urllib.parse.unquote(x) for x in parts.path.strip("/").split("/")]
    package_lower = package.lower()
    for index, segment in enumerate(segments):
        if segment.lower() == package_lower and index > 0:
            slug = segments[index - 1]
            if re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug, re.IGNORECASE):
                return slug.lower()
    return None


def check_apkpure(provider, app):
    """Resolve APKPure search -> verified app page -> exact version URL."""
    candidates = []
    if provider.get("template"):
        t_status, t_final, t_body, t_error = fetch(fill_template(provider["template"], app))
        time.sleep(DELAY)
        t_failure, _ = classify_response(t_status, t_body, t_error)
        if not t_failure and package_is_proven(t_body, app["package"]) and apkpure_app_slug(t_final, app["package"]):
            candidates = [t_final]
    if not candidates:
        search_url = provider["url"].format(
            query=urllib.parse.quote(app["name"], safe=""),
            package=urllib.parse.quote(app["package"], safe=""),
        )
        status, final_url, body, error = fetch(search_url)
        time.sleep(DELAY)
        failure, reason = classify_response(status, body, error)
        if failure:
            return {v: (failure, None, reason) for v in app["versions"]}
        candidates = candidate_links(body, final_url, provider, app)
    if not candidates:
        return {
            v: ("not_listed", None, "APKPure search returned no app page containing the exact package path")
            for v in app["versions"]
        }

    results = {}
    for candidate in candidates[:4]:
        slug = apkpure_app_slug(candidate, app["package"])
        if not slug:
            continue
        app_status, app_final, app_body, app_error = fetch(candidate)
        time.sleep(DELAY)
        app_failure, app_reason = classify_response(app_status, app_body, app_error)
        if app_failure:
            continue
        if not package_is_proven(app_body, app["package"]):
            continue

        # APKPure's documented direct-version route. The slug comes only from
        # the actual candidate app URL, never from a guessed app name.
        for version in app["versions"]:
            if version in results and results[version][0] == "found":
                continue
            exact_url = (
                "https://apkpure.com/"
                + urllib.parse.quote(slug, safe="-")
                + "/"
                + urllib.parse.quote(app["package"], safe=".")
                + "/download/"
                + urllib.parse.quote(version, safe=".")
            )
            version_status, version_final, version_body, version_error = fetch(exact_url)
            time.sleep(DELAY)
            version_failure, version_reason = classify_response(
                version_status, version_body, version_error
            )
            if version_failure:
                if version_failure == "blocked":
                    results[version] = ("blocked", None, version_reason)
                elif version_failure == "network_error":
                    results[version] = ("network_error", None, version_reason)
                continue

            final_parts = urllib.parse.urlsplit(version_final)
            final_segments = [urllib.parse.unquote(x) for x in final_parts.path.strip("/").split("/")]
            expected_version = version in final_segments or version_in(final_parts.path, version)
            same_app = (
                app["package"].lower() in [x.lower() for x in final_segments]
                and slug.lower() in [x.lower() for x in final_segments]
            )
            package_ok = package_is_proven(version_body, app["package"]) or same_app
            version_ok = version_in(version_body, version)
            if package_ok and version_ok and final_parts.hostname and (
                final_parts.hostname.lower() == "apkpure.com"
                or final_parts.hostname.lower().endswith(".apkpure.com")
            ):
                results[version] = (
                    "found", version_final,
                    "exact APKPure /{slug}/{package}/download/{version} page verified",
                )
            elif version not in results:
                results[version] = (
                    "app_found", app_final,
                    "APKPure app and package verified, but exact version page did not verify",
                )

    for version in app["versions"]:
        if version not in results:
            results[version] = (
                "not_listed", None,
                "no APKPure app page with a verifiable package and slug was found",
            )
    return results


def fill_template(template, app, version=None):
    slug = "-".join(normalize_words(app["name"]))
    return template.format(
        package=urllib.parse.quote(app["package"], safe="."),
        slug=urllib.parse.quote(slug, safe="-"),
        version=urllib.parse.quote(version or "", safe="."),
        query=urllib.parse.quote(app["name"], safe=""),
        developer="",
    )


def check_template(provider, app):
    template = provider.get("template")
    if not template or "{developer}" in template or "/search" in template:
        return None
    url = fill_template(template, app)
    status, final_url, body, error = fetch(url)
    time.sleep(DELAY)
    failure, reason = classify_response(status, body, error)
    if failure:
        if provider.get("not_listed_on_404") and status == 404:
            return {v: ("not_listed", None, "package page template returned 404") for v in app["versions"]}
        return None
    if not package_is_proven(body, app["package"]):
        return None
    pages = [(final_url, body)]
    versions_template = provider.get("versions_template")
    if versions_template and "{version}" not in versions_template:
        v_url = fill_template(versions_template, app)
        v_status, v_final, v_body, v_error = fetch(v_url)
        time.sleep(DELAY)
        v_failure, _ = classify_response(v_status, v_body, v_error)
        if not v_failure:
            pages.append((v_final, v_body))
    results = {}
    for version in app["versions"]:
        found_url = None
        for page_url, page_body in pages:
            if version_in(page_body, version):
                found_url = exact_version_link(page_body, page_url, provider, version) or page_url
                if page_url != final_url:
                    break
        if found_url:
            results[version] = (
                "found", found_url,
                "template URL verified: exact package and version on provider page",
            )
        else:
            results[version] = (
                "app_found", final_url,
                "template URL verified exact package; requested version not on page",
            )
    return results


def check_provider(provider, app):
    kind = provider.get("kind")
    if kind == "apkmirror":
        return check_apkmirror(provider, app)
    if kind == "apkpure":
        return check_apkpure(provider, app)
    if kind == "fdroid_api":
        return check_fdroid_api(provider, app)
    if kind == "github_api":
        return check_github(provider, app)

    template_results = check_template(provider, app)
    if template_results is not None:
        return template_results

    package = app["package"]
    query = app["name"]
    start_url = provider["url"].format(
        package=urllib.parse.quote(package, safe=""),
        query=urllib.parse.quote(query, safe=""),
    )
    status, final_url, body, error = fetch(start_url)
    time.sleep(DELAY)
    failure, reason = classify_response(status, body, error)
    if failure:
        return {v: (failure, None, reason) for v in app["versions"]}

    # A search-results page is never a verified app/version page, even if
    # snippets happen to contain the package and version strings.
    candidates = candidate_links(body, final_url, provider, app)
    if not candidates:
        package_url = provider["url"].format(
            package=urllib.parse.quote(package, safe=""),
            query=urllib.parse.quote(package, safe=""),
        )
        if package_url != start_url:
            status_p, final_p, body_p, error_p = fetch(package_url)
            time.sleep(DELAY)
            failure_p, reason_p = classify_response(status_p, body_p, error_p)
            if failure_p:
                return {v: (failure_p, None, f"package-search fallback: {reason_p}") for v in app["versions"]}
            final_url, body = final_p, body_p
            candidates = candidate_links(body, final_url, provider, app)

    if not candidates:
        if "<html" not in body.lower() and "<a" not in body.lower():
            return {v: ("parse_error", None, "response did not look like a parseable HTML search page") for v in app["versions"]}
        return {v: ("not_listed", None, "title and package searches loaded, but no app-detail link was found") for v in app["versions"]}

    # Inspect several plausible app pages instead of trusting the first title
    # match. Keep the request budget bounded: one search, optional fallback,
    # and at most four detail pages.
    results = {}
    best_app_page = None
    best_unverified_page = None
    suffix = provider.get("versions_suffix")
    for candidate in candidates[:4]:
        target = candidate
        if suffix and not urllib.parse.urlsplit(target).path.rstrip("/").endswith(suffix):
            parts = urllib.parse.urlsplit(target)
            target = urllib.parse.urlunsplit(
                (parts.scheme, parts.netloc, parts.path.rstrip("/") + suffix, "", "")
            )

        status2, final2, detail, error2 = fetch(target)
        time.sleep(DELAY)
        failure2, reason2 = classify_response(status2, detail, error2)
        if failure2:
            continue

        package_proven = package_is_proven(detail, package)
        title_words = " ".join(normalize_words(app["name"]))
        detail_words = " ".join(normalize_words(detail))
        title_seen = bool(title_words) and title_words in detail_words
        if package_proven and best_app_page is None:
            best_app_page = final2
        if title_seen and best_unverified_page is None:
            best_unverified_page = final2

        for version in app["versions"]:
            if version in results and results[version][0] == "found":
                continue
            version_seen = version_in(detail, version)
            if package_proven and version_seen:
                exact_url = exact_version_link(detail, final2, provider, version) or final2
                results[version] = (
                    "found", exact_url,
                    "exact package and requested version verified on this app/version page",
                )
            elif package_proven and version not in results:
                results[version] = (
                    "app_found", final2,
                    "exact package verified on app page; requested version not listed there",
                )
            elif title_seen and version_seen and version not in results:
                results[version] = (
                    "unverified", final2,
                    "version text matched, but exact package identifier was not confirmed",
                )

        if all(v in results and results[v][0] == "found" for v in app["versions"]):
            break

    for version in app["versions"]:
        if version not in results:
            if best_app_page:
                results[version] = (
                    "app_found", best_app_page,
                    "exact package verified, but requested version was not found on inspected pages",
                )
            elif best_unverified_page:
                results[version] = (
                    "unverified", best_unverified_page,
                    "candidate app page found, but exact package identity could not be verified",
                )
            else:
                results[version] = (
                    "not_listed", None,
                    "no candidate app page could be verified",
                )
    return results

def load_json(path, default):
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return default


def render_status_section(docs, checked_at):
    lines = [
        f"Statuses as of {checked_at}. This section updates automatically "
        "when a run sees different statuses; exact per-entry check times "
        "are in the JSON files.",
        "",
    ]
    for doc in docs:
        versions = list(doc["versions"])
        lines.append(f"### {doc['name']} (`{doc['package']}`)")
        lines.append("")
        for version in versions:
            counts = {}
            for entry in doc["versions"][version]:
                counts[entry["status"]] = counts.get(entry["status"], 0) + 1
            parts = [
                f"{counts.get(status, 0)} {status}"
                for status in STATUS_ORDER
                if counts.get(status) or status == "found"
            ]
            lines.append(f"- {version}: " + ", ".join(parts))
        lines.append("")
        lines.append("| Provider | Host | " + " | ".join(versions) + " |")
        lines.append("| --- | --- | " + " | ".join("---" for _ in versions) + " |")
        by_provider = {}
        order = []
        for version in versions:
            for entry in doc["versions"][version]:
                if entry["provider"] not in by_provider:
                    by_provider[entry["provider"]] = {}
                    order.append(entry)
                by_provider[entry["provider"]][version] = entry
        for first in order:
            cells = []
            for version in versions:
                entry = by_provider[first["provider"]].get(version)
                if not entry:
                    cells.append("-")
                elif entry.get("url"):
                    cells.append(f"[{entry['status']}]({entry['url']})")
                else:
                    cells.append(entry["status"])
            lines.append(
                f"| {first['provider_name']} | {first['host']} | "
                + " | ".join(cells) + " |"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def update_readme(docs, checked_at, path=None):
    path = path or os.path.join(ROOT, "README.md")
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8") as fh:
        readme = fh.read()
    start = readme.find(README_START)
    end = readme.find(README_END)
    if start < 0 or end < start:
        return False
    section = render_status_section(docs, checked_at)
    old = readme[start + len(README_START):end].strip("\n")
    strip_stamp = lambda text: "\n".join(
        line for line in text.splitlines()
        if not line.startswith("Statuses as of ")
    ).strip()
    if strip_stamp(old) == strip_stamp(section):
        return False
    updated = (
        readme[:start + len(README_START)] + "\n" + section + readme[end:]
    )
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(updated)
    return True



def plan_work(seed_apps, prev_by_package, skip_providers, max_checks):
    queue = []
    for app in seed_apps:
        prev = prev_by_package.get(app["package"], {})
        for index, provider in enumerate(PROVIDERS):
            if provider["id"] in skip_providers:
                continue
            entries = [prev.get((v, provider["id"])) for v in app["versions"]]
            if all(e and e.get("status") == "found" for e in entries):
                continue
            never = any(e is None or e.get("status") == "unchecked" for e in entries)
            oldest = min((e.get("checked_at") or "" for e in entries if e), default="")
            queue.append((0 if never else 1, oldest, app["package"], index, app, provider))
    queue.sort(key=lambda item: item[:4])
    if max_checks and max_checks > 0:
        queue = queue[:max_checks]
    return [(item[4], item[5]) for item in queue]


def run_checks(work):
    lanes = {}
    for app, provider in work:
        lanes.setdefault(provider["id"], []).append((app, provider))
    results = {}

    def lane(items):
        consecutive_dead = 0
        for app, provider in items:
            if consecutive_dead >= 8:
                results[(app["package"], provider["id"])] = {
                    v: ("network_error", None,
                        "provider unreachable from server; circuit breaker "
                        "skipped after 8 consecutive network errors this run")
                    for v in app["versions"]
                }
                continue
            try:
                result = check_provider(provider, app)
            except Exception as exc:
                result = {
                    v: ("parse_error", None, f"{type(exc).__name__}: {exc}")
                    for v in app["versions"]
                }
            results[(app["package"], provider["id"])] = result
            if all(status == "network_error" for status, _, _ in result.values()):
                consecutive_dead += 1
            else:
                consecutive_dead = 0

    if lanes:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(lanes)) as pool:
            list(pool.map(lane, lanes.values()))
    return results


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-checks", type=int,
                        default=int(os.environ.get("MAX_CHECKS", "2000")))
    parser.add_argument("--skip-providers",
                        default=os.environ.get(
                            "SKIP_PROVIDERS", ",".join(SERVER_SKIP_PROVIDERS)))
    args = parser.parse_args(argv)
    skip_providers = {p.strip() for p in args.skip_providers.split(",") if p.strip()}
    seed = load_json(os.path.join(ROOT, "apps.json"), {"apps": []})
    checked_at = now()
    manifest_apps = []
    docs = []
    seeded = {app["package"] + ".json" for app in seed["apps"]}
    apps_dir = os.path.join(ROOT, "apps")
    if os.path.isdir(apps_dir):
        for name in os.listdir(apps_dir):
            if name.endswith(".json") and name not in seeded:
                os.remove(os.path.join(apps_dir, name))
                print(f"removed stale shard apps/{name}")
    prev_by_package = {}
    for app in seed["apps"]:
        previous = load_json(os.path.join(apps_dir, app["package"] + ".json"), {})
        prev = {}
        for version, providers in previous.get("versions", {}).items():
            for entry in providers:
                prev[(version, entry["provider"])] = entry
        prev_by_package[app["package"]] = prev
    work = plan_work(seed["apps"], prev_by_package, skip_providers, args.max_checks)
    print(f"checking {len(work)} app/provider pairs "
          f"({len(seed['apps'])} apps, skip={sorted(skip_providers)}, "
          f"max_checks={args.max_checks})")
    results = run_checks(work)
    for app in seed["apps"]:
        package = app["package"]
        out_path = os.path.join(apps_dir, package + ".json")
        prev_entries = prev_by_package[package]
        versions_out = {version: [] for version in app["versions"]}
        for provider in PROVIDERS:
            checked = results.get((package, provider["id"]))
            for version in app["versions"]:
                old = prev_entries.get((version, provider["id"]))
                if checked is None:
                    if old:
                        entry = dict(old)
                    else:
                        reason = ("checked from Chrome extension / PC checker, "
                                  "not from server" if provider["id"] in skip_providers
                                  else "queued for a later run")
                        entry = {
                            "provider": provider["id"],
                            "provider_name": provider["name"],
                            "host": provider["host"],
                            "status": "unchecked",
                            "url": None,
                            "evidence": reason,
                            "checked_at": checked_at,
                        }
                    versions_out[version].append(entry)
                    continue
                status, url, evidence = checked[version]
                entry = {
                    "provider": provider["id"],
                    "provider_name": provider["name"],
                    "host": provider["host"],
                    "status": status,
                    "url": url,
                    "evidence": evidence,
                    "checked_at": checked_at,
                }
                if status in TRANSIENT_STATUSES and old and old.get("status") == "found":
                    entry = dict(old)
                    entry["checked_at"] = checked_at
                    entry["evidence"] = (old.get("evidence") or "") + f"; retained after latest {status}"
                versions_out[version].append(entry)
                print(f"{package} {version} {provider['id']}: {status} {evidence}")
        doc = {
            "name": app["name"],
            "package": package,
            "updated_at": checked_at,
            "versions": versions_out,
        }
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
            fh.write("\n")
        docs.append(doc)
        found = sum(
            1 for entries in versions_out.values()
            for entry in entries if entry["status"] == "found"
        )
        manifest_apps.append({
            "name": app["name"], "package": package,
            "versions": app["versions"], "file": f"apps/{package}.json",
            "found_links": found,
        })
    if APKMIRROR_SLUG_CACHE_DIRTY:
        with open(SLUG_CACHE_PATH, "w", encoding="utf-8") as fh:
            json.dump(load_apkmirror_slug_cache(), fh, indent=2, sort_keys=True)
            fh.write("\n")
    manifest = {
        "generated_at": checked_at,
        "provider_count": len(PROVIDERS),
        "providers": [
            {
                "id": p["id"], "name": p["name"], "host": p["host"],
                "template": p.get("template"),
                "versions_template": p.get("versions_template"),
            }
            for p in PROVIDERS
        ],
        "apps": manifest_apps,
    }
    with open(os.path.join(ROOT, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")
    if update_readme(docs, checked_at):
        print("README status section updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
