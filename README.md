# APK Download Index

Free static index mapping Android package + version to original APK download page links across 21 provider sites. Links only, no APK files are hosted or downloaded.

Live index: https://mwbra130.github.io/apk-download-index/

Example entry file: https://mwbra130.github.io/apk-download-index/apps/com.shrey_businessx.android.json

Manifest: https://mwbra130.github.io/apk-download-index/manifest.json

## How it updates

A GitHub Actions workflow runs daily at 06:17 UTC and on manual dispatch. It runs `fetch_index.py`, which reads the seed list in `apps.json`, queries every provider in `providers.py` for each app, writes one JSON file per app under `apps/` plus `manifest.json`, rewrites the provider status section below when a status changes, commits any changes, and deploys the JSON to GitHub Pages.

Fetching is polite and bounded: at most three requests per provider per app (title search, package-ID fallback if needed, then the best app/version page), one second between requests, 15 second timeouts, a clear user agent, and no APK binary downloads.

The fetcher searches using the app title (which is how many mirror sites index apps), then inspects a candidate app/version page. A result is only `found` when the exact package identifier and exact requested version are both present in the fetched page or provider API. A title or slug match alone is never enough.

Statuses:

- `found` — exact package and exact version verified; URL points to the provider's app/version page.
- `app_found` — exact package verified, but the requested version was not present on the fetched page.
- `not_listed` — the search endpoint loaded successfully but no matching app candidate was found.
- `unverified` — a plausible app page was found, but its package identifier could not be confirmed.
- `blocked` — HTTP 401/403/412/429 or a recognizable automated-access challenge.
- `endpoint_error` — configured URL returned 404/410, an unexpected HTTP response, or a provider-side 5xx error.
- `network_error` — DNS, connection, or timeout failure.
- `parse_error` — empty, invalid, or unexpected response content.

A previously `found` link is retained when a later check has a transient failure (`blocked`, `network_error`, `endpoint_error`, or `parse_error`). The fetcher does not attempt to bypass provider access controls; blocked providers need an official API, permitted access, or manual verification.

The workflow runs `py_compile` and regression tests before contacting providers. Tests cover app-slug matching, exact package/version verification, and status classification.

## Index format

`apps/<package>.json`:

```json
{
  "name": "BusinessX",
  "package": "com.shrey_businessx.android",
  "updated_at": "2026-12-13T22:00:00Z",
  "versions": {
    "6.5.2": [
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

Seed app: BusinessX (`com.shrey_businessx.android`), versions 6.5.2 and 6.5.5. Blocked and error results move around between runs because the sites treat server IPs inconsistently. APKPure is known to list both versions (seen manually on its old-versions page), but its automated check is blocked, so it is recorded as `blocked`, not `found`. Nothing is marked found without evidence on the fetched page.

<!-- status:start -->
Statuses as of 2026-12-13T22:24:49Z. This section updates automatically when a run sees different statuses; exact per-entry check times are in the JSON files.

### BusinessX (`com.shrey_businessx.android`)

- 6.5.2: 0 found, 7 app_found, 1 unverified, 2 not_listed, 4 blocked, 2 endpoint_error, 5 network_error
- 6.5.5: 0 found, 7 app_found, 1 unverified, 2 not_listed, 4 blocked, 2 endpoint_error, 5 network_error

| Provider | Host | 6.5.2 | 6.5.5 |
| --- | --- | --- | --- |
| APKMirror | apkmirror.com | [unverified](https://www.apkmirror.com/?post_type=app_release&searchtype=apk&s=BusinessX&bundles%5B%5D=apkm_bundles&bundles%5B%5D=apk_files&nocorrect=true) | [unverified](https://www.apkmirror.com/?post_type=app_release&searchtype=apk&s=BusinessX&bundles%5B%5D=apkm_bundles&bundles%5B%5D=apk_files&nocorrect=true) |
| Uptodown | uptodown.com | [app_found](https://en.uptodown.com/android/search?query=com.shrey_businessx.android) | [app_found](https://en.uptodown.com/android/search?query=com.shrey_businessx.android) |
| APKPure | apkpure.com | [app_found](https://apkpure.com/search?q=BusinessX) | [app_found](https://apkpure.com/search?q=BusinessX) |
| APKCombo | apkcombo.com | blocked | blocked |
| APKCube | apkcube.com | [app_found](https://apkcube.com/search?q=BusinessX) | [app_found](https://apkcube.com/search?q=BusinessX) |
| Aptoide | aptoide.com | blocked | blocked |
| F-Droid | f-droid.org | endpoint_error | endpoint_error |
| GitHub Releases | github.com | not_listed | not_listed |
| APKFab | apkfab.com | blocked | blocked |
| APKDone | apkdone.com | [app_found](https://apkdone.com/search/?q=com.shrey_businessx.android) | [app_found](https://apkdone.com/search/?q=com.shrey_businessx.android) |
| APKFollow | apkfollow.com | network_error | network_error |
| APKsHub | apkshub.com | [app_found](https://apkshub.com/search?q=com.shrey_businessx.android) | [app_found](https://apkshub.com/search?q=com.shrey_businessx.android) |
| APKDl | apkdl.in | network_error | network_error |
| APKSupport | apksupport.com | network_error | network_error |
| APKMonk | apkmonk.com | network_error | network_error |
| APKHere | apkhere.com | [app_found](https://www.apkbe.com/search?q=com.shrey_businessx.android) | [app_found](https://www.apkbe.com/search?q=com.shrey_businessx.android) |
| AndroidAPKsFree | androidapksfree.com | endpoint_error | endpoint_error |
| Evozi APK Downloader | evozi.com | [app_found](https://apps.evozi.com/apk-downloader/?id=com.shrey_businessx.android) | [app_found](https://apps.evozi.com/apk-downloader/?id=com.shrey_businessx.android) |
| Mi9 | mi9.com | network_error | network_error |
| APKGk | apkgk.com | blocked | blocked |
| IzzyOnDroid | izzysoft.de | not_listed | not_listed |
<!-- status:end -->

IzzyOnDroid uses the repository's documented JSON package API and only marks an exact `versionName` match as `found`; it is useful for open-source apps, not a general-purpose proprietary APK mirror. Uptodown's search endpoint returns HTTP 410, so it records `endpoint_error` until a working search pattern is found. APK4Fun and APKHome were dropped after their search patterns returned 404 and a broken redirect; APKDone and APKsHub replaced them. Appteka was skipped because it is a modded-APK store; APKGk took its slot.

## Limits

GitHub Pages free tier: 1 GB published site, soft 100 GB/month bandwidth. One small JSON file per app keeps each lookup around 1-2 KB. GitHub Actions on public repos is free on standard runners, so the daily job costs nothing. Scheduled workflows pause after 60 days with no repo activity; the daily index commits keep it alive.

## Who can use this

Official Morphe Manager does not read this index. It resolves downloads through Morphe's own server and falls back to a Google search. This index is for a Manager fork, a download helper app, or any tool that wants a free backup resolver: fetch `apps/<package>.json`, use the `found` links, and fall back to searching the provider sites directly from the phone when the index has no found link, since phones are blocked far less often than servers.

## Adding apps

Add an entry to `apps.json` with name, package, and versions, then run the workflow manually or wait for the daily run. Manual link corrections are welcome by pull request; a manually verified `found` entry survives later blocked checks.
