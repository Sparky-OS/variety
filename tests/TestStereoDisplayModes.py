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
    extract_mpo_second_frame,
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


def _make_gradient_eye(width, height, seed):
    """Create a gradient eye with distinct, non-uniform content at every pixel.

    A shifted crop of this image is measurably different from the correct crop.
    """
    img = Image.new("RGB", (width, height))
    px = img.load()
    for x in range(width):
        for y in range(height):
            r = (x * 255 // max(width - 1, 1)) & 0xFF
            g = (y * 255 // max(height - 1, 1)) & 0xFF
            b = ((x * 13 + y * 7 + seed * 41) % 256)
            px[x, y] = (r, g, b)
    return img


def _mean_abs_diff(a, b):
    """Mean absolute difference across all channels of two same-sized RGB images."""
    if a.size != b.size:
        return 999.0
    ap = a.tobytes()
    bp = b.tobytes()
    n = len(ap)
    if n == 0:
        return 0.0
    total = sum(abs(ap[i] - bp[i]) for i in range(n))
    return total / n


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
        self.assertIn("+gravity", args)

    def test_build_args_tb(self):
        per_eye = ["-scale", "100x50^"]
        args = build_stereo_imagemagick_args(TOP_BOTTOM, per_eye)
        self.assertIsNotNone(args)
        self.assertIn("1x2@", args)
        self.assertIn("-append", args)
        self.assertIn("+gravity", args)

    def test_build_args_mpo(self):
        per_eye = ["-scale", "100x50^"]
        args = build_stereo_imagemagick_args(MPO, per_eye)
        self.assertIsNotNone(args)
        self.assertIn("-clone", args)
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

        normal = Image.new("RGB", (256, 256), (100, 100, 100))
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

        sbs = Image.new("RGB", (512, 256), (100, 100, 100))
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
            self.assertIn("+gravity", data.imagemagick_cmd)
        finally:
            Util.get_primary_display_size = original

    def test_display_mode_black_stereo(self):
        from variety.plugins.builtin.display_modes.ResizingDisplayModesPlugin import (
            _fill_with_black_fn,
        )
        from variety.Util import Util

        sbs = Image.new("RGB", (512, 256), (100, 100, 100))
        sbs_path = os.path.join(self.tmpdir, "black_sbs.jpg")
        sbs.save(sbs_path)
        Util.write_metadata(sbs_path, {"stereo": SBS_LEFT_FIRST})

        original = Util.get_primary_display_size
        Util.get_primary_display_size = staticmethod(lambda hidpi_scaled=False: (1920, 1080))
        try:
            data = _fill_with_black_fn(sbs_path)
            self.assertEqual("zoom", data.set_wallpaper_param)
            self.assertIsNotNone(data.imagemagick_cmd)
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
        self.assertEqual(len(ids), len(set(ids)))


@unittest.skipUnless(_have_imagemagick(), "ImageMagick not available")
class TestStereoPixelLevel(unittest.TestCase):
    """Run ImageMagick on generated stereo pairs with textured eyes and verify
    each output eye matches the same per-eye command applied to that eye alone.

    Solid-colour eyes cannot catch a shifted crop; gradient eyes can.
    """

    EYE_W = 120
    EYE_H = 80
    SCREEN_W = 80
    SCREEN_H = 80

    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="variety_stereo_pixel_")
        cls.magick = _magick_cmd()
        cls._make_eyes_and_packs()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    @classmethod
    def _make_eyes_and_packs(cls):
        cls.eye0 = _make_gradient_eye(cls.EYE_W, cls.EYE_H, 0)
        cls.eye1 = _make_gradient_eye(cls.EYE_W, cls.EYE_H, 1)
        cls.eye0_path = os.path.join(cls.tmpdir, "eye0.png")
        cls.eye1_path = os.path.join(cls.tmpdir, "eye1.png")
        cls.eye0.save(cls.eye0_path)
        cls.eye1.save(cls.eye1_path)

        sbs = Image.new("RGB", (cls.EYE_W * 2, cls.EYE_H))
        sbs.paste(cls.eye0, (0, 0))
        sbs.paste(cls.eye1, (cls.EYE_W, 0))
        cls.sbs_path = os.path.join(cls.tmpdir, "sbs_pack.png")
        sbs.save(cls.sbs_path)

        sbs_rf = Image.new("RGB", (cls.EYE_W * 2, cls.EYE_H))
        sbs_rf.paste(cls.eye1, (0, 0))
        sbs_rf.paste(cls.eye0, (cls.EYE_W, 0))
        cls.sbs_rf_path = os.path.join(cls.tmpdir, "sbs_rf_pack.png")
        sbs_rf.save(cls.sbs_rf_path)

        tb = Image.new("RGB", (cls.EYE_W, cls.EYE_H * 2))
        tb.paste(cls.eye0, (0, 0))
        tb.paste(cls.eye1, (0, cls.EYE_H))
        cls.tb_path = os.path.join(cls.tmpdir, "tb_pack.png")
        tb.save(cls.tb_path)

    def _run_im(self, args, output):
        cmd = [self.magick] + args + [output]
        result = subprocess.run(cmd, check=False, capture_output=True)
        self.assertEqual(0, result.returncode, f"IM failed: {result.stderr.decode()}")

    def _ref_eye(self, eye_path, per_eye_args, tag):
        """Run per_eye_args on a single eye and return the PIL image."""
        out = os.path.join(self.tmpdir, f"ref_{tag}.png")
        self._run_im([eye_path] + per_eye_args, out)
        return Image.open(out).convert("RGB")

    def _check_sbs_output(self, pack_path, layout, per_eye_args, tag):
        """Run stereo cmd on an SBS pack, extract each output eye, compare with ref."""
        args = build_stereo_imagemagick_args(layout, per_eye_args)
        out = os.path.join(self.tmpdir, f"{tag}_stereo.png")
        self._run_im([pack_path] + args, out)

        im = Image.open(out).convert("RGB")
        ow, oh = im.size
        half = ow // 2

        ref0 = self._ref_eye(self.eye0_path, per_eye_args, f"{tag}_e0")
        ref1 = self._ref_eye(self.eye1_path, per_eye_args, f"{tag}_e1")

        out_eye0 = im.crop((0, 0, half, oh))
        if layout == SBS_RIGHT_FIRST:
            ref0, ref1 = ref1, ref0

        out_eye1 = im.crop((half, 0, ow, oh))

        d0 = _mean_abs_diff(out_eye0, ref0)
        d1 = _mean_abs_diff(out_eye1, ref1)
        self.assertLess(d0, 1.0, f"{tag}: eye 0 mismatch (mean diff {d0:.2f})")
        self.assertLess(d1, 1.0, f"{tag}: eye 1 mismatch (mean diff {d1:.2f})")

    def _check_tb_output(self, pack_path, per_eye_args, tag):
        """Run stereo cmd on a TB pack, extract each output eye, compare with ref."""
        args = build_stereo_imagemagick_args(TOP_BOTTOM, per_eye_args)
        out = os.path.join(self.tmpdir, f"{tag}_stereo.png")
        self._run_im([pack_path] + args, out)

        im = Image.open(out).convert("RGB")
        ow, oh = im.size
        half = oh // 2

        ref0 = self._ref_eye(self.eye0_path, per_eye_args, f"{tag}_e0")
        ref1 = self._ref_eye(self.eye1_path, per_eye_args, f"{tag}_e1")

        out_eye0 = im.crop((0, 0, ow, half))
        out_eye1 = im.crop((0, half, ow, oh))

        d0 = _mean_abs_diff(out_eye0, ref0)
        d1 = _mean_abs_diff(out_eye1, ref1)
        self.assertLess(d0, 1.0, f"{tag}: eye 0 mismatch (mean diff {d0:.2f})")
        self.assertLess(d1, 1.0, f"{tag}: eye 1 mismatch (mean diff {d1:.2f})")

    # --- zoom mode ---

    def test_sbs_zoom_textured(self):
        per_eye = ["-scale", f"{self.SCREEN_W}x{self.SCREEN_H}^",
                   "-gravity", "center", "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}"]
        self._check_sbs_output(self.sbs_path, SBS_LEFT_FIRST, per_eye, "sbs_zoom")

    def test_sbs_rf_zoom_textured(self):
        per_eye = ["-scale", f"{self.SCREEN_W}x{self.SCREEN_H}^",
                   "-gravity", "center", "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}"]
        self._check_sbs_output(self.sbs_rf_path, SBS_RIGHT_FIRST, per_eye, "sbs_rf_zoom")

    def test_tb_zoom_textured(self):
        per_eye = ["-scale", f"{self.SCREEN_W}x{self.SCREEN_H}^",
                   "-gravity", "center", "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}"]
        self._check_tb_output(self.tb_path, per_eye, "tb_zoom")

    # --- fill-with-black mode ---

    def test_sbs_black_textured(self):
        per_eye = ["-resize", f"{self.SCREEN_W}x{self.SCREEN_H}",
                   "-size", f"{self.SCREEN_W}x{self.SCREEN_H}", "xc:black",
                   "+swap", "-gravity", "center", "-composite"]
        self._check_sbs_output(self.sbs_path, SBS_LEFT_FIRST, per_eye, "sbs_black")

    def test_tb_black_textured(self):
        per_eye = ["-resize", f"{self.SCREEN_W}x{self.SCREEN_H}",
                   "-size", f"{self.SCREEN_W}x{self.SCREEN_H}", "xc:black",
                   "+swap", "-gravity", "center", "-composite"]
        self._check_tb_output(self.tb_path, per_eye, "tb_black")

    # --- fill-with-blur mode ---

    def test_sbs_blur_textured(self):
        per_eye = ["-write", "mpr:src", "+delete",
                   "(", "mpr:src", "-resize", f"{self.SCREEN_W}x{self.SCREEN_H}^",
                   "-gravity", "center", "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}",
                   "-scale", "10%", "-blur", "0x3", "-resize", "1000%", ")",
                   "(", "mpr:src", "-resize", f"{self.SCREEN_W}x{self.SCREEN_H}",
                   "-background", "none", "-gravity", "center",
                   "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}", ")",
                   "-composite"]
        self._check_sbs_output(self.sbs_path, SBS_LEFT_FIRST, per_eye, "sbs_blur")

    def test_tb_blur_textured(self):
        per_eye = ["-write", "mpr:src", "+delete",
                   "(", "mpr:src", "-resize", f"{self.SCREEN_W}x{self.SCREEN_H}^",
                   "-gravity", "center", "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}",
                   "-scale", "10%", "-blur", "0x3", "-resize", "1000%", ")",
                   "(", "mpr:src", "-resize", f"{self.SCREEN_W}x{self.SCREEN_H}",
                   "-background", "none", "-gravity", "center",
                   "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}", ")",
                   "-composite"]
        self._check_tb_output(self.tb_path, per_eye, "tb_blur")

    # --- non-square eyes ---

    def test_sbs_zoom_nonsquare_textured(self):
        eye0 = _make_gradient_eye(90, 70, 2)
        eye1 = _make_gradient_eye(90, 70, 3)
        pack = Image.new("RGB", (180, 70))
        pack.paste(eye0, (0, 0))
        pack.paste(eye1, (90, 0))
        pack_path = os.path.join(self.tmpdir, "sbs_nonsq.png")
        pack.save(pack_path)
        eye0_path = os.path.join(self.tmpdir, "eye0_nonsq.png")
        eye1_path = os.path.join(self.tmpdir, "eye1_nonsq.png")
        eye0.save(eye0_path)
        eye1.save(eye1_path)

        per_eye = ["-scale", f"{self.SCREEN_W}x{self.SCREEN_H}^",
                   "-gravity", "center", "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}"]
        args = build_stereo_imagemagick_args(SBS_LEFT_FIRST, per_eye)
        out = os.path.join(self.tmpdir, "nonsq_stereo.png")
        self._run_im([pack_path] + args, out)

        im = Image.open(out).convert("RGB")
        ow, oh = im.size
        half = ow // 2

        ref0 = Image.open(os.path.join(self.tmpdir, "ref_nonsq_e0.png")) if os.path.exists(
            os.path.join(self.tmpdir, "ref_nonsq_e0.png")) else None
        self._run_im([eye0_path] + per_eye, os.path.join(self.tmpdir, "ref_nonsq_e0.png"))
        self._run_im([eye1_path] + per_eye, os.path.join(self.tmpdir, "ref_nonsq_e1.png"))
        ref0 = Image.open(os.path.join(self.tmpdir, "ref_nonsq_e0.png")).convert("RGB")
        ref1 = Image.open(os.path.join(self.tmpdir, "ref_nonsq_e1.png")).convert("RGB")

        d0 = _mean_abs_diff(im.crop((0, 0, half, oh)), ref0)
        d1 = _mean_abs_diff(im.crop((half, 0, ow, oh)), ref1)
        self.assertLess(d0, 1.0, f"nonsq: eye 0 mismatch (mean diff {d0:.2f})")
        self.assertLess(d1, 1.0, f"nonsq: eye 1 mismatch (mean diff {d1:.2f})")

    # --- real mode functions through DisplayModeData ---

    def test_zoom_fn_sbs_textured(self):
        from variety.plugins.builtin.display_modes.ResizingDisplayModesPlugin import _zoom_fn
        from variety.Util import Util

        Util.write_metadata(self.sbs_path, {"stereo": SBS_LEFT_FIRST})
        original = Util.get_primary_display_size
        Util.get_primary_display_size = staticmethod(
            lambda hidpi_scaled=False: (self.SCREEN_W, self.SCREEN_H))
        try:
            data = _zoom_fn(self.sbs_path)
            self.assertIsNotNone(data.imagemagick_cmd)
            import shlex
            out = os.path.join(self.tmpdir, "zoomfn_out.png")
            cmd = [self.magick, self.sbs_path] + shlex.split(data.imagemagick_cmd) + [out]
            result = subprocess.run(cmd, check=False, capture_output=True)
            self.assertEqual(0, result.returncode, result.stderr.decode())

            im = Image.open(out).convert("RGB")
            ow, oh = im.size
            half = ow // 2
            per_eye = ["-scale", f"{self.SCREEN_W}x{self.SCREEN_H}^",
                       "-gravity", "center", "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}"]
            ref0 = self._ref_eye(self.eye0_path, per_eye, "zoomfn_e0")
            ref1 = self._ref_eye(self.eye1_path, per_eye, "zoomfn_e1")
            d0 = _mean_abs_diff(im.crop((0, 0, half, oh)), ref0)
            d1 = _mean_abs_diff(im.crop((half, 0, ow, oh)), ref1)
            self.assertLess(d0, 1.0, f"zoom_fn: eye 0 mismatch (mean diff {d0:.2f})")
            self.assertLess(d1, 1.0, f"zoom_fn: eye 1 mismatch (mean diff {d1:.2f})")
        finally:
            Util.get_primary_display_size = original

    def test_black_fn_sbs_textured(self):
        from variety.plugins.builtin.display_modes.ResizingDisplayModesPlugin import (
            _fill_with_black_fn,
        )
        from variety.Util import Util

        Util.write_metadata(self.sbs_path, {"stereo": SBS_LEFT_FIRST})
        original = Util.get_primary_display_size
        Util.get_primary_display_size = staticmethod(
            lambda hidpi_scaled=False: (self.SCREEN_W, self.SCREEN_H))
        try:
            data = _fill_with_black_fn(self.sbs_path)
            self.assertIsNotNone(data.imagemagick_cmd)
            import shlex
            out = os.path.join(self.tmpdir, "blackfn_out.png")
            cmd = [self.magick, self.sbs_path] + shlex.split(data.imagemagick_cmd) + [out]
            result = subprocess.run(cmd, check=False, capture_output=True)
            self.assertEqual(0, result.returncode, result.stderr.decode())

            im = Image.open(out).convert("RGB")
            ow, oh = im.size
            half = ow // 2
            per_eye = ["-resize", f"{self.SCREEN_W}x{self.SCREEN_H}",
                       "-size", f"{self.SCREEN_W}x{self.SCREEN_H}", "xc:black",
                       "+swap", "-gravity", "center", "-composite"]
            ref0 = self._ref_eye(self.eye0_path, per_eye, "blackfn_e0")
            ref1 = self._ref_eye(self.eye1_path, per_eye, "blackfn_e1")
            d0 = _mean_abs_diff(im.crop((0, 0, half, oh)), ref0)
            d1 = _mean_abs_diff(im.crop((half, 0, ow, oh)), ref1)
            self.assertLess(d0, 1.0, f"black_fn: eye 0 mismatch (mean diff {d0:.2f})")
            self.assertLess(d1, 1.0, f"black_fn: eye 1 mismatch (mean diff {d1:.2f})")
        finally:
            Util.get_primary_display_size = original

    def test_blur_fn_sbs_textured(self):
        from variety.plugins.builtin.display_modes.ResizingDisplayModesPlugin import (
            _fill_with_blur_fn,
        )
        from variety.Util import Util

        Util.write_metadata(self.sbs_path, {"stereo": SBS_LEFT_FIRST})
        original = Util.get_primary_display_size
        Util.get_primary_display_size = staticmethod(
            lambda hidpi_scaled=False: (self.SCREEN_W, self.SCREEN_H))
        try:
            data = _fill_with_blur_fn(self.sbs_path)
            self.assertIsNotNone(data.imagemagick_cmd)
            import shlex
            out = os.path.join(self.tmpdir, "blurfn_out.png")
            cmd = [self.magick, self.sbs_path] + shlex.split(data.imagemagick_cmd) + [out]
            result = subprocess.run(cmd, check=False, capture_output=True)
            self.assertEqual(0, result.returncode, result.stderr.decode())

            im = Image.open(out).convert("RGB")
            ow, oh = im.size
            half = ow // 2
            per_eye = ["-write", "mpr:src", "+delete",
                       "(", "mpr:src", "-resize", f"{self.SCREEN_W}x{self.SCREEN_H}^",
                       "-gravity", "center", "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}",
                       "-scale", "10%", "-blur", "0x3", "-resize", "1000%", ")",
                       "(", "mpr:src", "-resize", f"{self.SCREEN_W}x{self.SCREEN_H}",
                       "-background", "none", "-gravity", "center",
                       "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}", ")",
                       "-composite"]
            ref0 = self._ref_eye(self.eye0_path, per_eye, "blurfn_e0")
            ref1 = self._ref_eye(self.eye1_path, per_eye, "blurfn_e1")
            d0 = _mean_abs_diff(im.crop((0, 0, half, oh)), ref0)
            d1 = _mean_abs_diff(im.crop((half, 0, ow, oh)), ref1)
            self.assertLess(d0, 1.0, f"blur_fn: eye 0 mismatch (mean diff {d0:.2f})")
            self.assertLess(d1, 1.0, f"blur_fn: eye 1 mismatch (mean diff {d1:.2f})")
        finally:
            Util.get_primary_display_size = original

    # --- filter command through VarietyWindow ---

    def test_filter_cmd_sbs_textured(self):
        from variety.VarietyWindow import VarietyWindow
        from variety.Util import Util

        Util.write_metadata(self.sbs_path, {"stereo": SBS_LEFT_FIRST})
        original = Util.get_primary_display_size
        Util.get_primary_display_size = staticmethod(
            lambda hidpi_scaled=False: (self.SCREEN_W, self.SCREEN_H))
        try:
            fake = type("Fake", (), {
                "filters": ["-charcoal 2"],
                "get_magick_cmd": lambda self: _magick_cmd(),
            })()
            target = os.path.join(self.tmpdir, "filter_out.png")
            args = VarietyWindow.build_imagemagick_filter_cmd(fake, self.sbs_path, target)
            self.assertIsNotNone(args)
            result = subprocess.run(args, check=False, capture_output=True)
            self.assertEqual(0, result.returncode, result.stderr.decode())

            im = Image.open(target).convert("RGB")
            ow, oh = im.size
            half = ow // 2
            per_eye = ["-scale", f"{self.SCREEN_W}x{self.SCREEN_H}^",
                       "-charcoal", "2",
                       "-gravity", "center", "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}"]
            ref0 = self._ref_eye(self.eye0_path, per_eye, "filter_e0")
            ref1 = self._ref_eye(self.eye1_path, per_eye, "filter_e1")
            d0 = _mean_abs_diff(im.crop((0, 0, half, oh)), ref0)
            d1 = _mean_abs_diff(im.crop((half, 0, ow, oh)), ref1)
            self.assertLess(d0, 1.0, f"filter: eye 0 mismatch (mean diff {d0:.2f})")
            self.assertLess(d1, 1.0, f"filter: eye 1 mismatch (mean diff {d1:.2f})")
        finally:
            Util.get_primary_display_size = original

    # --- MPO with real two frames ---

    def test_mpo_two_frames(self):
        """A real two-frame MPO: both frames must be processed and packed."""
        frame0 = _make_gradient_eye(100, 100, 10)
        frame1 = _make_gradient_eye(100, 100, 11)
        mpo_path = os.path.join(self.tmpdir, "test.mpo")
        try:
            frame0.save(mpo_path, format="MPO", save_all=True, append_images=[frame1])
        except Exception:
            self.skipTest("Pillow cannot save MPO format")

        im = Image.open(mpo_path)
        n = getattr(im, "n_frames", 1)
        if n < 2:
            self.skipTest("Pillow does not see two frames in the MPO")

        frame2_path = extract_mpo_second_frame(mpo_path)
        self.assertIsNotNone(frame2_path, "extract_mpo_second_frame must find the second frame")

        per_eye = ["-scale", "80x80^", "-gravity", "center", "-extent", "80x80"]
        args = build_stereo_imagemagick_args(MPO, per_eye)
        out = os.path.join(self.tmpdir, "mpo_out.png")
        cmd = [self.magick, mpo_path, frame2_path] + args + [out]
        result = subprocess.run(cmd, check=False, capture_output=True)
        self.assertEqual(0, result.returncode, result.stderr.decode())

        im = Image.open(out).convert("RGB")
        self.assertEqual((160, 80), im.size)
        ref0 = self._ref_eye(mpo_path, per_eye, "mpo_e0")
        ref1 = self._ref_eye(frame2_path, per_eye, "mpo_e1")

        d0 = _mean_abs_diff(im.crop((0, 0, 80, 80)), ref0)
        d1 = _mean_abs_diff(im.crop((80, 0, 160, 80)), ref1)
        self.assertLess(d0, 1.0, f"mpo: eye 0 mismatch (mean diff {d0:.2f})")
        self.assertLess(d1, 1.0, f"mpo: eye 1 mismatch (mean diff {d1:.2f})")

    def test_mpo_single_frame_returns_none(self):
        """A single-frame MPO must not silently lose the right eye."""
        frame0 = _make_gradient_eye(100, 100, 20)
        mpo_path = os.path.join(self.tmpdir, "single.mpo")
        frame0.save(mpo_path, format="MPO")
        result = extract_mpo_second_frame(mpo_path)
        self.assertIsNone(result)

    # --- non-stereo passthrough ---

    def test_non_stereo_passthrough(self):
        normal = Image.new("RGB", (100, 100), (128, 128, 128))
        src = os.path.join(self.tmpdir, "normal.png")
        normal.save(src)
        out = os.path.join(self.tmpdir, "normal_out.png")
        cmd = [self.magick, src, "-scale", "100x100^", out]
        result = subprocess.run(cmd, check=False, capture_output=True)
        self.assertEqual(0, result.returncode)
        im = Image.open(out).convert("RGB")
        self.assertEqual((100, 100), im.size)


if __name__ == "__main__":
    unittest.main()
