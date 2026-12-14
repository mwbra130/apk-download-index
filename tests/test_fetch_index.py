import unittest
from unittest.mock import patch

import fetch_index


APP = {"name": "BusinessX", "package": "com.example.businessx", "versions": ["6.5.2", "6.5.5"]}
PROVIDER = {
    "id": "example",
    "name": "Example",
    "host": "example.test",
    "url": "https://example.test/search?q={query}",
    "versions_suffix": None,
}


class FetcherTests(unittest.TestCase):
    def test_version_match_requires_boundaries(self):
        self.assertTrue(fetch_index.version_in("Version 6.5.2 released", "6.5.2"))
        self.assertFalse(fetch_index.version_in("Version 16.5.20 released", "6.5.2"))

    def test_hyphenated_apkmirror_version_matches_slug_prefix(self):
        self.assertTrue(fetch_index.version_in("whatsapp-2-26-49-80-release", "2.26.49.80"))
        self.assertTrue(fetch_index.version_in("shazam-find-music-15-0-0-241107", "15.0.0"))
        self.assertFalse(fetch_index.version_in("app-12-26-49-80-release", "2.26.49.80"))

    def test_candidate_matches_app_slug_without_package_in_url(self):
        page = '<a href="/app/businessx/">BusinessX - Download</a>'
        self.assertEqual(
            fetch_index.candidate_links(page, "https://example.test/search", PROVIDER, APP),
            ["https://example.test/app/businessx/"],
        )

    def test_title_alone_does_not_prove_package_identity(self):
        self.assertFalse(fetch_index.package_is_proven("BusinessX version 6.5.2", APP["package"]))
        self.assertTrue(fetch_index.package_is_proven("packageName=com.example.businessx", APP["package"]))

    def test_http_errors_are_not_reported_as_missing_apps(self):
        self.assertEqual(fetch_index.classify_response(403, "forbidden", None)[0], "blocked")
        self.assertEqual(fetch_index.classify_response(404, "not found", None)[0], "endpoint_error")
        self.assertEqual(fetch_index.classify_response(None, "", "DNS failure")[0], "network_error")

    @patch("fetch_index.time.sleep", return_value=None)
    @patch("fetch_index.fetch")
    def test_exact_package_and_version_are_required_for_found(self, mock_fetch, _sleep):
        search = '<html><a href="/app/businessx/">BusinessX</a></html>'
        detail = '<html>BusinessX packageName=com.example.businessx Version 6.5.2</html>'
        mock_fetch.side_effect = [
            (200, "https://example.test/search?q=BusinessX", search, None),
            (200, "https://example.test/app/businessx/", detail, None),
        ]
        result = fetch_index.check_provider(PROVIDER, APP)
        self.assertEqual(result["6.5.2"][0], "found")
        self.assertEqual(result["6.5.5"][0], "app_found")

    @patch("fetch_index.time.sleep", return_value=None)
    @patch("fetch_index.fetch")
    def test_title_match_without_package_is_unverified(self, mock_fetch, _sleep):
        search = '<html><a href="/app/businessx/">BusinessX</a></html>'
        detail = '<html>BusinessX version 6.5.2</html>'
        mock_fetch.side_effect = [
            (200, "https://example.test/search?q=BusinessX", search, None),
            (200, "https://example.test/app/businessx/", detail, None),
        ]
        result = fetch_index.check_provider(PROVIDER, APP)
        self.assertEqual(result["6.5.2"][0], "unverified")

    def test_exact_version_link_prefers_version_detail_not_binary(self):
        page = """
        <a href="/app/businessx/6.5.2/">Version 6.5.2</a>
        <a href="/download/businessx-6.5.2.apk">Download 6.5.2</a>
        """
        self.assertEqual(
            fetch_index.exact_version_link(
                page, "https://example.test/app/businessx/",
                PROVIDER, "6.5.2",
            ),
            "https://example.test/app/businessx/6.5.2/",
        )

    @patch("fetch_index.time.sleep", return_value=None)
    @patch("fetch_index.fetch")
    def test_search_snippet_is_not_accepted_as_exact_version_page(self, mock_fetch, _sleep):
        search = '<html>com.example.businessx version 6.5.2 is indexed</html>'
        mock_fetch.return_value = (
            200, "https://example.test/search?q=BusinessX", search, None,
        )
        result = fetch_index.check_provider(PROVIDER, APP)
        self.assertEqual(result["6.5.2"][0], "not_listed")
        self.assertIsNone(result["6.5.2"][1])

    def test_apkmirror_release_parser_keeps_real_independent_slugs(self):
        page = """
        <a href="/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/">
          WhatsApp Messenger 2.26.49.80
        </a>
        <a href="/apk/apple-inc/shazam/shazam-15-0-0-release/">
          Shazam 15.0.0
        </a>
        """
        app = {"name": "WhatsApp", "package": "com.whatsapp", "versions": ["2.26.49.80"]}
        self.assertEqual(
            fetch_index.apkmirror_release_links(
                page, "https://www.apkmirror.com/", app, "2.26.49.80"
            ),
            ["https://www.apkmirror.com/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/"],
        )

    def test_apkmirror_variant_parser_accepts_distinct_variant_names_and_apkm(self):
        page = """
        <a href="/apk/apple-inc/shazam/shazam-15-0-0-release/shazam-find-music-concerts-15-0-0-241107-android-apk-download/">
          Shazam 15.0.0
        </a>
        <a href="/apk/example/app/app-1-release/app-1-android-apkm-download/">Bundle</a>
        <a href="https://other.example/app-1-android-apk-download/">Wrong host</a>
        """
        links = fetch_index.apkmirror_variant_links(
            page, "https://www.apkmirror.com/apk/apple-inc/shazam/shazam-15-0-0-release/"
        )
        self.assertEqual(
            links[0],
            "https://www.apkmirror.com/apk/apple-inc/shazam/shazam-15-0-0-release/shazam-find-music-concerts-15-0-0-241107-android-apk-download/",
        )
        self.assertEqual(len(links), 2)

    @patch("fetch_index.time.sleep", return_value=None)
    @patch("fetch_index.fetch")
    def test_apkmirror_resolves_release_then_variant_without_guessing_slugs(self, mock_fetch, _sleep):
        provider = {
            "id": "apkmirror",
            "name": "APKMirror",
            "host": "apkmirror.com",
            "url": "https://www.apkmirror.com/?post_type=app_release&searchtype=apk&s={query}",
            "kind": "apkmirror",
        }
        app = {"name": "WhatsApp", "package": "com.whatsapp", "versions": ["2.26.49.80"]}
        search = """
        <html><a href="/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/">
        WhatsApp Messenger 2.26.49.80</a></html>
        """
        release = """
        <html>packageName=com.whatsapp Version 2.26.49.80
        <a href="/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/whatsapp-2-26-49-80-android-apk-download/">
        Download APK</a></html>
        """
        mock_fetch.side_effect = [
            (200, "https://www.apkmirror.com/?post_type=app_release&searchtype=apk&s=WhatsApp", search, None),
            (200, "https://www.apkmirror.com/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/", release, None),
        ]
        result = fetch_index.check_provider(provider, app)
        self.assertEqual(result["2.26.49.80"][0], "found")
        self.assertEqual(
            result["2.26.49.80"][1],
            "https://www.apkmirror.com/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/whatsapp-2-26-49-80-android-apk-download/",
        )
        self.assertEqual(mock_fetch.call_count, 2)

    @patch("fetch_index.time.sleep", return_value=None)
    @patch("fetch_index.fetch")
    def test_apkmirror_does_not_mark_release_found_without_variant_link(self, mock_fetch, _sleep):
        provider = {
            "id": "apkmirror",
            "name": "APKMirror",
            "host": "apkmirror.com",
            "url": "https://www.apkmirror.com/?post_type=app_release&searchtype=apk&s={query}",
            "kind": "apkmirror",
        }
        app = {"name": "WhatsApp", "package": "com.whatsapp", "versions": ["2.26.49.80"]}
        search = '<a href="/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/">WhatsApp 2.26.49.80</a>'
        release = '<html>packageName=com.whatsapp Version 2.26.49.80</html>'
        mock_fetch.side_effect = [
            (200, "https://www.apkmirror.com/?s=WhatsApp", search, None),
            (200, "https://www.apkmirror.com/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/", release, None),
        ]
        result = fetch_index.check_provider(provider, app)
        self.assertEqual(result["2.26.49.80"][0], "app_found")
        self.assertEqual(result["2.26.49.80"][1], "https://www.apkmirror.com/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/")


    def test_apkmirror_app_page_and_rss_feed_resolve_release_without_slug_guessing(self):
        app_page = '<a href="/apk/whatsapp-inc/whatsapp-messenger/">WhatsApp Messenger</a>'
        links = fetch_index.apkmirror_app_links(
            app_page, "https://www.apkmirror.com/?s=WhatsApp",
            {"name": "WhatsApp", "package": "com.whatsapp"},
        )
        self.assertEqual(
            links,
            ["https://www.apkmirror.com/apk/whatsapp-inc/whatsapp-messenger/"],
        )
        feed = """<?xml version="1.0"?>
        <rss><channel><item>
          <title>WhatsApp Messenger 2.26.49.80</title>
          <link>https://www.apkmirror.com/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/</link>
        </item></channel></rss>"""
        self.assertEqual(
            fetch_index.apkmirror_feed_release_links(
                feed, "https://www.apkmirror.com/apk/whatsapp-inc/whatsapp-messenger/feed/",
                "2.26.49.80",
            ),
            ["https://www.apkmirror.com/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/"],
        )

    def test_apkmirror_uses_public_rss_search_before_html_search(self):
        provider = {
            "id": "apkmirror", "name": "APKMirror", "host": "apkmirror.com",
            "url": "https://www.apkmirror.com/?s={query}",
            "rss_search_url": "https://www.apkmirror.com/feed/?s={query}",
            "fallback_url": "https://www.apkmirror.com/?post_type=app_release&searchtype=apk&s={query}",
            "kind": "apkmirror",
        }
        app = {"name": "WhatsApp", "package": "com.whatsapp", "versions": ["2.26.49.80"]}
        feed = """<?xml version="1.0"?><rss><channel><item>
        <title>WhatsApp Messenger 2.26.49.80</title>
        <link>https://www.apkmirror.com/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/</link>
        </item></channel></rss>"""
        release = """<html>packageName=com.whatsapp Version 2.26.49.80
        <a href="/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/whatsapp-2-26-49-80-android-apk-download/">Download APK</a></html>"""
        with patch("fetch_index.time.sleep", return_value=None), patch(
            "fetch_index.random.uniform", return_value=5
        ), patch("fetch_index.fetch", side_effect=[
            (200, "https://www.apkmirror.com/feed/?s=WhatsApp", feed, None),
            (200, "https://www.apkmirror.com/apk/whatsapp-inc/whatsapp-messenger/whatsapp-2-26-49-80-release/", release, None),
        ]) as mock_fetch:
            result = fetch_index.check_provider(provider, app)
        self.assertEqual(result["2.26.49.80"][0], "found")
        self.assertTrue(result["2.26.49.80"][1].endswith("whatsapp-2-26-49-80-android-apk-download/"))
        self.assertEqual(mock_fetch.call_count, 2)


    def test_apkpure_slug_is_extracted_from_actual_package_path(self):
        self.assertEqual(
            fetch_index.apkpure_app_slug(
                "https://apkpure.com/instagram/com.instagram.android",
                "com.instagram.android",
            ),
            "instagram",
        )
        self.assertIsNone(
            fetch_index.apkpure_app_slug(
                "https://apkpure.com/search?q=Instagram",
                "com.instagram.android",
            )
        )

    @patch("fetch_index.time.sleep", return_value=None)
    @patch("fetch_index.fetch")
    def test_apkpure_builds_and_verifies_exact_version_url(self, mock_fetch, _sleep):
        provider = {
            "id": "apkpure", "name": "APKPure", "host": "apkpure.com",
            "url": "https://apkpure.com/search?q={query}", "kind": "apkpure",
        }
        app = {
            "name": "Instagram", "package": "com.instagram.android",
            "versions": ["458.0.0.58.163"],
        }
        search = '<a href="/instagram/com.instagram.android">Instagram</a>'
        app_page = '<html>packageName=com.instagram.android Instagram</html>'
        version_page = '<html>com.instagram.android Version 458.0.0.58.163</html>'
        expected = "https://apkpure.com/instagram/com.instagram.android/download/458.0.0.58.163"
        mock_fetch.side_effect = [
            (200, "https://apkpure.com/search?q=Instagram", search, None),
            (200, "https://apkpure.com/instagram/com.instagram.android", app_page, None),
            (200, expected, version_page, None),
        ]
        result = fetch_index.check_provider(provider, app)
        self.assertEqual(result["458.0.0.58.163"][0], "found")
        self.assertEqual(result["458.0.0.58.163"][1], expected)
        self.assertEqual(mock_fetch.call_args_list[2].args[0], expected)

    @patch("fetch_index.time.sleep", return_value=None)
    @patch("fetch_index.fetch")
    def test_apkpure_does_not_mark_wrong_version_as_found(self, mock_fetch, _sleep):
        provider = {
            "id": "apkpure", "name": "APKPure", "host": "apkpure.com",
            "url": "https://apkpure.com/search?q={query}", "kind": "apkpure",
        }
        app = {
            "name": "Instagram", "package": "com.instagram.android",
            "versions": ["460.0.0.0.30"],
        }
        search = '<a href="/instagram/com.instagram.android">Instagram</a>'
        app_page = '<html>packageName=com.instagram.android Instagram</html>'
        wrong_version_page = '<html>com.instagram.android Version 458.0.0.58.163</html>'
        mock_fetch.side_effect = [
            (200, "https://apkpure.com/search?q=Instagram", search, None),
            (200, "https://apkpure.com/instagram/com.instagram.android", app_page, None),
            (200, "https://apkpure.com/instagram/com.instagram.android/download/460.0.0.0.30",
             wrong_version_page, None),
        ]
        result = fetch_index.check_provider(provider, app)
        self.assertNotEqual(result["460.0.0.0.30"][0], "found")

    def test_readme_status_section_rewrites_only_on_change(self):
        import os
        import tempfile

        doc = {
            "name": "BusinessX",
            "package": "com.example.businessx",
            "versions": {
                "6.5.2": [{
                    "provider": "example", "provider_name": "Example",
                    "host": "example.test", "status": "blocked", "url": None,
                }],
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "README.md")
            with open(path, "w") as fh:
                fh.write("head\n<!-- status:start -->\nold\n<!-- status:end -->\ntail\n")
            self.assertTrue(fetch_index.update_readme([doc], "2026-01-01T00:00:00Z", path))
            with open(path) as fh:
                first = fh.read()
            self.assertIn("| Example | example.test | blocked |", first)
            self.assertTrue(first.startswith("head\n"))
            self.assertTrue(first.endswith("tail\n"))
            self.assertFalse(fetch_index.update_readme([doc], "2026-01-02T00:00:00Z", path))
            with open(path) as fh:
                self.assertEqual(fh.read(), first)
            doc["versions"]["6.5.2"][0]["status"] = "found"
            doc["versions"]["6.5.2"][0]["url"] = "https://example.test/app"
            self.assertTrue(fetch_index.update_readme([doc], "2026-01-03T00:00:00Z", path))
            with open(path) as fh:
                self.assertIn("[found](https://example.test/app)", fh.read())


if __name__ == "__main__":
    unittest.main()


class TemplateTests(unittest.TestCase):
    def test_registry_is_official_only_and_templated(self):
        from providers import PROVIDERS
        ids = [p["id"] for p in PROVIDERS]
        self.assertNotIn("apkdone", ids)
        for provider in PROVIDERS:
            self.assertTrue(provider.get("template"), provider["id"])

    @patch("fetch_index.time.sleep", return_value=None)
    @patch("fetch_index.fetch")
    def test_template_page_verified_without_search(self, mock_fetch, _sleep):
        provider = {
            "id": "example", "name": "Example", "host": "example.test",
            "template": "https://example.test/{slug}/{package}",
            "versions_template": "https://example.test/{slug}/{package}/versions",
            "url": "https://example.test/search?q={query}",
            "versions_suffix": None,
        }
        app = {"name": "BusinessX", "package": "com.example.businessx", "versions": ["6.5.2"]}
        mock_fetch.side_effect = [
            (200, "https://example.test/businessx/com.example.businessx",
             "<html>packageName=com.example.businessx</html>", None),
            (200, "https://example.test/businessx/com.example.businessx/versions",
             '<html><a href="/businessx/com.example.businessx/6.5.2/">6.5.2</a></html>', None),
        ]
        result = fetch_index.check_provider(provider, app)
        self.assertEqual(result["6.5.2"][0], "found")
        self.assertEqual(result["6.5.2"][1], "https://example.test/businessx/com.example.businessx/6.5.2/")
        self.assertEqual(mock_fetch.call_count, 2)

    @patch("fetch_index.time.sleep", return_value=None)
    @patch("fetch_index.fetch")
    def test_template_failure_falls_back_to_search(self, mock_fetch, _sleep):
        provider = {
            "id": "example", "name": "Example", "host": "example.test",
            "template": "https://example.test/{slug}/{package}",
            "url": "https://example.test/search?q={query}",
            "versions_suffix": None,
        }
        mock_fetch.side_effect = [
            (404, "https://example.test/businessx/com.example.businessx", "no", None),
            (200, "https://example.test/search?q=BusinessX",
             '<html><a href="/app/businessx/">BusinessX</a></html>', None),
            (200, "https://example.test/app/businessx/",
             "<html>packageName=com.example.businessx Version 6.5.2</html>", None),
        ]
        result = fetch_index.check_provider(provider, APP)
        self.assertEqual(result["6.5.2"][0], "found")

    def test_apkmirror_feed_evidence_found_when_release_page_blocked(self):
        provider = {
            "id": "apkmirror", "name": "APKMirror", "host": "apkmirror.com",
            "url": "https://www.apkmirror.com/?s={query}",
            "rss_search_url": "https://www.apkmirror.com/feed/?s={query}",
            "fallback_url": "https://www.apkmirror.com/?post_type=app_release&searchtype=apk&s={query}",
            "kind": "apkmirror",
        }
        app = {"name": "Instagram", "package": "com.instagram.android", "versions": ["458.0.0.58.163"]}
        feed = """<?xml version="1.0"?><rss><channel><item>
        <title>Instagram 458.0.0.58.163</title>
        <link>https://www.apkmirror.com/apk/instagram/instagram-instagram/instagram-458-0-0-58-163-release/</link>
        </item></channel></rss>"""
        cache = {"com.instagram.android": {"developer": "instagram", "slug": "instagram-instagram"}}
        with patch("fetch_index.time.sleep", return_value=None), patch(
            "fetch_index.random.uniform", return_value=5
        ), patch.object(fetch_index, "APKMIRROR_SLUG_CACHE", cache), patch(
            "fetch_index.fetch", side_effect=[
                (200, "https://www.apkmirror.com/apk/instagram/instagram-instagram/feed/", feed, None),
                (403, "https://www.apkmirror.com/apk/instagram/instagram-instagram/instagram-458-0-0-58-163-release/", "Just a moment...", None),
            ]
        ) as mock_fetch:
            result = fetch_index.check_provider(provider, app)
        self.assertEqual(result["458.0.0.58.163"][0], "found")
        self.assertTrue(result["458.0.0.58.163"][1].endswith("instagram-458-0-0-58-163-release/"))
        self.assertIn("/apk/instagram/instagram-instagram/feed/", mock_fetch.call_args_list[0][0][0])

    def test_apkmirror_search_index_evidence_is_unverified_not_found(self):
        provider = {
            "id": "apkmirror", "name": "APKMirror", "host": "apkmirror.com",
            "url": "https://www.apkmirror.com/?s={query}",
            "fallback_url": "https://www.apkmirror.com/?post_type=app_release&searchtype=apk&s={query}",
            "kind": "apkmirror",
        }
        app = {"name": "Instagram", "package": "com.instagram.android", "versions": ["458.0.0.58.163"]}
        bing = """<?xml version="1.0"?><rss><channel><item>
        <title>Instagram 458.0.0.58.163</title>
        <link>https://www.apkmirror.com/apk/instagram/instagram-instagram/instagram-458-0-0-58-163-release/</link>
        </item></channel></rss>"""
        with patch("fetch_index.time.sleep", return_value=None), patch(
            "fetch_index.random.uniform", return_value=5
        ), patch.object(fetch_index, "APKMIRROR_SLUG_CACHE", {}), patch(
            "fetch_index.fetch", side_effect=[
                (403, "https://www.apkmirror.com/?s=Instagram", "Just a moment...", None),
                (403, "https://www.apkmirror.com/?post_type=app_release&searchtype=apk&s=Instagram", "Just a moment...", None),
                (200, "https://search.brave.com/search", bing, None),
            ]
        ):
            result = fetch_index.check_provider(provider, app)
        self.assertEqual(result["458.0.0.58.163"][0], "unverified")


class ScalingTests(unittest.TestCase):
    def test_plan_work_skips_found_and_skipped_providers(self):
        apps = [{"name": "A", "package": "com.a", "versions": ["1.0"]}]
        prev = {"com.a": {
            ("1.0", "uptodown"): {"status": "found", "checked_at": "2026-01-01T00:00:00Z"},
        }}
        work = fetch_index.plan_work(apps, prev, {"apkmirror"}, 0)
        ids = [provider["id"] for _, provider in work]
        self.assertNotIn("uptodown", ids)
        self.assertNotIn("apkmirror", ids)
        self.assertEqual(len(ids), len(fetch_index.PROVIDERS) - 2)

    def test_plan_work_cap_prioritizes_never_checked(self):
        apps = [
            {"name": "A", "package": "com.a", "versions": ["1.0"]},
            {"name": "B", "package": "com.b", "versions": ["1.0"]},
        ]
        prev = {"com.a": {
            ("1.0", p["id"]): {"status": "blocked", "checked_at": "2026-01-01T00:00:00Z"}
            for p in fetch_index.PROVIDERS
        }, "com.b": {}}
        work = fetch_index.plan_work(apps, prev, set(), 3)
        self.assertEqual([app["package"] for app, _ in work], ["com.b"] * 3)

    def test_seed_extract_dedupes_and_skips_any_version_only(self):
        import seed_from_bundle
        patch_list = {"version": "1", "patches": [
            {"compatiblePackages": [
                {"packageName": "com.a", "name": "A",
                 "targets": [{"version": "1.0"}, {"version": "1.0"}, {"version": None}]},
                {"packageName": "com.b", "name": "B",
                 "targets": [{"version": None}]},
            ]},
        ]}
        seeded, skipped = seed_from_bundle.extract_apps(patch_list)
        self.assertEqual(seeded, [{"name": "A", "package": "com.a", "versions": ["1.0"]}])
        self.assertEqual(skipped, ["com.b"])

    def test_lane_circuit_breaker_after_dead_provider(self):
        apps = [{"name": str(i), "package": f"com.x{i}", "versions": ["1.0"]}
                for i in range(12)]
        provider = fetch_index.PROVIDERS[0]
        calls = []

        def dead(prov, app):
            calls.append(app["package"])
            return {"1.0": ("network_error", None, "dns")}

        with patch.object(fetch_index, "check_provider", side_effect=dead):
            results = fetch_index.run_checks([(app, provider) for app in apps])
        self.assertEqual(len(calls), 8)
        self.assertEqual(len(results), 12)
        self.assertIn("circuit breaker",
                      results[("com.x11", provider["id"])]["1.0"][2])
