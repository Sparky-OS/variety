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

import logging
import shlex
from typing import List

from variety.Stereo import (
    MPO,
    SBS_LEFT_FIRST,
    SBS_RIGHT_FIRST,
    TOP_BOTTOM,
    build_stereo_imagemagick_args,
    extract_mpo_second_frame,
    get_stereo_layout,
    needs_per_eye_processing,
    stereo_cmd_string,
)
from variety.plugins.IDisplayModesPlugin import (
    DisplayMode,
    DisplayModeData,
    IDisplayModesPlugin,
)
from variety.Util import Util, _

logger = logging.getLogger("variety")

IMAGEMAGICK_ZOOM = "-scale %Wx%H^"
IMAGEMAGICK_FIT_WITH_BLACK = "-resize %Wx%H -size %Wx%H xc:black +swap -gravity center -composite"
IMAGEMAGICK_FIT_WITH_BLUR = (
    r"-write mpr:src +delete "
    r"\( mpr:src -resize %Wx%H^ -gravity center -extent %Wx%H -scale 10% -blur 0x3 -resize 1000% \) "
    r"\( mpr:src -resize %Wx%H -background none -gravity center -extent %Wx%H \) "
    r"-composite"
)
IMAGEMAGICK_TILE = "-write mpr:x -delete -1 -size %Wx%H tile:mpr:x "


def _zoom_fn(filename, layout=None):
    w, h = Util.get_primary_display_size()
    if layout is None:
        layout = get_stereo_layout(filename)
    if needs_per_eye_processing(layout):
        per_eye = ["-scale", f"{w}x{h}^", "-gravity", "center", "-extent", f"{w}x{h}"]
        cmd = stereo_cmd_string(layout, per_eye, filename)
        if cmd is not None:
            return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=cmd)
    return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=IMAGEMAGICK_ZOOM.replace("%W", str(w)).replace("%H", str(h)))


def _fill_with_black_fn(filename, layout=None):
    w, h = Util.get_primary_display_size()
    if layout is None:
        layout = get_stereo_layout(filename)
    cmd_base = IMAGEMAGICK_FIT_WITH_BLACK.replace("%W", str(w)).replace("%H", str(h))
    if needs_per_eye_processing(layout):
        per_eye = shlex.split(cmd_base)
        cmd = stereo_cmd_string(layout, per_eye, filename)
        if cmd is not None:
            return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=cmd)
    return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=cmd_base)


def _fill_with_blur_fn(filename, layout=None):
    w, h = Util.get_primary_display_size()
    if layout is None:
        layout = get_stereo_layout(filename)
    blur = IMAGEMAGICK_FIT_WITH_BLUR.replace("%W", str(w)).replace("%H", str(h))
    if needs_per_eye_processing(layout):
        per_eye = shlex.split(blur)
        cmd = stereo_cmd_string(layout, per_eye, filename)
        if cmd is not None:
            return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=cmd)
    return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=blur)


def _smart_fn(filename):
    try:
        image_w, image_h = Util.get_size(filename)
        primary_w, primary_h = Util.get_primary_display_size(hidpi_scaled=True)
        total_w, total_h = Util.get_multimonitor_display_size()
        layout = get_stereo_layout(filename)
        if needs_per_eye_processing(layout):
            if layout in (SBS_LEFT_FIRST, SBS_RIGHT_FIRST):
                image_w = image_w // 2
            elif layout == TOP_BOTTOM:
                image_h = image_h // 2
        if image_w * image_h * 10 < primary_w * primary_h:
            # image way smaller than primary monitor, tile it
            cmd = IMAGEMAGICK_TILE.replace("%W", str(primary_w)).replace("%H", str(primary_h))
            return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=cmd)
        else:
            image_ratio = image_w / image_h
            primary_ratio = primary_w / primary_h
            total_ratio = total_w / total_h
            if 2 * abs(image_ratio - primary_ratio) / (image_ratio + primary_ratio) < 0.2:
                # image ratio is close to primary screen ratio, zoom
                return _zoom_fn(filename, layout)
            elif 2 * abs(image_ratio - total_ratio) / (image_ratio + total_ratio) < 0.2:
                # image ratio is close to multimonitor total screen ratio, span it
                return DisplayModeData(set_wallpaper_param="spanned")
            else:
                # image ratio not close to screen ratio, fit with a blurred background
                return _fill_with_blur_fn(filename, layout)
    except:
        return DisplayModeData(set_wallpaper_param="zoom")


class ResizingDisplayModesPlugin(IDisplayModesPlugin):
    @classmethod
    def get_info(cls):
        return {
            "name": "ResizingDisplayModesPlugin",
            "description": "Display modes that use image resizing within Variety",
            "version": "1.0",
            "author": "Peter Levi",
        }

    def display_modes(self) -> List[DisplayMode]:
        return [
            DisplayMode(
                id="smart",
                title=_("Smart: Variety picks best mode based on image size. Recommended."),
                description=(
                    "Variety uses the fast OS-provided Zoom mode for images that are close to "
                    "screen proportions, uses 'Fit & pad with a blurred background' when the image "
                    "proportions are significantly different - e.g. portraits on a horizontal "
                    "screen, and uses a screen-covering tiling of the image if it is very small such that it would "
                    "look bad resized."
                ),
                fn=_smart_fn,
            ),
            DisplayMode(
                id="zoom",
                title=_("Zoom to fill screen"),
                description=_(
                    "Image is zoomed in or out so that it fully fills your primary screen. "
                    "Some parts of the image will be cut out if its resolution is different "
                    "from the screen's. Slower than using native OS resizing options."
                ),
                fn=_zoom_fn,
            ),
            DisplayMode(
                id="fill-with-black",
                title=_("Fit within screen, pad with black"),
                description=_(
                    "Image is zoomed in or out so that it fully fits within your primary screen. "
                    "The rest of the screen is filled with black. "
                    "Slower than using native OS resizing options."
                ),
                fn=_fill_with_black_fn,
            ),
            DisplayMode(
                id="fill-with-blur",
                title=_("Fit within screen, pad with a blurred background. Slower."),
                description=_(
                    "Image is zoomed in or out so that it fully fits within your primary screen. "
                    "The rest of the screen is a filled with blurred version of the image. "
                ),
                fn=_fill_with_blur_fn,
            ),
        ]

    def order(self):
        return 2000
