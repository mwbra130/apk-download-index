# APK Download Index

Free static index mapping Android package + version to original APK download page links across 20 provider sites. Links only, no APK files are hosted or downloaded.

Live index: https://mwbra130.github.io/apk-download-index/

Example entry file: https://mwbra130.github.io/apk-download-index/apps/com.instagram.android.json

Manifest: https://mwbra130.github.io/apk-download-index/manifest.json

## How it updates

A GitHub Actions workflow runs daily at 06:17 UTC and on manual dispatch. It runs `fetch_index.py`, which reads the seed list in `apps.json`, queries providers in `providers.py` for each app, writes one JSON file per app under `apps/` plus `manifest.json`, rewrites the provider status section below when a status changes, commits any changes, and deploys the JSON to GitHub Pages.

The seed list is generated from a Morphe bundle's `patches-list.json` by `seed_from_bundle.py` (every compatible package with its concrete target versions; any-version-only apps are skipped and printed). Regenerate with `python3 seed_from_bundle.py path/to/patches-list.json`; existing extra entries such as the Instagram test app are kept.

Scaling: app/provider pairs already `found` for every version are skipped, never-checked pairs go first, then the oldest checks, capped per run (`--max-checks`, default 2000; manual dispatch can change it). Providers run in parallel lanes, one lane per provider host, sequential and paced inside each lane, so per-host request rate stays polite while a full pass finishes in minutes. The five providers that block datacenter IPs (APKMirror, APKCombo, Aptoide, APKFab, APKGk) are skipped server-side by default (`--skip-providers` overrides) and checked instead from the maintainer's real Chrome profile by the extension/PC checker; until then their entries read `unchecked`.

Fetching is polite and bounded: at most six requests per provider per app (title search, optional package-ID fallback, then up to four candidate app/version pages), one second between requests, 15 second timeouts, a clear user agent, and no APK binary downloads.

The fetcher first builds each provider's app-page URL from its formatted template in `providers.py` (placeholders `{package}`, `{version}`, `{slug}`, `{developer}`) and verifies that page. Search is only a fallback when the template URL fails or does not prove the package; APKMirror slug discovery stays search/RSS-based because its developer slug cannot be derived from the package name. A search-results page is never marked `found`. The fetcher inspects up to four candidate app pages, and marks a result `found` only when that detail page confirms both the exact package identifier and exact requested version. When a provider exposes a separate same-site version page, the index links to it rather than the generic search page. A title or slug match alone is never enough.

Statuses:

- `found` — exact package and exact version verified; URL points to the provider's app/version page.
- `app_found` — exact package verified, but the requested version was not present on the fetched page.
- `not_listed` — the search endpoint loaded successfully but no matching app candidate was found.
- `unverified` — a plausible app page was found, but its package identifier could not be confirmed.
- `blocked` — HTTP 401/403/412/429 or a recognizable automated-access challenge.
- `endpoint_error` — configured URL returned 404/410, an unexpected HTTP response, or a provider-side 5xx error.
- `network_error` — DNS, connection, or timeout failure.
- `parse_error` — empty, invalid, or unexpected response content.
- `unchecked` — queued for a later run, or checked only from the Chrome extension / PC checker because the provider blocks server IPs.

A previously `found` link is retained when a later check has a transient failure (`blocked`, `network_error`, `endpoint_error`, or `parse_error`). For APKMirror, the fetcher is RSS-first: with cached slugs from `slug_cache.json` it checks the app feed (`/apk/{developer}/{slug}/feed/`), then the developer feed, then the public WordPress search RSS endpoint (`/feed/?s=APP`). A feed item from APKMirror itself linking the exact version release page counts as `found` evidence even when the release page itself is challenge-blocked; when the release page loads, the exact APK/APKM variant link is extracted instead. Slugs are learned from real APKMirror links and cached permanently in `slug_cache.json`, never guessed. If RSS has no matching release, it falls back to the standard public HTML search (`?s=`), an app page's own `/feed/` endpoint, and the advanced release-search route, then a search-index lookup whose secondhand evidence is only ever marked `unverified`, never `found`. APKMirror requests use a 5–10 second randomized pause. If APKMirror returns HTTP 403/Cloudflare challenge on all public routes, the result remains `blocked`; a user-agent change, longer schedule, or CLI wrapper cannot guarantee access. The fetcher does not replay browser cookies, impersonate browser TLS fingerprints, rotate proxies, or attempt to defeat access controls. `apkeep` (EFForg/apkeep) does not currently list APKMirror as a supported source: its documented sources are Google Play, APKPure, and F-Droid, so it is not a drop-in APKMirror metadata resolver. The suggested `apkmd` project has not been independently verified and is not integrated. Providers that block datacenter IPs (APKMirror first) are also checked once a day from the maintainer's own PC through a private checker repo, using this repo's own fetcher and the same `found` rules; verified results are merged back here and retained through later blocked checks.

The workflow runs `py_compile` and regression tests before contacting providers. Tests cover app-slug matching, exact package/version verification, and status classification.

## Index format

`apps/<package>.json`:

```json
{
  "name": "Instagram",
  "package": "com.instagram.android",
  "updated_at": "2026-12-13T22:00:00Z",
  "versions": {
    "458.0.0.58.163": [
      {
        "provider": "apkpure",
        "provider_name": "APKPure",
        "host": "apkpure.com",
        "status": "blocked",
        "url": null,
        "evidence": "HTTP 403, bot check page",
        "checked_at": "2026-12-13T22:00:00Z"
      }
    ]
  }
}
```

A phone or helper app fetches only the one small file for the package it needs, picks entries with `status: "found"`, and opens that provider page. `manifest.json` lists every app, its versions, its file path, and the provider registry.

## Provider status

Seeded from the Morphe Tests bundle v1.79.296 (92 apps, 101 versions) plus Instagram (`com.instagram.android`, 458.0.0.58.163 and 460.0.0.0.30) as the test app: 93 apps, 103 versions. Blocked and error results move around between runs because the sites treat server IPs inconsistently. Nothing is marked found without evidence on the fetched page.

<!-- status:start -->
Statuses as of 2026-12-14T02:02:48Z. This section updates automatically when a run sees different statuses; exact per-entry check times are in the JSON files.

### Instagram (`com.instagram.android`)

- 458.0.0.58.163: 3 found, 4 app_found, 4 not_listed, 4 blocked, 5 network_error
- 460.0.0.0.30: 1 found, 5 app_found, 4 not_listed, 5 blocked, 5 network_error

| Provider | Host | 458.0.0.58.163 | 460.0.0.0.30 |
| --- | --- | --- | --- |
| APKMirror | apkmirror.com | [found](https://www.apkmirror.com/apk/instagram/instagram-instagram/instagram-458-0-0-58-163-release/instagram-458-0-0-58-163-3-android-apk-download/) | blocked |
| Uptodown | uptodown.com | [app_found](https://instagram.en.uptodown.com/android) | [found](https://instagram.en.uptodown.com/android/versions) |
| APKPure | apkpure.com | [found](https://apkpure.com/instagram-app/com.instagram.android/download/458.0.0.58.163) | [app_found](https://apkpure.com/instagram-app/com.instagram.android) |
| APKCombo | apkcombo.com | blocked | blocked |
| APKCube | apkcube.com | [found](https://apkcube.com/instagram/com.instagram.android) | [app_found](https://apkcube.com/instagram/com.instagram.android) |
| Aptoide | aptoide.com | blocked | blocked |
| F-Droid | f-droid.org | not_listed | not_listed |
| GitHub Releases | github.com | [app_found](https://github.com/reverseengineeringer/com.instagram.android) | [app_found](https://github.com/reverseengineeringer/com.instagram.android) |
| APKFab | apkfab.com | blocked | blocked |
| APKFollow | apkfollow.com | network_error | network_error |
| APKsHub | apkshub.com | not_listed | not_listed |
| APKDl | apkdl.in | network_error | network_error |
| APKSupport | apksupport.com | network_error | network_error |
| APKMonk | apkmonk.com | network_error | network_error |
| APKHere | apkhere.com | not_listed | not_listed |
| AndroidAPKsFree | androidapksfree.com | [app_found](https://instagram.androidapks.com/) | [app_found](https://instagram.androidapks.com/) |
| Evozi APK Downloader | evozi.com | [app_found](https://apps.evozi.com/apk-downloader/?id=com.instagram.android) | [app_found](https://apps.evozi.com/apk-downloader/?id=com.instagram.android) |
| Mi9 | mi9.com | network_error | network_error |
| APKGk | apkgk.com | blocked | blocked |
| IzzyOnDroid | izzysoft.de | not_listed | not_listed |
<!-- status:end -->

IzzyOnDroid uses the repository's documented JSON package API and only marks an exact `versionName` match as `found`; it is useful for open-source apps, not a general-purpose proprietary APK mirror. APKDone was removed on 2026-12-13 because its catalog is modded APKs (its Instagram page is a "MOD APK" listing); this index only lists providers that serve the official/original APK. Appteka was skipped for the same reason. APK4Fun and APKHome were dropped earlier after their search patterns returned 404 and a broken redirect.

Provider URL templates (search fallback patterns live in `providers.py` alongside these):

| Provider | App page template | Version page template |
| --- | --- | --- |
| APKMirror | `https://www.apkmirror.com/apk/{developer}/{slug}/{slug}-{version}-release/` | |
| Uptodown | `https://{slug}.en.uptodown.com/android` | `https://{slug}.en.uptodown.com/android/versions` |
| APKPure | `https://apkpure.com/{slug}/{package}` | `https://apkpure.com/{slug}/{package}/download/{version}` |
| APKCombo | `https://apkcombo.com/{slug}/{package}/` | `https://apkcombo.com/{slug}/{package}/old-versions` |
| APKCube | `https://apkcube.com/{slug}/{package}` | |
| Aptoide | `https://{slug}.en.aptoide.com/app` | `https://{slug}.en.aptoide.com/versions` |
| F-Droid | `https://f-droid.org/en/packages/{package}/` | |
| GitHub Releases | `https://api.github.com/search/repositories?q={package}` | |
| APKFab | `https://apkfab.com/{slug}/{package}` | |
| APKFollow | `https://www.apkfollow.com/app/{slug}/{package}/` | |
| APKsHub | `https://apkshub.com/search?q={package}` | |
| APKDl | `https://apkdl.in/app/details?id={package}` | |
| APKSupport | `https://apksupport.com/{package}/` | |
| APKMonk | `https://www.apkmonk.com/app/{package}/` | |
| APKHere | `https://www.apkhere.com/search?q={package}` | |
| AndroidAPKsFree | `https://androidapksfree.com/{slug}/{package}/` | |
| Evozi APK Downloader | `https://apps.evozi.com/apk-downloader/?id={package}` | |
| Mi9 | `https://www.mi9.com/package/{package}/` | |
| APKGk | `https://apkgk.com/{package}` | |
| IzzyOnDroid | `https://apt.izzysoft.de/fdroid/api/v1/packages/{package}` | |

## Limits

GitHub Pages free tier: 1 GB published site, soft 100 GB/month bandwidth. One small JSON file per app keeps each lookup around 1-2 KB. GitHub Actions on public repos is free on standard runners, so the daily job costs nothing. Scheduled workflows pause after 60 days with no repo activity; the daily index commits keep it alive.

## Who can use this

Official Morphe Manager does not read this index. It resolves downloads through Morphe's own server and falls back to a Google search. This index is for a Manager fork, a download helper app, or any tool that wants a free backup resolver: fetch `apps/<package>.json`, use the `found` links, and fall back to searching the provider sites directly from the phone when the index has no found link, since phones are blocked far less often than servers.

## Adding apps

Add an entry to `apps.json` with name, package, and versions, then run the workflow manually or wait for the daily run. Manual link corrections are welcome by pull request; a manually verified `found` entry survives later blocked checks.
