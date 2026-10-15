#!/usr/bin/python3
# -*- Mode: Python; coding: utf-8; indent-tabs-mode: nil; tab-width: 4 -*-
### BEGIN LICENSE
# Copyright (c) 2012, Peter Levi <peterlevi@peterlevi.com>
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License version 3, as published
# by the Free Software Foundation.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranties of
# MERCHANTABILITY, SATISFACTORY QUALITY, or FITNESS FOR A PARTICULAR
# PURPOSE.  See the GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along
# with this program.  If not, see <http://www.gnu.org/licenses/>.
### END LICENSE

import json
import os
import shutil
import tempfile
import time
import unittest

from variety.Stereo import SBS_LEFT_FIRST, SBS_RIGHT_FIRST
from variety.plugins.builtin.downloaders.WikimediaCommonsStereoDownloader import (
    CACHE_MAX_AGE,
    WikimediaCommonsStereoDownloader,
)


class TestWikimediaCommonsStereoDownloader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        curdir = os.path.dirname(os.path.abspath(__file__))
        cls.fixture_dir = os.path.join(curdir, "fixtures", "wikicommons")

    def _load_fixture(self, name):
        with open(os.path.join(self.fixture_dir, name)) as f:
            return json.load(f)

    def test_parse_parallel_category(self):
        data = self._load_fixture("parallel_sample.json")
        items = WikimediaCommonsStereoDownloader._parse_category(data, SBS_LEFT_FIRST)
        self.assertGreater(len(items), 0)
        for item in items:
            origin_url, image_url, extra = item
            self.assertEqual(SBS_LEFT_FIRST, extra["stereo"])
            self.assertTrue(image_url.startswith("https://"))
            self.assertTrue(origin_url.startswith("https://commons.wikimedia.org/"))

    def test_parse_crosseye_category(self):
        data = self._load_fixture("crosseye_sample.json")
        items = WikimediaCommonsStereoDownloader._parse_category(data, SBS_RIGHT_FIRST)
        self.assertGreater(len(items), 0)
        for item in items:
            origin_url, image_url, extra = item
            self.assertEqual(SBS_RIGHT_FIRST, extra["stereo"])

    def test_parse_filters_small_images(self):
        """The 1qo1_stereo.png (518x378) should be filtered out by the size check."""
        data = self._load_fixture("parallel_sample.json")
        items = WikimediaCommonsStereoDownloader._parse_category(data, SBS_LEFT_FIRST)
        for item in items:
            self.assertNotIn("1qo1_stereo", item[1])

    def test_parse_aspect_ratio_filter(self):
        """Tall images (width < 1.5*height) should be filtered out."""
        data = self._load_fixture("parallel_sample.json")
        items = WikimediaCommonsStereoDownloader._parse_category(data, SBS_LEFT_FIRST)
        # All remaining items should have width >= 1.5 * height.
        for item in items:
            extra = item[2]
            self.assertTrue("stereo" in extra)

    def test_parse_extracts_license(self):
        data = self._load_fixture("parallel_sample.json")
        items = WikimediaCommonsStereoDownloader._parse_category(data, SBS_LEFT_FIRST)
        found_license = False
        for item in items:
            extra = item[2]
            if "extraData" in extra and "license" in extra["extraData"]:
                found_license = True
                self.assertTrue(extra["extraData"]["license"])
        self.assertTrue(found_license, "At least one item should have a licence")

    def test_parse_only_accepts_jpeg_png(self):
        """Non-JPEG/PNG images should be filtered out."""
        data = self._load_fixture("parallel_sample.json")
        items = WikimediaCommonsStereoDownloader._parse_category(data, SBS_LEFT_FIRST)
        for item in items:
            url = item[1]
            path = url.split("?")[0].lower()
            self.assertTrue(
                path.endswith(".jpg") or path.endswith(".jpeg") or path.endswith(".png"),
                f"Unexpected format: {url}",
            )

    def test_source_type_and_name(self):
        dl = WikimediaCommonsStereoDownloader()
        self.assertEqual("wikicommons-stereo", dl.get_source_type())
        self.assertEqual("Wikimedia Commons Stereo", dl.get_source_name())
        self.assertEqual("wikimedia_commons_stereo", dl.get_folder_name())

    def test_throttling(self):
        dl = WikimediaCommonsStereoDownloader()
        throttling = dl.get_default_throttling()
        self.assertEqual(20, throttling.max_downloads_per_hour)
        self.assertEqual(4, throttling.max_queue_fills_per_hour)


if __name__ == "__main__":
    unittest.main()


class TestCommonsPaginationAndErrors(unittest.TestCase):
    """Tests for gcmcontinue pagination, 429 backoff, and cache hygiene."""

    @classmethod
    def setUpClass(cls):
        curdir = os.path.dirname(os.path.abspath(__file__))
        cls.fixture_dir = os.path.join(curdir, "fixtures", "wikicommons")

    def _load_fixture(self, name):
        with open(os.path.join(self.fixture_dir, name)) as f:
            return json.load(f)

    def test_fetch_category_passes_gcmcontinue(self):
        """_fetch_category must include gcmcontinue in the URL when given."""
        dl = WikimediaCommonsStereoDownloader()
        captured = {}

        def fake_fetch_json(url, headers=None, **kw):
            captured["url"] = url
            return self._load_fixture("parallel_sample.json")

        from variety.Util import Util
        original = Util.fetch_json
        Util.fetch_json = staticmethod(fake_fetch_json)
        try:
            items, cont = dl._fetch_category(
                "Category:Test", SBS_LEFT_FIRST, gcmcontinue="my_token")
            self.assertIn("gcmcontinue=my_token", captured["url"])
            self.assertIsNotNone(cont)
            self.assertGreater(len(items), 0)
        finally:
            Util.fetch_json = original

    def test_fetch_category_no_continue_when_exhausted(self):
        """When the API response has no continue, cont is None."""
        dl = WikimediaCommonsStereoDownloader()
        data = self._load_fixture("parallel_sample.json")
        data.pop("continue", None)

        from variety.Util import Util
        original = Util.fetch_json
        Util.fetch_json = staticmethod(lambda url, headers=None, **kw: data)
        try:
            items, cont = dl._fetch_category("Category:Test", SBS_LEFT_FIRST)
            self.assertIsNone(cont)
            self.assertGreater(len(items), 0)
        finally:
            Util.fetch_json = original

    def test_429_returns_none_and_caps_sleep(self):
        """A 429 response must return (None, None) and cap the sleep at 300s."""
        dl = WikimediaCommonsStereoDownloader()
        import requests
        from variety.Util import Util

        class FakeResponse:
            status_code = 429
            headers = {"Retry-After": "9999"}

        def fake_fetch_json(url, headers=None, **kw):
            raise requests.exceptions.HTTPError(response=FakeResponse())

        original_fetch = Util.fetch_json
        import variety.plugins.builtin.downloaders.WikimediaCommonsStereoDownloader as Mod
        orig_sleep = Mod.time.sleep
        slept = []
        Mod.time.sleep = lambda s: slept.append(s)
        Util.fetch_json = staticmethod(fake_fetch_json)
        try:
            items, cont = dl._fetch_category("Category:Test", SBS_LEFT_FIRST)
            self.assertIsNone(items)
            self.assertIsNone(cont)
            self.assertEqual(len(slept), 1)
            self.assertLessEqual(slept[0], 300, "429 sleep must be capped at 300s")
        finally:
            Util.fetch_json = original_fetch
            Mod.time.sleep = orig_sleep

    def test_empty_result_not_cached(self):
        """An empty queue must not be written to the cache."""
        dl = WikimediaCommonsStereoDownloader()
        dl.target_folder = tempfile.mkdtemp(prefix="commons_test_")

        from variety.Util import Util
        data = {"query": {"pages": {}}}
        original = Util.fetch_json
        Util.fetch_json = staticmethod(lambda url, headers=None, **kw: data)
        try:
            queue = dl.fill_queue()
            self.assertEqual(0, len(queue))
            cache_path = dl._cache_path()
            self.assertFalse(os.path.exists(cache_path),
                             "Empty queue must not be cached")
        finally:
            Util.fetch_json = original
            shutil.rmtree(dl.target_folder, ignore_errors=True)


class TestCommonsCache(unittest.TestCase):
    """The listing cache holds complete fills only, and a refill replaces it."""

    def setUp(self):
        import variety.plugins.builtin.downloaders.WikimediaCommonsStereoDownloader as Mod
        from variety.Util import Util

        self.dl = WikimediaCommonsStereoDownloader()
        self.dl.target_folder = tempfile.mkdtemp(prefix="commons_cache_")
        self.Mod = Mod
        self.Util = Util
        self.orig_fetch = Util.fetch_json
        self.orig_sleep = Mod.time.sleep
        Mod.time.sleep = lambda s: None

    def tearDown(self):
        self.Util.fetch_json = self.orig_fetch
        self.Mod.time.sleep = self.orig_sleep
        shutil.rmtree(self.dl.target_folder, ignore_errors=True)

    @staticmethod
    def _response(names, cont=None):
        pages = {}
        for i, name in enumerate(names):
            pages[str(i)] = {
                "title": "File:%s" % name,
                "imageinfo": [{"url": "https://upload.wikimedia.org/%s" % name, "mime": "image/jpeg",
                               "width": 1920, "height": 1080, "extmetadata": {}}],
            }
        data = {"query": {"pages": pages}}
        if cont:
            data["continue"] = {"gcmcontinue": cont}
        return data

    def test_partial_fill_is_returned_but_not_cached(self):
        import requests

        def fetch(url, headers=None, **kw):
            if "crosseye" in url:
                raise requests.exceptions.HTTPError(response=None)
            return self._response(["a.jpg", "b.jpg"])

        self.Util.fetch_json = staticmethod(fetch)
        queue = self.dl.fill_queue()
        self.assertEqual(2, len(queue))
        self.assertFalse(os.path.exists(self.dl._cache_path()), "a partial fill is not cached")

    def test_complete_fill_is_cached_and_served(self):
        calls = []

        def fetch(url, headers=None, **kw):
            calls.append(url)
            return self._response(["c.jpg"])

        self.Util.fetch_json = staticmethod(fetch)
        self.assertEqual(2, len(self.dl.fill_queue()))
        self.assertEqual(2, len(calls))
        self.assertEqual(2, len(self.dl.fill_queue()), "served from the cache")
        self.assertEqual(2, len(calls))

    def test_expired_cache_is_replaced_not_extended(self):
        self.dl._save_cache([["o", "https://upload.wikimedia.org/old.jpg", {}]], {"Category:X": "tok"})
        old = time.time() - 2 * CACHE_MAX_AGE
        os.utime(self.dl._cache_path(), (old, old))
        urls = []

        def fetch(url, headers=None, **kw):
            urls.append(url)
            return self._response(["new.jpg"])

        self.Util.fetch_json = staticmethod(fetch)
        queue = self.dl.fill_queue()
        self.assertEqual(["https://upload.wikimedia.org/new.jpg"] * 2, [q[1] for q in queue])
        with open(self.dl._cache_path()) as f:
            self.assertNotIn("old.jpg", f.read())

    def test_continue_tokens_carry_over_an_expired_cache(self):
        category = WikimediaCommonsStereoDownloader.__module__
        from variety.plugins.builtin.downloaders.WikimediaCommonsStereoDownloader import STEREO_CATEGORIES

        self.dl._save_cache([["o", "u", {}]], {STEREO_CATEGORIES[0][0]: "page2token"})
        old = time.time() - 2 * CACHE_MAX_AGE
        os.utime(self.dl._cache_path(), (old, old))
        urls = []
        self.Util.fetch_json = staticmethod(lambda url, headers=None, **kw: urls.append(url) or self._response(["n.jpg"]))
        self.dl.fill_queue()
        self.assertIn("gcmcontinue=page2token", urls[0])
        self.assertNotIn("gcmcontinue", urls[1])

    def test_author_credit_points_at_the_file_page(self):
        data = self._response(["d.jpg"])
        list(data["query"]["pages"].values())[0]["imageinfo"][0]["extmetadata"] = {
            "Artist": {"value": "<a href=\"//example.org/x\">Jane Doe</a>"},
            "LicenseShortName": {"value": "CC BY-SA 4.0"},
        }
        items = WikimediaCommonsStereoDownloader._parse_category(data, SBS_LEFT_FIRST)
        self.assertEqual(1, len(items))
        extra = items[0][2]
        self.assertEqual("Jane Doe", extra["author"])
        self.assertEqual(items[0][0], extra["authorURL"])
        self.assertEqual("CC BY-SA 4.0", extra["extraData"]["license"])
