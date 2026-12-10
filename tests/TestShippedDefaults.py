#!/usr/bin/python3
# -*- Mode: Python; coding: utf-8; indent-tabs-mode: nil; tab-width: 4 -*-
### BEGIN LICENSE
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
"""The settings a new account takes from the shipped variety.conf, the notices kept across starts, the hold on
downloads while the connection is metered, the folder rule for the places Debian and KDE put wallpapers, and metadata
written into the picture itself. No network and no display are needed."""

import os
import shutil
import tempfile
import unittest

from variety import profile
from variety.Options import Options
from variety.Util import Util
from variety.VarietyWindow import VarietyWindow
from variety_lib import varietyconfig

FOLDERS = ["/usr/share/wallpapers", "/usr/share/backgrounds", "/usr/share/desktop-base", "/usr/share/images/desktop-base"]
ONLINE = ["apod", "bing", "earthview", "unsplash", "wikicommons-stereo"]


class TestShippedDefaults(unittest.TestCase):
    def setUp(self):
        self.profile = tempfile.mkdtemp()
        self.old_profile = profile.get_profile_path(expanded=False)
        profile.set_profile_path(self.profile)

    def tearDown(self):
        profile.set_profile_path(self.old_profile)
        shutil.rmtree(self.profile)

    def first_start(self):
        """What a first start does: the shipped file copied into the profile, then read."""
        shutil.copy(varietyconfig.get_data_file("config", "variety.conf"), os.path.join(self.profile, "variety.conf"))
        options = Options()
        options.read()
        return options

    def test_shipped_values(self):
        o = self.first_start()
        self.assertTrue(o.change_on_start)
        self.assertEqual(180, o.change_interval)
        self.assertEqual("Current", o.icon)
        self.assertTrue(o.min_size_enabled)
        self.assertEqual(100, o.min_size)
        self.assertTrue(o.internet_enabled)
        self.assertFalse(o.first_run_dialogs)

    def test_shipped_sources(self):
        o = self.first_start()
        folders = [s[2] for s in o.sources if s[1] == "folder" and s[0]]
        for folder in FOLDERS:
            self.assertIn(folder, folders)
        on = [s[1] for s in o.sources if s[0]]
        for source in ONLINE:
            self.assertIn(source, on)

    def test_notices_kept_across_starts(self):
        o = self.first_start()
        for key in ("metered_notice_shown", "filters_notice_shown", "wallpaper_type_notice_shown"):
            self.assertFalse(getattr(o, key))
            Options.set_options([(key, "True")])
            again = Options()
            again.read()
            self.assertTrue(getattr(again, key), key)


class TestMeteredHold(unittest.TestCase):
    def test_request_refused_while_metered(self):
        from variety.Util import MeteredConnectionError

        old = Util.internet_enabled, Util.metered
        try:
            Util.internet_enabled, Util.metered = True, True
            with self.assertRaises(MeteredConnectionError):
                Util.request("https://example.invalid/")
        finally:
            Util.internet_enabled, Util.metered = old


class TestWallpaperFolders(unittest.TestCase):
    def window(self):
        w = VarietyWindow.__new__(VarietyWindow)
        w.folders = list(FOLDERS)
        return w

    def test_wallpaper_pictures_only(self):
        w = self.window()
        taken = [
            "/usr/share/wallpapers/TestPackage/contents/images/1920x1080.jpg",
            "/usr/share/wallpapers/TestPackage/contents/images_dark/1920x1080.png",
            "/usr/share/desktop-base/test-theme/wallpaper/contents/images/1920x1080.svg",
            "/usr/share/backgrounds/test.jpg",
            "/home/person/Pictures/login/own.jpg",
            # listed; one_picture_per_package keeps the pair or the flat copy by the wallpaper type
            "/usr/share/wallpapers/TestPackage/contents/stereo/3840x1080.pns",
        ]
        left = [
            "/usr/share/wallpapers/TestPackage/contents/screenshot.png",
            "/usr/share/desktop-base/test-theme/login/background.svg",
            "/usr/share/desktop-base/test-theme/lockscreen/contents/images/1920x1080.svg",
            "/usr/share/desktop-base/test-theme/grub/grub-16x9.png",
            "/usr/share/desktop-base/test-theme/plymouth/debian.png",
            "/usr/share/desktop-base/debian-logos/logo.png",
            "/usr/share/images/desktop-base/desktop-grub.png",
            "/usr/share/images/desktop-base/login-background.svg",
        ]
        for path in taken:
            self.assertTrue(w.is_wallpaper_picture(path), path)
        for path in left:
            self.assertFalse(w.is_wallpaper_picture(path), path)

    def test_one_size_per_picture(self):
        sizes = ["1280x720.jpg", "1920x1080.jpg", "3840x2160.jpg"]
        images = ["/usr/share/wallpapers/TestPackage/contents/images/" + s for s in sizes]
        images.append("/home/person/Pictures/3840x2160.jpg")
        kept = VarietyWindow.one_picture_per_package(images, False)
        self.assertEqual(2, len(kept))
        self.assertIn("/home/person/Pictures/3840x2160.jpg", kept)


class TestMetadataInPicture(unittest.TestCase):
    def test_written_into_the_picture(self):
        folder = tempfile.mkdtemp()
        try:
            picture = os.path.join(folder, "picture.jpg")
            shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "test.jpg"), picture)
            info = {"sourceName": "a", "sourceType": "folder", "author": "b"}
            self.assertTrue(Util.write_metadata(picture, info))
            self.assertFalse(os.path.exists(picture + ".metadata.json"), "written beside the picture, not into it")
            self.assertEqual("a", Util.read_metadata(picture)["sourceName"])
            Util.set_rating(picture, 3)
            self.assertEqual(3, Util.get_rating(picture))
            self.assertFalse(os.path.exists(picture + ".metadata.json"))
        finally:
            shutil.rmtree(folder)


class TestScriptRefresh(unittest.TestCase):
    """An account's copy of set_wallpaper is refreshed only when an earlier package installed it and the person never
    changed it: the earlier script itself, or its Lean Code form (fixtures/set_wallpaper-0.9.2-1+stereo3d2 is that
    package's script as written; the edition's +lc1 package installed it without comments, after a "# Lean Code:" line)."""

    LEAN_HEADER = b"#!/usr/bin/env bash\n# Lean Code: HR in /usr/share/doc/variety/hr/, repo.sparkyos.org/lean-code\n"

    def setUp(self):
        fixture = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "set_wallpaper-0.9.2-1+stereo3d2")
        self.written = open(fixture, "rb").read()
        code = [l for l in self.written.split(b"\n") if l.strip() and not l.lstrip().startswith(b"#")]
        self.lean = self.LEAN_HEADER + b"\n".join(code) + b"\n"

    def test_earlier_script_as_written(self):
        self.assertTrue(VarietyWindow.is_unchanged_copy("set_wallpaper", self.written))

    def test_earlier_script_in_lean_form(self):
        self.assertTrue(VarietyWindow.is_unchanged_copy("set_wallpaper", self.lean))

    def test_a_comment_of_the_person(self):
        self.assertFalse(VarietyWindow.is_unchanged_copy("set_wallpaper", self.lean + b"# mine\n"))

    def test_code_of_the_person(self):
        self.assertFalse(VarietyWindow.is_unchanged_copy("set_wallpaper", self.lean + b"echo mine\n"))
        self.assertFalse(VarietyWindow.is_unchanged_copy("set_wallpaper", self.written + b"echo mine\n"))

    def test_the_current_script_is_not_refreshed(self):
        current = open(varietyconfig.get_data_file("scripts", "set_wallpaper"), "rb").read()
        self.assertFalse(VarietyWindow.is_unchanged_copy("set_wallpaper", current))


if __name__ == "__main__":
    unittest.main()
