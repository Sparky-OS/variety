#!/usr/bin/python3
# -*- Mode: Python; coding: utf-8; indent-tabs-mode: nil; tab-width: 4 -*-
### BEGIN LICENSE
# Copyright (c) 2026, Daniel Ramos <Capitain_Jack@yahoo.com>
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

# The rule by wallpaper type (rows 677 and 676): a pair only to a type that shows pairs, one picture per package, the
# left view of a pair with no flat copy; and the file's own mark deciding a pair's eye order.

import os
import shutil
import struct
import tempfile
import unittest
import zlib

from PIL import Image

from variety.Stereo import (
    SBS_LEFT_FIRST,
    SBS_RIGHT_FIRST,
    TOP_BOTTOM,
    TOP_BOTTOM_RIGHT_FIRST,
    JPS_DESCRIPTOR,
    get_stereo_layout,
    save_left_view,
)
from variety.VarietyWindow import VarietyWindow

RED, GREEN = (255, 0, 0), (0, 255, 0)


def pair_png(path, left_first, ster=None):
    """A 400x100 side-by-side pair: the left view red, the right view green, in the order asked; with an sTER chunk of
    the mode given (0 cross-fuse, 1 diverging-fuse) right after IHDR."""
    im = Image.new("RGB", (400, 100), GREEN if left_first else RED)
    im.paste(Image.new("RGB", (200, 100), RED if left_first else GREEN), (0, 0))
    im.save(path, "PNG")
    if ster is not None:
        with open(path, "rb") as f:
            data = f.read()
        chunk = b"sTER" + bytes([ster])
        sTER = struct.pack(">I", 1) + chunk + struct.pack(">I", zlib.crc32(chunk) & 0xFFFFFFFF)
        end_of_ihdr = 8 + 8 + 13 + 4
        with open(path, "wb") as f:
            f.write(data[:end_of_ihdr] + sTER + data[end_of_ihdr:])


def jpeg_with_descriptor(path, descriptor):
    im = Image.new("RGB", (400, 100), RED)
    im.save(path, "JPEG")
    with open(path, "rb") as f:
        data = f.read()
    segment = b"\xff\xe3" + struct.pack(">H", len(descriptor) + 2) + descriptor
    with open(path, "wb") as f:
        f.write(data[:2] + segment + data[2:])


def colour_at(path, x, y):
    with Image.open(path) as im:
        return im.convert("RGB").getpixel((x, y))


class TestMarkDecides(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_ster_diverging_fuse_is_left_first(self):
        p = os.path.join(self.tmp, "pair.pns")
        pair_png(p, left_first=True, ster=1)
        self.assertEqual(SBS_LEFT_FIRST, get_stereo_layout(p))

    def test_ster_cross_fuse_is_right_first(self):
        p = os.path.join(self.tmp, "pair.pns")
        pair_png(p, left_first=False, ster=0)
        self.assertEqual(SBS_RIGHT_FIRST, get_stereo_layout(p))

    def test_ster_in_a_png_named_png(self):
        p = os.path.join(self.tmp, "pair.png")
        pair_png(p, left_first=True, ster=1)
        self.assertEqual(SBS_LEFT_FIRST, get_stereo_layout(p))

    def test_pns_without_ster_keeps_the_convention(self):
        p = os.path.join(self.tmp, "pair.pns")
        pair_png(p, left_first=False)
        self.assertEqual(SBS_RIGHT_FIRST, get_stereo_layout(p))

    def test_ster_wins_over_a_sidecar_word(self):
        p = os.path.join(self.tmp, "pair.pns")
        pair_png(p, left_first=True, ster=1)
        with open(p + ".metadata.json", "w") as f:
            f.write('{"stereo": "%s"}' % SBS_RIGHT_FIRST)
        self.assertEqual(SBS_LEFT_FIRST, get_stereo_layout(p))

    def test_jps_descriptor_left_first(self):
        p = os.path.join(self.tmp, "pair.jps")
        jpeg_with_descriptor(p, JPS_DESCRIPTOR)
        self.assertEqual(SBS_LEFT_FIRST, get_stereo_layout(p))

    def test_jps_descriptor_right_first(self):
        p = os.path.join(self.tmp, "pair.jpg")
        jpeg_with_descriptor(p, b"_JPSJPS_" + struct.pack(">H", 4) + bytes([0, 0, 2, 1]) + struct.pack(">H", 0))
        self.assertEqual(SBS_RIGHT_FIRST, get_stereo_layout(p))

    def test_jps_descriptor_over_and_under(self):
        p = os.path.join(self.tmp, "pair.jps")
        jpeg_with_descriptor(p, b"_JPSJPS_" + struct.pack(">H", 4) + bytes([0, 0x04, 3, 1]) + struct.pack(">H", 0))
        self.assertEqual(TOP_BOTTOM, get_stereo_layout(p))
        jpeg_with_descriptor(p, b"_JPSJPS_" + struct.pack(">H", 4) + bytes([0, 0, 3, 1]) + struct.pack(">H", 0))
        self.assertEqual(TOP_BOTTOM_RIGHT_FIRST, get_stereo_layout(p))

    def test_jps_monoscopic_descriptor_is_no_pair_by_the_mark(self):
        p = os.path.join(self.tmp, "flat.jpg")
        jpeg_with_descriptor(p, b"_JPSJPS_" + struct.pack(">H", 4) + bytes([0, 0, 0, 0]) + struct.pack(">H", 0))
        self.assertIsNone(get_stereo_layout(p))

    def test_left_view_of_each_order(self):
        for left_first, layout in ((True, SBS_LEFT_FIRST), (False, SBS_RIGHT_FIRST)):
            p = os.path.join(self.tmp, "pair.png")
            pair_png(p, left_first)
            out = os.path.join(self.tmp, "left.png")
            self.assertTrue(save_left_view(p, layout, out))
            with Image.open(out) as im:
                self.assertEqual((200, 100), im.size)
            self.assertEqual(RED, colour_at(out, 100, 50))


PACKAGE = "/usr/share/wallpapers/SparkyStereoTest/contents/"
SIZES = ["1280x720.png", "1920x1080.png", "2560x1440.png", "3840x2160.png"]


class TestOnePicturePerPackage(unittest.TestCase):
    def listing(self, stereo=True, dark=False, light=True):
        images = [PACKAGE + "images/" + s for s in SIZES] if light else []
        if dark:
            images += [PACKAGE + "images_dark/" + s for s in SIZES]
        if stereo:
            images.append(PACKAGE + "stereo/7680x2160.pns")
        images += ["/usr/share/backgrounds/flat.jpg", "/home/person/Pictures/pair.jps"]
        return images

    def test_stereo_image_takes_the_pair_and_leaves_the_flat_copy(self):
        kept = VarietyWindow.one_picture_per_package(self.listing(dark=True), True, (1920, 1080))
        self.assertIn(PACKAGE + "stereo/7680x2160.pns", kept)
        self.assertFalse([k for k in kept if k.startswith(PACKAGE + "images")])

    def test_image_takes_the_flat_copy_and_leaves_the_pair(self):
        kept = VarietyWindow.one_picture_per_package(self.listing(dark=True), False, (1920, 1080))
        self.assertIn(PACKAGE + "images/1920x1080.png", kept)
        self.assertEqual(1, len([k for k in kept if k.startswith(PACKAGE)]))

    def test_one_picture_per_package_never_two(self):
        for shows_pairs in (True, False):
            for stereo in (True, False):
                kept = VarietyWindow.one_picture_per_package(self.listing(stereo=stereo, dark=True), shows_pairs, (1920, 1080))
                self.assertEqual(1, len([k for k in kept if k.startswith(PACKAGE)]), (shows_pairs, stereo))

    def test_a_package_with_only_its_dark_picture(self):
        kept = VarietyWindow.one_picture_per_package(self.listing(stereo=False, dark=True, light=False), False, (1920, 1080))
        self.assertIn(PACKAGE + "images_dark/1920x1080.png", kept)

    def test_a_package_with_only_a_pair_on_image(self):
        kept = VarietyWindow.one_picture_per_package(self.listing(light=False), False, (1920, 1080))
        self.assertIn(PACKAGE + "stereo/7680x2160.pns", kept)

    def test_the_pair_chosen_by_its_view_size(self):
        images = [PACKAGE + "stereo/" + s for s in ("3840x1080.pns", "5120x1440.pns", "7680x2160.pns")]
        kept = VarietyWindow.one_picture_per_package(images, True, (1920, 1080))
        self.assertEqual([PACKAGE + "stereo/3840x1080.pns"], kept)
        kept = VarietyWindow.one_picture_per_package(images, True, (2560, 1440))
        self.assertEqual([PACKAGE + "stereo/5120x1440.pns"], kept)

    def test_pictures_outside_packages_are_kept(self):
        kept = VarietyWindow.one_picture_per_package(self.listing(), True, (1920, 1080))
        self.assertIn("/usr/share/backgrounds/flat.jpg", kept)
        self.assertIn("/home/person/Pictures/pair.jps", kept)


class TestPictureForWallpaperType(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.window = VarietyWindow.__new__(VarietyWindow)
        self.window.wallpaper_folder = os.path.join(self.tmp, "wallpaper")
        os.makedirs(self.window.wallpaper_folder)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def package(self):
        root = os.path.join(self.tmp, "usr/share/wallpapers/SparkyStereoTest/contents")
        os.makedirs(os.path.join(root, "images"))
        os.makedirs(os.path.join(root, "stereo"))
        Image.new("RGB", (200, 100), RED).save(os.path.join(root, "images", "200x100.png"))
        pair = os.path.join(root, "stereo", "400x100.pns")
        pair_png(pair, left_first=True, ster=1)
        return root, pair

    def test_a_pair_on_stereo_image_is_set_as_it_is(self):
        root, pair = self.package()
        self.assertEqual(pair, self.window.picture_for_wallpaper_type(pair, shows_pairs=True))

    def test_a_package_pair_on_image_gives_its_flat_copy(self):
        root, pair = self.package()
        self.assertEqual(
            os.path.join(root, "images", "200x100.png"), self.window.picture_for_wallpaper_type(pair, shows_pairs=False)
        )

    def test_a_commons_pair_on_image_gives_its_left_view(self):
        for left_first, word in ((True, SBS_LEFT_FIRST), (False, SBS_RIGHT_FIRST)):
            src = os.path.join(self.tmp, "commons-%s.png" % word)
            pair_png(src, left_first)
            with open(src + ".metadata.json", "w") as f:
                f.write('{"stereo": "%s"}' % word)
            out = self.window.picture_for_wallpaper_type(src, shows_pairs=False)
            self.assertTrue(out.startswith(os.path.join(self.window.wallpaper_folder, "wallpaper-left-view-")), out)
            with Image.open(out) as im:
                self.assertEqual((200, 100), im.size)
            self.assertEqual(RED, colour_at(out, 100, 50), word)

    def test_a_flat_picture_is_set_as_it_is(self):
        src = os.path.join(self.tmp, "flat.png")
        Image.new("RGB", (200, 100), RED).save(src)
        for shows_pairs in (True, False):
            self.assertEqual(src, self.window.picture_for_wallpaper_type(src, shows_pairs=shows_pairs))

    def test_offered_type_is_stereo_image_where_installed(self):
        data = os.path.join(self.tmp, "share")
        os.makedirs(os.path.join(data, "plasma", "wallpapers", "org.sparky.stereoimage"))
        old = os.environ.get("XDG_DATA_DIRS"), os.environ.get("XDG_DATA_HOME")
        try:
            os.environ["XDG_DATA_HOME"] = os.path.join(self.tmp, "home-share")
            os.environ["XDG_DATA_DIRS"] = data
            self.assertEqual("org.kde.image", VarietyWindow.offered_wallpaper_type())
            with open(os.path.join(data, "plasma", "wallpapers", "org.sparky.stereoimage", "metadata.json"), "w") as f:
                f.write("{}")
            self.assertEqual("org.sparky.stereoimage", VarietyWindow.offered_wallpaper_type())
        finally:
            for key, value in zip(("XDG_DATA_DIRS", "XDG_DATA_HOME"), old):
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


if __name__ == "__main__":
    unittest.main()
