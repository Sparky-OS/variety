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
import subprocess
import tempfile
import unittest

from PIL import Image

from variety.Stereo import (
    MPO,
    SBS_LEFT_FIRST,
    SBS_RIGHT_FIRST,
    TOP_BOTTOM,
    build_stereo_imagemagick_args,
    is_stereo_packed,
    needs_per_eye_processing,
    stereo_cmd_string,
)


def _have_imagemagick():
    for cmd in ("magick", "convert"):
        if shutil.which(cmd):
            return True
    return False


def _magick_cmd():
    if shutil.which("magick"):
        return "magick"
    return "convert"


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
        self.assertTrue(is_stereo_packed(MPO))
        self.assertFalse(is_stereo_packed("anaglyph-red-cyan"))
        self.assertFalse(is_stereo_packed(None))

    def test_build_args_sbs(self):
        per_eye = ["-scale", "100x50^", "-gravity", "center", "-extent", "100x50"]
        args = build_stereo_imagemagick_args(SBS_LEFT_FIRST, per_eye)
        self.assertIsNotNone(args)
        self.assertIn("2x1@", args)
        self.assertIn("+append", args)
        self.assertIn("-delete", args)
        self.assertEqual(2, args.count("("))
        self.assertEqual(2, args.count(")"))

    def test_build_args_tb(self):
        per_eye = ["-scale", "100x50^"]
        args = build_stereo_imagemagick_args(TOP_BOTTOM, per_eye)
        self.assertIsNotNone(args)
        self.assertIn("1x2@", args)
        self.assertIn("-append", args)

    def test_build_args_mpo(self):
        per_eye = ["-scale", "100x50^"]
        args = build_stereo_imagemagick_args(MPO, per_eye)
        self.assertIsNotNone(args)
        self.assertIn("-clone", args)
        self.assertIn("0", args)
        self.assertIn("1", args)
        self.assertIn("+append", args)
        self.assertIn("-delete", args)
        self.assertIn("0-1", args)

    def test_build_args_non_stereo(self):
        args = build_stereo_imagemagick_args("anaglyph-red-cyan", ["-scale", "100x50^"])
        self.assertIsNone(args)

    def test_stereo_cmd_string_non_stereo(self):
        self.assertIsNone(stereo_cmd_string(None, ["-scale", "100x50^"]))

    def test_display_mode_zoom_non_stereo_matches_original(self):
        from variety.plugins.builtin.display_modes.ResizingDisplayModesPlugin import _zoom_fn
        from variety.Util import Util

        w, h = 256, 256
        normal = Image.new("RGB", (w, h), (100, 100, 100))
        normal_path = os.path.join(self.tmpdir, "zoom_normal.jpg")
        normal.save(normal_path)

        original = Util.get_primary_display_size
        Util.get_primary_display_size = staticmethod(lambda hidpi_scaled=False: (1920, 1080))
        try:
            data = _zoom_fn(normal_path)
            self.assertEqual("zoom", data.set_wallpaper_param)
            self.assertEqual("-scale 1920x1080^", data.imagemagick_cmd)
        finally:
            Util.get_primary_display_size = original

    def test_display_mode_zoom_stereo(self):
        from variety.plugins.builtin.display_modes.ResizingDisplayModesPlugin import _zoom_fn
        from variety.Util import Util

        w, h = 512, 256
        sbs = Image.new("RGB", (w * 2, h), (100, 100, 100))
        sbs_path = os.path.join(self.tmpdir, "zoom_sbs.jpg")
        sbs.save(sbs_path)
        Util.write_metadata(sbs_path, {"stereo": SBS_LEFT_FIRST})

        original = Util.get_primary_display_size
        Util.get_primary_display_size = staticmethod(lambda hidpi_scaled=False: (1920, 1080))
        try:
            data = _zoom_fn(sbs_path)
            self.assertEqual("zoom", data.set_wallpaper_param)
            self.assertIsNotNone(data.imagemagick_cmd)
            self.assertIn("2x1@", data.imagemagick_cmd)
            self.assertIn("+append", data.imagemagick_cmd)
        finally:
            Util.get_primary_display_size = original

    def test_display_mode_fill_with_black_stereo(self):
        from variety.plugins.builtin.display_modes.ResizingDisplayModesPlugin import (
            _fill_with_black_fn,
        )
        from variety.Util import Util

        w, h = 512, 256
        sbs = Image.new("RGB", (w * 2, h), (100, 100, 100))
        sbs_path = os.path.join(self.tmpdir, "black_sbs.jpg")
        sbs.save(sbs_path)
        Util.write_metadata(sbs_path, {"stereo": SBS_LEFT_FIRST})

        original = Util.get_primary_display_size
        Util.get_primary_display_size = staticmethod(lambda hidpi_scaled=False: (1920, 1080))
        try:
            data = _fill_with_black_fn(sbs_path)
            self.assertIsNotNone(data.imagemagick_cmd)
            self.assertIn("2x1@", data.imagemagick_cmd)
            self.assertIn("xc:black", data.imagemagick_cmd)
            self.assertIn("+append", data.imagemagick_cmd)
        finally:
            Util.get_primary_display_size = original

    def test_plugin_modes(self):
        from variety.plugins.builtin.display_modes.ResizingDisplayModesPlugin import (
            ResizingDisplayModesPlugin,
        )

        plugin = ResizingDisplayModesPlugin()
        modes = plugin.display_modes()
        ids = [m.id for m in modes]
        self.assertIn("zoom", ids)
        self.assertIn("fill-with-black", ids)
        self.assertIn("fill-with-blur", ids)
        self.assertIn("smart", ids)
        # No duplicate IDs (issue 10: no second plugin).
        self.assertEqual(len(ids), len(set(ids)))


@unittest.skipUnless(_have_imagemagick(), "ImageMagick not available")
class TestStereoPixelLevel(unittest.TestCase):
    """Run ImageMagick on generated stereo pairs and verify each output eye."""

    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="variety_stereo_pixel_")
        cls.magick = _magick_cmd()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def _run_im(self, args, output):
        cmd = [self.magick] + args + [output]
        result = subprocess.run(cmd, check=False, capture_output=True)
        self.assertEqual(0, result.returncode, f"IM failed: {result.stderr.decode()}")

    def _sample_pixel(self, path, x, y):
        im = Image.open(path)
        return im.getpixel((x, y))

    def _make_sbs(self, left_color, right_color, eye_w=100, eye_h=100):
        """Create a side-by-side image with known per-eye content."""
        img = Image.new("RGB", (eye_w * 2, eye_h))
        for x in range(eye_w):
            for y in range(eye_h):
                img.putpixel((x, y), left_color)
                img.putpixel((x + eye_w, y), right_color)
        path = os.path.join(self.tmpdir, f"sbs_{left_color[0]}_{right_color[2]}.png")
        img.save(path)
        return path

    def _make_tb(self, top_color, bottom_color, eye_w=100, eye_h=100):
        """Create a top-bottom image with known per-eye content."""
        img = Image.new("RGB", (eye_w, eye_h * 2))
        for x in range(eye_w):
            for y in range(eye_h):
                img.putpixel((x, y), top_color)
                img.putpixel((x, y + eye_h), bottom_color)
        path = os.path.join(self.tmpdir, f"tb_{top_color[0]}_{bottom_color[2]}.png")
        img.save(path)
        return path

    def test_sbs_zoom_eyes_in_right_position(self):
        """Zoom on an SBS image: left half of output must be the left eye."""
        src = self._make_sbs((255, 0, 0), (0, 0, 255))
        per_eye = ["-scale", "100x100^", "-gravity", "center", "-extent", "100x100"]
        args = build_stereo_imagemagick_args(SBS_LEFT_FIRST, per_eye)
        out = os.path.join(self.tmpdir, "sbs_zoom_out.png")
        self._run_im([src] + args, out)

        im = Image.open(out).convert("RGB")
        self.assertEqual((200, 100), im.size)
        left_px = im.getpixel((50, 50))
        right_px = im.getpixel((150, 50))
        self.assertGreater(left_px[0], 200, "Left half should be red")
        self.assertLess(left_px[2], 50, "Left half should not be blue")
        self.assertGreater(right_px[2], 200, "Right half should be blue")
        self.assertLess(right_px[0], 50, "Right half should not be red")

    def test_tb_zoom_eyes_in_right_position(self):
        """Zoom on a TB image: top half of output must be the top eye."""
        src = self._make_tb((255, 0, 0), (0, 0, 255))
        per_eye = ["-scale", "100x100^", "-gravity", "center", "-extent", "100x100"]
        args = build_stereo_imagemagick_args(TOP_BOTTOM, per_eye)
        out = os.path.join(self.tmpdir, "tb_zoom_out.png")
        self._run_im([src] + args, out)

        im = Image.open(out).convert("RGB")
        self.assertEqual((100, 200), im.size)
        top_px = im.getpixel((50, 50))
        bottom_px = im.getpixel((50, 150))
        self.assertGreater(top_px[0], 200, "Top half should be red")
        self.assertGreater(bottom_px[2], 200, "Bottom half should be blue")

    def test_sbs_zoom_non_square_eyes(self):
        """Zoom on an SBS image with non-square eyes: verify correct crop."""
        src = self._make_sbs((255, 0, 0), (0, 0, 255), eye_w=80, eye_h=60)
        per_eye = ["-scale", "100x100^", "-gravity", "center", "-extent", "100x100"]
        args = build_stereo_imagemagick_args(SBS_LEFT_FIRST, per_eye)
        out = os.path.join(self.tmpdir, "sbs_non_square_out.png")
        self._run_im([src] + args, out)

        im = Image.open(out).convert("RGB")
        self.assertEqual((200, 100), im.size)
        left_px = im.getpixel((50, 50))
        right_px = im.getpixel((150, 50))
        self.assertGreater(left_px[0], 200, "Left half should be red")
        self.assertGreater(right_px[2], 200, "Right half should be blue")

    def test_sbs_fill_with_black(self):
        """Fill-with-black on SBS: each eye fits within screen, padded with black."""
        src = self._make_sbs((255, 0, 0), (0, 0, 255), eye_w=80, eye_h=60)
        per_eye = [
            "-resize",
            "100x100",
            "-size",
            "100x100",
            "xc:black",
            "+swap",
            "-gravity",
            "center",
            "-composite",
        ]
        args = build_stereo_imagemagick_args(SBS_LEFT_FIRST, per_eye)
        out = os.path.join(self.tmpdir, "sbs_black_out.png")
        self._run_im([src] + args, out)

        im = Image.open(out).convert("RGB")
        self.assertEqual((200, 100), im.size)
        # Center of each half should have the eye color.
        left_center = im.getpixel((50, 50))
        right_center = im.getpixel((150, 50))
        self.assertGreater(left_center[0], 200, "Left center should be red")
        self.assertGreater(right_center[2], 200, "Right center should be blue")
        # Corners should be black (padding).
        self.assertEqual((0, 0, 0), im.getpixel((0, 0)), "Top-left should be black padding")
        self.assertEqual((0, 0, 0), im.getpixel((199, 99)), "Bottom-right should be black padding")

    def test_sbs_right_first_eye_order(self):
        """SBS right-first: left half of output must be the right eye (on the left in input)."""
        src = self._make_sbs((0, 0, 255), (255, 0, 0))
        per_eye = ["-scale", "100x100^", "-gravity", "center", "-extent", "100x100"]
        args = build_stereo_imagemagick_args(SBS_RIGHT_FIRST, per_eye)
        out = os.path.join(self.tmpdir, "sbs_right_first_out.png")
        self._run_im([src] + args, out)

        im = Image.open(out).convert("RGB")
        # Input has blue on left, red on right. Output repacks in input order.
        # Left half of output = input left half = blue.
        left_px = im.getpixel((50, 50))
        right_px = im.getpixel((150, 50))
        self.assertGreater(left_px[2], 200, "Left half should be blue (right eye, input left)")
        self.assertGreater(right_px[0], 200, "Right half should be red (left eye, input right)")

    def test_non_stereo_passthrough(self):
        """A non-stereo image processed with the zoom command should not be split."""
        normal = Image.new("RGB", (100, 100), (128, 128, 128))
        src = os.path.join(self.tmpdir, "normal.png")
        normal.save(src)
        out = os.path.join(self.tmpdir, "normal_out.png")
        cmd = [self.magick, src, "-scale", "100x100^", out]
        result = subprocess.run(cmd, check=False, capture_output=True)
        self.assertEqual(0, result.returncode)
        im = Image.open(out).convert("RGB")
        self.assertEqual((100, 100), im.size)
        self.assertGreater(im.getpixel((50, 50))[0], 100, "Should be grey")


if __name__ == "__main__":
    unittest.main()
