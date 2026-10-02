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
    SBS_LEFT_FIRST,
    SBS_RIGHT_FIRST,
    TOP_BOTTOM,
    build_stereo_imagemagick_args,
    is_stereo_packed,
    stereo_per_eye_args,
)


class TestStereoDisplayModes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="variety_stereo_dm_test_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def test_is_stereo_packed(self):
        self.assertTrue(is_stereo_packed(SBS_LEFT_FIRST))
        self.assertTrue(is_stereo_packed(SBS_RIGHT_FIRST))
        self.assertTrue(is_stereo_packed(TOP_BOTTOM))
        self.assertFalse(is_stereo_packed("mpo"))
        self.assertFalse(is_stereo_packed("anaglyph-red-cyan"))
        self.assertFalse(is_stereo_packed(None))

    def test_build_stereo_imagemagick_args_sbs(self):
        per_eye = ["-scale", "1920x1080^", "-gravity", "center", "-extent", "1920x1080"]
        args = build_stereo_imagemagick_args(SBS_LEFT_FIRST, per_eye, "+append")
        self.assertIsNotNone(args)
        self.assertIn("(", args)
        self.assertIn(")", args)
        self.assertIn("+append", args)
        self.assertIn("-delete", args)
        self.assertIn("50%x100%+0+0", args)
        self.assertIn("50%x100%+50%+0", args)
        # Two crops, two sets of per_eye args
        self.assertEqual(2, args.count("("))
        self.assertEqual(2, args.count(")"))

    def test_build_stereo_imagemagick_args_tb(self):
        per_eye = ["-scale", "1920x1080^"]
        args = build_stereo_imagemagick_args(TOP_BOTTOM, per_eye, "-append")
        self.assertIsNotNone(args)
        self.assertIn("-append", args)
        self.assertIn("100%x50%+0+0", args)
        self.assertIn("100%x50%+0+50%", args)

    def test_build_stereo_imagemagick_args_non_stereo(self):
        args = build_stereo_imagemagick_args("mpo", ["-scale", "1920x1080^"], "+append")
        self.assertIsNone(args)

    def test_stereo_per_eye_args_sbs(self):
        per_eye, append_op = stereo_per_eye_args(SBS_LEFT_FIRST, 1920, 1080)
        self.assertIsNotNone(per_eye)
        self.assertEqual("+append", append_op)
        self.assertIn("-scale", per_eye)
        self.assertIn("1920x1080^", per_eye)
        self.assertIn("-extent", per_eye)

    def test_stereo_per_eye_args_tb(self):
        per_eye, append_op = stereo_per_eye_args(TOP_BOTTOM, 1920, 1080)
        self.assertEqual("-append", append_op)

    def test_stereo_per_eye_args_non_stereo(self):
        per_eye, append_op = stereo_per_eye_args("mpo", 1920, 1080)
        self.assertIsNone(per_eye)
        self.assertIsNone(append_op)

    def test_stereo_per_eye_args_with_extra(self):
        per_eye, append_op = stereo_per_eye_args(SBS_LEFT_FIRST, 1920, 1080, "-paint 5")
        self.assertIn("-paint", per_eye)
        self.assertIn("5", per_eye)

    def test_display_mode_zoom_stereo(self):
        """The zoom display mode fn should produce stereo-aware IM commands for SBS images."""
        from variety.plugins.builtin.display_modes.StereoDisplayModesPlugin import _zoom_fn

        # Create a SBS test image with stereo metadata
        w, h = 512, 256
        sbs = Image.new("RGB", (w * 2, h), (100, 100, 100))
        sbs_path = os.path.join(self.tmpdir, "zoom_sbs.jpg")
        sbs.save(sbs_path)

        # Write stereo metadata so get_stereo_layout returns SBS_LEFT_FIRST
        from variety.Util import Util

        Util.write_metadata(sbs_path, {"stereo": SBS_LEFT_FIRST})

        # Mock the display size
        original = Util.get_primary_display_size
        Util.get_primary_display_size = staticmethod(lambda hidpi_scaled=False: (1920, 1080))
        try:
            data = _zoom_fn(sbs_path)
            self.assertEqual("zoom", data.set_wallpaper_param)
            self.assertIsNotNone(data.imagemagick_cmd)
            self.assertIn("+append", data.imagemagick_cmd)
        finally:
            Util.get_primary_display_size = original

    def test_display_mode_zoom_non_stereo(self):
        """The zoom display mode fn should produce normal IM commands for non-stereo images."""
        from variety.plugins.builtin.display_modes.StereoDisplayModesPlugin import _zoom_fn

        w, h = 256, 256
        normal = Image.new("RGB", (w, h), (100, 100, 100))
        normal_path = os.path.join(self.tmpdir, "zoom_normal.jpg")
        normal.save(normal_path)

        from variety.Util import Util

        original = Util.get_primary_display_size
        Util.get_primary_display_size = staticmethod(lambda hidpi_scaled=False: (1920, 1080))
        try:
            data = _zoom_fn(normal_path)
            self.assertEqual("zoom", data.set_wallpaper_param)
            self.assertIsNotNone(data.imagemagick_cmd)
            self.assertNotIn("+append", data.imagemagick_cmd)
            self.assertIn("-scale", data.imagemagick_cmd)
        finally:
            Util.get_primary_display_size = original

    def test_plugin_order(self):
        from variety.plugins.builtin.display_modes.StereoDisplayModesPlugin import (
            StereoDisplayModesPlugin,
        )

        plugin = StereoDisplayModesPlugin()
        self.assertEqual(1500, plugin.order())

    def test_plugin_modes(self):
        from variety.plugins.builtin.display_modes.StereoDisplayModesPlugin import (
            StereoDisplayModesPlugin,
        )

        plugin = StereoDisplayModesPlugin()
        modes = plugin.display_modes()
        ids = [m.id for m in modes]
        self.assertIn("zoom", ids)
        self.assertIn("fill-with-black", ids)
        self.assertIn("fill-with-blur", ids)
        self.assertIn("smart", ids)


if __name__ == "__main__":
    unittest.main()
