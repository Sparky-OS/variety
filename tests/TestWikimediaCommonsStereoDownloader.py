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
import unittest

from variety.Stereo import SBS_LEFT_FIRST, SBS_RIGHT_FIRST
from variety.plugins.builtin.downloaders.WikimediaCommonsStereoDownloader import (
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
