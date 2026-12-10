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

import io
import os
import shlex
import shutil
import struct
import subprocess
import tempfile
import unittest

from PIL import Image

from variety.Stereo import (
    ANAGLYPH_RED_CYAN,
    MPO,
    MPO_FRAME2_PREFIX,
    SBS_LEFT_FIRST,
    SBS_RIGHT_FIRST,
    TOP_BOTTOM,
    _jpeg_segments,
    build_stereo_imagemagick_args,
    cleanup_mpo_temp,
    extract_mpo_second_frame,
    finish_stereo_command,
    has_side_by_side_mark,
    is_stereo_packed,
    mark_side_by_side,
    mpo_second_frame_bytes,
    needs_per_eye_processing,
    stereo_cmd_string,
)

# A two-picture MPO as a 3D camera writes it (CIPA DC-007): the first JPEG carries
# an APP2 "MPF" segment with the MP Index IFD, the second JPEG is appended; both
# are Multi-frame Disparity images, numbered from the leftmost viewpoint.
MP_TYPE_DISPARITY = 0x020002
ATTR_REPRESENTATIVE = 0x20000000


def _split_jpeg_header(data):
    i = 2
    while i + 4 <= len(data) and data[i] == 0xFF and data[i + 1] in (0xE0, 0xE1):
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return i


def _ifd(entries, next_off=0):
    b = struct.pack("<H", len(entries))
    for tag, typ, cnt, val in entries:
        b += struct.pack("<HHI", tag, typ, cnt) + val
    return b + struct.pack("<I", next_off)


def _app2(body):
    return b"\xff\xe2" + struct.pack(">H", len(body) + 6) + b"MPF\x00" + body


def _mpf_index_segment(sizes, offsets, attrs):
    n = len(sizes)
    ifd_len = 2 + 3 * 12 + 4
    attr_at = 8 + ifd_len
    entry_at = attr_at + ifd_len
    index = _ifd([(0xB000, 7, 4, b"0100"), (0xB001, 4, 1, struct.pack("<I", n)),
                  (0xB002, 7, 16 * n, struct.pack("<I", entry_at))], next_off=attr_at)
    attr = _ifd([(0xB000, 7, 4, b"0100"), (0xB101, 4, 1, struct.pack("<I", 1)),
                 (0xB204, 4, 1, struct.pack("<I", 1))])
    entries = b"".join(struct.pack("<IIIHH", a, sz, o, 0, 0) for a, sz, o in zip(attrs, sizes, offsets))
    return _app2(b"II" + struct.pack("<HI", 0x2A, 8) + index + attr + entries)


def _mpf_attr_segment(individual_num):
    attr = _ifd([(0xB000, 7, 4, b"0100"), (0xB101, 4, 1, struct.pack("<I", individual_num)),
                 (0xB204, 4, 1, struct.pack("<I", 1))])
    return _app2(b"II" + struct.pack("<HI", 0x2A, 8) + attr)


def build_mpo(left_bytes, right_bytes):
    ins2 = _split_jpeg_header(right_bytes)
    right = right_bytes[:ins2] + _mpf_attr_segment(2) + right_bytes[ins2:]
    ins = _split_jpeg_header(left_bytes)
    seg_len = len(_mpf_index_segment([0, 0], [0, 0], [0, 0]))
    tiff_at = ins + 2 + 2 + 4
    size1 = len(left_bytes) + seg_len
    seg = _mpf_index_segment([size1, len(right)], [0, size1 - tiff_at],
                             [ATTR_REPRESENTATIVE | MP_TYPE_DISPARITY, MP_TYPE_DISPARITY])
    return left_bytes[:ins] + seg + left_bytes[ins:] + right


def _encode_jpeg(img, quality=95):
    b = io.BytesIO()
    img.convert("RGB").save(b, format="JPEG", quality=quality)
    return b.getvalue()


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
        self.assertFalse(is_stereo_packed(ANAGLYPH_RED_CYAN))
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
        args = build_stereo_imagemagick_args(ANAGLYPH_RED_CYAN, ["-scale", "100x50^"])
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
            self.assertEqual("-scale 1920x1080^", data.imagemagick_cmd.strip())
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

        # The output is left view first whatever the input's order: for the
        # right-first pack (eye1 then eye0) the tiles must change places.
        out_eye0 = im.crop((0, 0, half, oh))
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

    # --- MPO with two real pictures ---

    def _make_mpo(self, seed0, seed1, name):
        """A CIPA DC-007 MPO built from two different JPEGs, and those JPEGs,
        the independent references for each eye."""
        jpeg0 = _encode_jpeg(_make_gradient_eye(100, 100, seed0))
        jpeg1 = _encode_jpeg(_make_gradient_eye(100, 100, seed1))
        mpo_path = os.path.join(self.tmpdir, name)
        with open(mpo_path, "wb") as f:
            f.write(build_mpo(jpeg0, jpeg1))
        jpeg0_path = os.path.join(self.tmpdir, name + ".0.jpg")
        jpeg1_path = os.path.join(self.tmpdir, name + ".1.jpg")
        with open(jpeg0_path, "wb") as f:
            f.write(jpeg0)
        with open(jpeg1_path, "wb") as f:
            f.write(jpeg1)
        return mpo_path, jpeg0_path, jpeg1_path, jpeg1

    def test_mpo_second_frame_bytes_exact(self):
        """The second picture is cut out as stored (its MP attribute segment included),
        so its pixels are exactly the source JPEG's: no recompression."""
        mpo_path, _jpeg0, _jpeg1, jpeg1 = self._make_mpo(20, 21, "exact.mpo")
        with open(mpo_path, "rb") as f:
            data = f.read()
        second = mpo_second_frame_bytes(data)
        self.assertIsNotNone(second)
        self.assertTrue(second.startswith(b"\xff\xd8"))
        tail = jpeg1[_split_jpeg_header(jpeg1):]
        self.assertTrue(second.endswith(tail), "the entropy-coded data is the source's own")
        self.assertEqual(0.0, _mean_abs_diff(Image.open(io.BytesIO(second)).convert("RGB"),
                                             Image.open(io.BytesIO(jpeg1)).convert("RGB")))
        frame2 = extract_mpo_second_frame(mpo_path)
        self.assertIsNotNone(frame2)
        try:
            with open(frame2, "rb") as f:
                self.assertEqual(second, f.read())
        finally:
            cleanup_mpo_temp([frame2])

    def test_mpo_through_zoom_fn(self):
        """An MPO through the real zoom mode: eye 0 is the first picture, eye 1 the
        second, each compared with the per-eye command run on its source JPEG.
        Returning the first picture for both eyes fails this."""
        from variety.plugins.builtin.display_modes.ResizingDisplayModesPlugin import _zoom_fn
        from variety.Util import Util

        mpo_path, jpeg0_path, jpeg1_path, _ = self._make_mpo(10, 11, "zoom.mpo")
        per_eye = ["-scale", f"{self.SCREEN_W}x{self.SCREEN_H}^",
                   "-gravity", "center", "-extent", f"{self.SCREEN_W}x{self.SCREEN_H}"]
        original = Util.get_primary_display_size
        Util.get_primary_display_size = staticmethod(
            lambda hidpi_scaled=False: (self.SCREEN_W, self.SCREEN_H))
        try:
            data = _zoom_fn(mpo_path)
        finally:
            Util.get_primary_display_size = original
        self.assertEqual("zoom", data.set_wallpaper_param)
        self.assertIsNotNone(data.imagemagick_cmd)
        out = os.path.join(self.tmpdir, "mpo_zoom_out.png")
        cmd = [self.magick, mpo_path] + shlex.split(data.imagemagick_cmd) + [out]
        frame2 = [a for a in cmd if MPO_FRAME2_PREFIX in a]
        self.assertEqual(1, len(frame2), "the second picture is a second input")
        result = subprocess.run(cmd, check=False, capture_output=True)
        self.assertEqual(0, result.returncode, result.stderr.decode())
        finish_stereo_command(cmd, mpo_path, out)
        self.assertFalse(os.path.exists(frame2[0]), "the temp picture is removed")

        im = Image.open(out).convert("RGB")
        ow, oh = im.size
        half = ow // 2
        ref0 = self._ref_eye(jpeg0_path, per_eye, "mpo_zoom_e0")
        ref1 = self._ref_eye(jpeg1_path, per_eye, "mpo_zoom_e1")
        d0 = _mean_abs_diff(im.crop((0, 0, half, oh)), ref0)
        d1 = _mean_abs_diff(im.crop((half, 0, ow, oh)), ref1)
        self.assertLess(d0, 1.0, f"mpo: eye 0 mismatch (mean diff {d0:.2f})")
        self.assertLess(d1, 1.0, f"mpo: eye 1 mismatch (mean diff {d1:.2f})")

        # The same through Variety's JPEG output: the repacked file says what it is.
        jpg = os.path.join(self.tmpdir, "mpo_zoom_out.jpg")
        Util.get_primary_display_size = staticmethod(
            lambda hidpi_scaled=False: (self.SCREEN_W, self.SCREEN_H))
        try:
            data = _zoom_fn(mpo_path)
        finally:
            Util.get_primary_display_size = original
        cmd = [self.magick, mpo_path] + shlex.split(data.imagemagick_cmd) + [jpg]
        self.assertEqual(0, subprocess.run(cmd, check=False, capture_output=True).returncode)
        finish_stereo_command(cmd, mpo_path, jpg)
        self.assertTrue(has_side_by_side_mark(jpg), "the output carries the JPS descriptor")
        self.assertEqual([], [a for a in cmd if MPO_FRAME2_PREFIX in a and os.path.exists(a)])

    def test_mpo_single_picture_returns_none(self):
        """A plain JPEG named .mpo holds one picture: no second eye, no guess."""
        mpo_path = os.path.join(self.tmpdir, "single.mpo")
        with open(mpo_path, "wb") as f:
            f.write(_encode_jpeg(_make_gradient_eye(100, 100, 30)))
        self.assertIsNone(extract_mpo_second_frame(mpo_path))

    def test_mpo_temp_file_is_cleaned(self):
        mpo_path, _, _, _ = self._make_mpo(40, 41, "clean.mpo")
        frame2 = extract_mpo_second_frame(mpo_path)
        self.assertTrue(os.path.exists(frame2))
        cleanup_mpo_temp([self.magick, mpo_path, frame2, "-delete", "0-1", "out.jpg"])
        self.assertFalse(os.path.exists(frame2))

    # --- the repacked output carries its layout ---

    def test_mark_side_by_side(self):
        """The repacked wallpaper gets the JPS descriptor (side by side, left first,
        full size) after the JFIF segment, decodes as before and reads back as a pair."""
        from variety.Stereo import get_stereo_layout
        from variety.Util import Util

        out = os.path.join(self.tmpdir, "marked.jpg")
        pair = Image.new("RGB", (self.EYE_W * 2, self.EYE_H))
        pair.paste(self.eye0, (0, 0))
        pair.paste(self.eye1, (self.EYE_W, 0))
        pair.save(out, "JPEG", quality=95)
        before = Image.open(out).convert("RGB")
        self.assertFalse(has_side_by_side_mark(out))
        self.assertTrue(mark_side_by_side(out))
        self.assertTrue(has_side_by_side_mark(out))
        with open(out, "rb") as f:
            data = f.read()
        # after the JFIF and Exif segments: since the layout is written into the picture's XMP (an APP1 segment
        # Exiv2 places after JFIF), the descriptor is the first segment after APP0 and APP1
        markers = [m for m, _o, _l in _jpeg_segments(data)]
        self.assertEqual(0xE0, markers[0])
        self.assertEqual(0xE3, next(m for m in markers if m not in (0xE0, 0xE1)))
        self.assertEqual(0, _mean_abs_diff(before, Image.open(out).convert("RGB")))
        self.assertEqual(SBS_LEFT_FIRST, get_stereo_layout(out))
        self.assertTrue(mark_side_by_side(out), "marking twice adds nothing")
        self.assertEqual(1, data.count(b"_JPSJPS_"))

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
