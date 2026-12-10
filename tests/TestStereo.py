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

import os
import shutil
import tempfile
import unittest

from PIL import Image

from variety.Stereo import (
    ANAGLYPH_RED_CYAN,
    MPO,
    SBS_LEFT_FIRST,
    SBS_RIGHT_FIRST,
    TOP_BOTTOM,
    detect_stereo_layout,
    suggest_stereo_layout,
)
from variety.Util import Util


class TestStereo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="variety_stereo_test_")
        cls._make_images()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    @classmethod
    def _make_images(cls):
        """Create synthetic stereo images for detection tests."""
        w, h = 256, 128

        # Side-by-side: two correlated halves.
        sbs = Image.new("RGB", (w * 2, h))
        for x in range(w):
            val = int(x / w * 200) + 20
            for y in range(h):
                val_y = val + int(y / h * 30)
                sbs.putpixel((x, y), (val_y, val_y, val_y))
                sbs.putpixel((x + w, y), (val_y + 5, val_y + 5, val_y + 5))
        cls.sbs_path = os.path.join(cls.tmpdir, "stereo_sbs.jpg")
        sbs.save(cls.sbs_path)

        # Top-bottom: two correlated halves.
        tb = Image.new("RGB", (w, h * 2))
        for y in range(h):
            val = int(y / h * 200) + 20
            for x in range(w):
                val_x = val + int(x / w * 30)
                tb.putpixel((x, y), (val_x, val_x, val_x))
                tb.putpixel((x, y + h), (val_x + 5, val_x + 5, val_x + 5))
        cls.tb_path = os.path.join(cls.tmpdir, "stereo_tb.jpg")
        tb.save(cls.tb_path)

        # Anaglyph: red channel decorrelates from cyan (green+blue).
        ana = Image.new("RGB", (w, h))
        for x in range(w):
            for y in range(h):
                if x < w // 2:
                    ana.putpixel((x, y), (200, 20, 20))
                else:
                    ana.putpixel((x, y), (20, 200, 200))
        cls.ana_path = os.path.join(cls.tmpdir, "stereo_anaglyph.jpg")
        ana.save(cls.ana_path)

        # Normal photo: no stereo pattern.
        normal = Image.new("RGB", (w, h))
        for x in range(w):
            for y in range(h):
                v = int((x + y) / (w + h) * 200) + 20
                normal.putpixel((x, y), (v, v + 10, v + 20))
        cls.normal_path = os.path.join(cls.tmpdir, "normal_photo.jpg")
        normal.save(cls.normal_path)

        # Copy the shared test.jpg so metadata tests do not modify the original.
        curdir = os.path.dirname(os.path.abspath(__file__))
        cls.meta_path = os.path.join(cls.tmpdir, "test_meta.jpg")
        shutil.copy(os.path.join(curdir, "test.jpg"), cls.meta_path)

    # --- Extension-based detection (certain) ---

    def test_detect_jps(self):
        p = os.path.join(self.tmpdir, "photo.jps")
        shutil.copy(self.sbs_path, p)
        self.assertEqual(SBS_RIGHT_FIRST, detect_stereo_layout(p))

    def test_detect_mpo(self):
        p = os.path.join(self.tmpdir, "photo.mpo")
        shutil.copy(self.sbs_path, p)
        self.assertEqual(MPO, detect_stereo_layout(p))

    def test_detect_pns(self):
        p = os.path.join(self.tmpdir, "photo.pns")
        shutil.copy(self.sbs_path, p)
        self.assertEqual(SBS_RIGHT_FIRST, detect_stereo_layout(p))

    def test_detect_normal_jpg_returns_none(self):
        """detect_stereo_layout must not guess on ordinary wallpapers."""
        self.assertIsNone(detect_stereo_layout(self.normal_path))
        self.assertIsNone(detect_stereo_layout(self.sbs_path))

    def test_is_image_accepts_stereo_extensions(self):
        """Variety lists only files it calls images; JPS, PNS and MPO are among them."""
        for name in ("photo.jps", "photo.pns", "photo.mpo", "PHOTO.MPO"):
            self.assertTrue(Util.is_image(name), name)
        self.assertFalse(Util.is_image("photo.txt"))

    def test_layout_values_are_stereo3dlayout_words(self):
        """The metadata values are the Stereo3DLayout words other stereo programs read."""
        from variety.Stereo import STEREO_LAYOUTS

        self.assertEqual(
            (
                "sideBySideLeftFirst",
                "sideBySideRightFirst",
                "topBottomLeftFirst",
                "topBottomRightFirst",
                "multiView",
                "anaglyphCyanRed",
            ),
            STEREO_LAYOUTS,
        )

    def test_detect_unknown_extension_returns_none(self):
        p = os.path.join(self.tmpdir, "photo.xyz")
        shutil.copy(self.normal_path, p)
        self.assertIsNone(detect_stereo_layout(p))

    # --- Filename token suggestion (not certain) ---

    def test_suggest_token_sbs(self):
        p = os.path.join(self.tmpdir, "vacation-sbs-view.jpg")
        shutil.copy(self.normal_path, p)
        self.assertEqual(SBS_LEFT_FIRST, suggest_stereo_layout(p))

    def test_suggest_token_cross(self):
        p = os.path.join(self.tmpdir, "vacation-crosseye.jpg")
        shutil.copy(self.normal_path, p)
        self.assertEqual(SBS_RIGHT_FIRST, suggest_stereo_layout(p))

    def test_suggest_token_tab(self):
        p = os.path.join(self.tmpdir, "vacation-tab.jpg")
        shutil.copy(self.normal_path, p)
        self.assertEqual(TOP_BOTTOM, suggest_stereo_layout(p))

    def test_suggest_token_anaglyph(self):
        p = os.path.join(self.tmpdir, "mars-anaglyph.jpg")
        shutil.copy(self.normal_path, p)
        self.assertEqual(ANAGLYPH_RED_CYAN, suggest_stereo_layout(p))

    def test_suggest_anchored_cross_no_false_positive(self):
        """Bare 'cross' in 'Crossing_the_bridge' must not trigger."""
        p = os.path.join(self.tmpdir, "Crossing_the_bridge.jpg")
        shutil.copy(self.normal_path, p)
        self.assertIsNone(suggest_stereo_layout(p))

    # --- Pixel measurement suggestion (not certain) ---

    def test_suggest_pixel_sbs(self):
        self.assertEqual(SBS_LEFT_FIRST, suggest_stereo_layout(self.sbs_path))

    def test_suggest_pixel_tb(self):
        self.assertEqual(TOP_BOTTOM, suggest_stereo_layout(self.tb_path))

    def test_suggest_pixel_anaglyph(self):
        self.assertEqual(ANAGLYPH_RED_CYAN, suggest_stereo_layout(self.ana_path))

    def test_suggest_pixel_normal_returns_none(self):
        self.assertIsNone(suggest_stereo_layout(self.normal_path))

    # --- Sources that know the layout ---

    def test_reddit_layout_by_subreddit(self):
        from variety.plugins.builtin.downloaders.RedditDownloader import RedditDownloader

        self.assertEqual(SBS_LEFT_FIRST, RedditDownloader.stereo_layout("https://www.reddit.com/r/ParallelView"))
        self.assertEqual(SBS_RIGHT_FIRST, RedditDownloader.stereo_layout("https://www.reddit.com/r/CrossView/top/?t=month"))
        self.assertEqual(ANAGLYPH_RED_CYAN, RedditDownloader.stereo_layout("http://reddit.com/r/anaglyph"))
        self.assertIsNone(RedditDownloader.stereo_layout("https://www.reddit.com/r/EarthPorn"))
        self.assertIsNone(RedditDownloader.stereo_layout("https://www.reddit.com/user/someone"))

    def test_layout_from_tags(self):
        from variety.Stereo import stereo_layout_from_tags

        self.assertEqual(SBS_RIGHT_FIRST, stereo_layout_from_tags(["3d", "CrossView", "nature"]))
        self.assertEqual(SBS_LEFT_FIRST, stereo_layout_from_tags(["parallel", "stereo"]))
        self.assertEqual(ANAGLYPH_RED_CYAN, stereo_layout_from_tags(["Anaglyph"]))
        self.assertIsNone(stereo_layout_from_tags(["stereo", "3d"]))
        self.assertIsNone(stereo_layout_from_tags(["crossview", "parallel"]), "two layouts named: no guess")
        self.assertIsNone(stereo_layout_from_tags([]))

    def test_mediarss_item_layout(self):
        """A Flickr group feed item: the layout comes from the photographer's tags, or
        from a variety:stereo element when the feed states it; a plain item has none."""
        import xml.etree.ElementTree as ET

        from variety.plugins.builtin.downloaders.MediaRSSDownloader import MediaRSSDownloader

        feed = """<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/" xmlns:variety="http://vrty.org/"><channel>
<item><title>Cross</title><link>https://www.flickr.com/photos/a/1</link>
<media:content url="https://live.staticflickr.com/1_b.jpg" type="image/jpeg" width="2048" height="768"/>
<media:category scheme="urn:flickr:tags">3d crosseye stereo</media:category></item>
<item><title>Stated</title><link>https://www.flickr.com/photos/a/2</link>
<media:content url="https://live.staticflickr.com/2_b.jpg" type="image/jpeg" width="2048" height="768"/>
<variety:stereo layout="%s"/><media:category scheme="urn:flickr:tags">crosseye</media:category></item>
<item><title>Plain</title><link>https://www.flickr.com/photos/a/3</link>
<media:content url="https://live.staticflickr.com/3_b.jpg" type="image/jpeg" width="2048" height="768"/>
<media:category scheme="urn:flickr:tags">landscape</media:category></item>
</channel></rss>""" % TOP_BOTTOM
        saved = (MediaRSSDownloader.fetch, MediaRSSDownloader.is_in_downloaded, MediaRSSDownloader.is_in_favorites)
        MediaRSSDownloader.fetch = staticmethod(lambda url: ET.fromstring(feed))
        MediaRSSDownloader.is_in_downloaded = lambda self, url: False
        MediaRSSDownloader.is_in_favorites = lambda self, url: False
        try:
            source = type("Source", (), {"get_variety": lambda self: None})()
            dl = MediaRSSDownloader(source, "https://www.flickr.com/services/feeds/groups_pool.gne?id=x&format=rss_200")
            queue = sorted(dl.fill_queue(), key=lambda q: q[1])
        finally:
            MediaRSSDownloader.fetch, MediaRSSDownloader.is_in_downloaded, MediaRSSDownloader.is_in_favorites = saved
        self.assertEqual(3, len(queue))
        self.assertEqual(SBS_RIGHT_FIRST, queue[0][5].get("stereo"))
        self.assertEqual(TOP_BOTTOM, queue[1][5].get("stereo"), "the feed's own statement wins over tags")
        self.assertNotIn("stereo", queue[2][5])

    # --- Metadata round-trip ---

    def test_metadata_stereo_roundtrip(self):
        info = {
            "sourceURL": "b",
            "imageURL": "d",
            "sourceName": "a",
            "sourceLocation": "c",
            "sourceType": "wikicommons",
            "stereo": SBS_LEFT_FIRST,
        }
        self.assertTrue(Util.write_metadata(self.meta_path, info))
        result = Util.read_metadata(self.meta_path)
        self.assertEqual(SBS_LEFT_FIRST, result.get("stereo"))

    def test_metadata_stereo_cross(self):
        info = {"sourceURL": "b", "imageURL": "d", "stereo": SBS_RIGHT_FIRST}
        self.assertTrue(Util.write_metadata(self.meta_path, info))
        result = Util.read_metadata(self.meta_path)
        self.assertEqual(SBS_RIGHT_FIRST, result.get("stereo"))

    def test_get_stereo_layout_from_metadata(self):
        from variety.Stereo import get_stereo_layout

        info = {"sourceURL": "b", "imageURL": "d", "stereo": TOP_BOTTOM}
        self.assertTrue(Util.write_metadata(self.meta_path, info))
        self.assertEqual(TOP_BOTTOM, get_stereo_layout(self.meta_path))

    def test_get_stereo_layout_from_extension(self):
        from variety.Stereo import get_stereo_layout

        p = os.path.join(self.tmpdir, "photo.jps")
        shutil.copy(self.sbs_path, p)
        self.assertEqual(SBS_RIGHT_FIRST, get_stereo_layout(p))

    def test_get_stereo_layout_normal_returns_none(self):
        from variety.Stereo import get_stereo_layout

        self.assertIsNone(get_stereo_layout(self.normal_path))


if __name__ == "__main__":
    unittest.main()
