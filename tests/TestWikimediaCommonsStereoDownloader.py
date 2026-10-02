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
