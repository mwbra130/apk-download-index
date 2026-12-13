#!/usr/bin/env python3
import gzip
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from providers import PROVIDERS

ROOT = os.path.dirname(os.path.abspath(__file__))
USER_AGENT = "apk-download-index/1.0 (+https://github.com/mwbra130/apk-download-index)"
TIMEOUT = 15
DELAY = 1.0
BLOCK_MARKERS = (
    "just a moment",
    "attention required",
    "checking your browser",
    "verify you are human",
    "cf-challenge",
    "challenges.cloudflare.com",
    "turnstile",
)
ANCHOR_RE = re.compile(
    r"""<a[^>]+href\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""",
    re.IGNORECASE | re.DOTALL,
)
TAG_RE = re.compile(r"<[^>]+>")
SKIP_PATHS = ("/login", "/signup", "/search", "/orgs", "/topics", "/features", "/pricing")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(url, accept="text/html,application/xhtml+xml"):
    req = urllib.request.Request(url)
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Accept", accept)
    req.add_header("Accept-Encoding", "gzip")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            try:
                raw = resp.read(2_000_000)
            except Exception as exc:
                raw = getattr(exc, "partial", b"") or b""
            if resp.headers.get("Content-Encoding") == "gzip":
                try:
                    raw = gzip.decompress(raw)
                except Exception:
                    pass
            charset = resp.headers.get_content_charset() or "utf-8"
            return resp.status, resp.geturl(), raw.decode(charset, errors="replace"), None
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(500_000)
        except Exception as read_exc:
            raw = getattr(read_exc, "partial", b"") or b""
        if exc.headers.get("Content-Encoding") == "gzip":
            try:
                raw = gzip.decompress(raw)
            except Exception:
                pass
        return exc.code, exc.geturl(), raw.decode("utf-8", errors="replace"), None
    except Exception as exc:
        return None, url, "", f"{type(exc).__name__}: {exc}"


def is_blocked(status, text):
    if status in (403, 412, 429):
        return True
    lowered = text.lower()
    return any(marker in lowered for marker in BLOCK_MARKERS)


def version_in(text, version):
    pattern = r"(?<![0-9.])" + re.escape(version) + r"(?![0-9.])"
    if re.search(pattern, text):
        return True
    dashed = version.replace(".", "-")
    pattern = r"(?<![0-9-])" + re.escape(dashed) + r"(?![0-9-])"
    return bool(re.search(pattern, text))


def candidate_links(text, base_url, provider, package, versions):
    found = []
    seen = set()
    hint = provider.get("hint")
    for raw, anchor in ANCHOR_RE.findall(text):
        href = html.unescape(raw.strip())
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        absolute = urllib.parse.urljoin(base_url, href)
        parts = urllib.parse.urlsplit(absolute)
        host = (parts.hostname or "").lower()
        if not (host == provider["host"] or host.endswith("." + provider["host"])):
            continue
        if any(parts.path.startswith(skip) for skip in SKIP_PATHS):
            continue
        anchor_text = html.unescape(TAG_RE.sub(" ", anchor))
        in_path = package.lower() in parts.path.lower()
        in_anchor = package.lower() in anchor_text.lower()
        hint_hit = bool(hint and re.search(hint, parts.path))
        if hint_hit and provider["id"] in ("uptodown", "aptoide"):
            hint_hit = not host.startswith(("www.", "en."))
        if not (in_path or in_anchor or hint_hit):
            continue
        clean = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        if clean in seen:
            continue
        seen.add(clean)
        score = 0
        if in_path:
            score += 3
        if in_anchor:
            score += 2
        if hint_hit:
            score += 1
        for version in versions:
            if version_in(absolute, version) or version_in(anchor_text, version):
                score += 3
        if "version" in parts.path:
            score += 1
        score -= parts.path.count("/") * 0.1
        found.append((score, clean))
    found.sort(key=lambda item: item[0], reverse=True)
    return [url for _, url in found]


def check_github(provider, app):
    package = app["package"]
    versions = app["versions"]
    url = provider["url"].format(package=urllib.parse.quote(package, safe=""))
    status, final_url, text, error = fetch(url, accept="application/vnd.github+json")
    time.sleep(DELAY)
    results = {}
    if error:
        for version in versions:
            results[version] = ("error", None, error)
        return results
    if status in (403, 429):
        for version in versions:
            results[version] = ("blocked", None, f"GitHub API HTTP {status}")
        return results
    if status != 200:
        for version in versions:
            results[version] = ("error", None, f"GitHub API HTTP {status}")
        return results
    try:
        items = json.loads(text).get("items", [])
    except Exception:
        items = []
    match = None
    for item in items:
        haystack = " ".join(
            str(item.get(field) or "")
            for field in ("full_name", "description", "homepage")
        ).lower()
        if package.lower() in haystack:
            match = item
            break
    for version in versions:
        if match and version_in(str(match.get("description") or ""), version):
            results[version] = (
                "found",
                match.get("html_url"),
                "package and version in repository description",
            )
        elif match:
            results[version] = (
                "not_found",
                match.get("html_url"),
                "repository matches package, version not seen",
            )
        else:
            results[version] = ("not_found", None, "no repository matches package")
    return results


def check_fdroid_api(provider, app):
    """Check a package's published version list through an F-Droid-compatible JSON API."""
    package = app["package"]
    url = provider["url"].format(package=urllib.parse.quote(package, safe=""))
    status, final_url, body, error = fetch(
        url, accept="application/json,application/vnd.github+json"
    )
    time.sleep(DELAY)
    results = {}
    if error:
        return {v: ("error", None, error) for v in app["versions"]}
    if status in (403, 412, 429):
        return {v: ("blocked", None, f"HTTP {status}") for v in app["versions"]}
    if status == 404:
        return {v: ("not_found", None, "package is not in this repository") for v in app["versions"]}
    if status != 200:
        return {v: ("error", None, f"HTTP {status}") for v in app["versions"]}
    try:
        data = json.loads(body)
    except Exception:
        return {v: ("error", None, "invalid JSON response") for v in app["versions"]}
    available = {
        str(item.get("versionName") or "").strip()
        for item in data.get("packages", [])
    }
    app_page = f"https://apt.izzysoft.de/packages/{urllib.parse.quote(package, safe='')}/"
    for version in app["versions"]:
        if version in available:
            results[version] = ("found", app_page, "exact versionName in repository API")
        else:
            results[version] = ("not_found", app_page, "package listed, exact version not present")
    return results


def check_provider(provider, app):
    if provider.get("kind") == "fdroid_api":
        return check_fdroid_api(provider, app)
    if provider.get("kind") == "github_api":
        return check_github(provider, app)
    package = app["package"]
    versions = app["versions"]
    start_url = provider["url"].format(package=urllib.parse.quote(package, safe=""))
    results = {}
    status, final_url, text, error = fetch(start_url)
    time.sleep(DELAY)
    if error:
        for version in versions:
            results[version] = ("error", None, error)
        return results
    if status == 404:
        for version in versions:
            results[version] = ("not_found", None, "HTTP 404")
        return results
    if status == 410:
        for version in versions:
            results[version] = ("error", None, "HTTP 410, search endpoint gone")
        return results
    if is_blocked(status, text):
        for version in versions:
            results[version] = ("blocked", None, f"HTTP {status}, bot check page")
        return results
    if "/login" in urllib.parse.urlsplit(final_url).path and "/login" not in start_url:
        for version in versions:
            results[version] = ("blocked", None, "login wall")
        return results
    if status is None or status >= 500:
        for version in versions:
            results[version] = ("error", None, f"HTTP {status}")
        return results

    candidates = candidate_links(text, final_url, provider, package, versions)
    final_path = urllib.parse.urlsplit(final_url).path.lower()
    package_seen = bool(candidates) or package.lower() in final_path
    pages = [(final_url, text, package.lower() in final_path)]
    best = candidates[0] if candidates else None

    def page_proves(page_text, package_proven, version):
        return package_proven and version_in(page_text, version)

    missing = [
        v
        for v in versions
        if not page_proves(text, package.lower() in final_path, v)
        and not (
            best
            and package.lower() in urllib.parse.urlsplit(best).path.lower()
            and version_in(text, v)
        )
    ]
    if best and missing:
        target = best
        suffix = provider.get("versions_suffix")
        if suffix and not target.rstrip("/").endswith(suffix):
            target = target.rstrip("/") + suffix
        if target != final_url:
            status2, final2, text2, error2 = fetch(target)
            time.sleep(DELAY)
            if error2:
                for version in missing:
                    results[version] = ("error", None, error2)
            elif status2 == 404:
                for version in missing:
                    results[version] = ("not_found", None, "app page HTTP 404")
            elif is_blocked(status2, text2):
                for version in missing:
                    results[version] = ("blocked", None, f"app page HTTP {status2}, bot check page")
            elif status2 is None or status2 >= 500:
                for version in missing:
                    results[version] = ("error", None, f"app page HTTP {status2}")
            else:
                pages.append((final2, text2, package.lower() in text2.lower()))
                more = candidate_links(text2, final2, provider, package, versions)
                for link in more:
                    if link not in candidates:
                        candidates.append(link)

    for version in versions:
        if version in results:
            continue
        hit_url = None
        evidence = None
        for link in candidates:
            link_path = urllib.parse.urlsplit(link).path.lower()
            if package.lower() in link_path and version_in(link, version):
                hit_url = link
                evidence = "package and version in link URL"
                break
        if not hit_url:
            for page_url, page_text, package_proven in pages:
                if page_proves(page_text, package_proven, version):
                    hit_url = best or page_url
                    evidence = "package and version on fetched page"
                    break
        if (
            not hit_url
            and best
            and package.lower() in urllib.parse.urlsplit(best).path.lower()
            and version_in(text, version)
        ):
            hit_url = best
            evidence = "package in app link and version listed beside it"
        if hit_url:
            results[version] = ("found", hit_url, evidence)
        elif package_seen:
            results[version] = ("not_found", best, "app listed, this version not seen")
        else:
            results[version] = ("not_found", None, "no link with package name")
    return results


def load_json(path, default):
    if os.path.isfile(path):
        with open(path) as fh:
            return json.load(fh)
    return default


def main():
    seed = load_json(os.path.join(ROOT, "apps.json"), {"apps": []})
    checked_at = now()
    manifest_apps = []
    for app in seed["apps"]:
        package = app["package"]
        out_path = os.path.join(ROOT, "apps", package + ".json")
        previous = load_json(out_path, {})
        prev_entries = {}
        for version, providers in previous.get("versions", {}).items():
            for entry in providers:
                prev_entries[(version, entry["provider"])] = entry
        versions_out = {version: [] for version in app["versions"]}
        for provider in PROVIDERS:
            results = check_provider(provider, app)
            for version in app["versions"]:
                status, url, evidence = results[version]
                entry = {
                    "provider": provider["id"],
                    "provider_name": provider["name"],
                    "host": provider["host"],
                    "status": status,
                    "url": url,
                    "evidence": evidence,
                    "checked_at": checked_at,
                }
                old = prev_entries.get((version, provider["id"]))
                if status in ("blocked", "error") and old and old.get("status") == "found":
                    entry = dict(old)
                    entry["checked_at"] = checked_at
                    entry["evidence"] = (old.get("evidence") or "") + f"; kept, latest check {status}"
                versions_out[version].append(entry)
                print(f"{package} {version} {provider['id']}: {status} {url or ''}")
        doc = {
            "name": app["name"],
            "package": package,
            "updated_at": checked_at,
            "versions": versions_out,
        }
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w") as fh:
            json.dump(doc, fh, indent=2)
            fh.write("\n")
        found = sum(
            1
            for entries in versions_out.values()
            for entry in entries
            if entry["status"] == "found"
        )
        manifest_apps.append(
            {
                "name": app["name"],
                "package": package,
                "versions": app["versions"],
                "file": f"apps/{package}.json",
                "found_links": found,
            }
        )
    manifest = {
        "generated_at": checked_at,
        "provider_count": len(PROVIDERS),
        "providers": [
            {"id": p["id"], "name": p["name"], "host": p["host"]} for p in PROVIDERS
        ],
        "apps": manifest_apps,
    }
    with open(os.path.join(ROOT, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
