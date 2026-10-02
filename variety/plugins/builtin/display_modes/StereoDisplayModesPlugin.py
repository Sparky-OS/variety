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
from typing import List

from variety.Stereo import (
    SBS_LEFT_FIRST,
    SBS_RIGHT_FIRST,
    TOP_BOTTOM,
    build_stereo_imagemagick_args,
    get_stereo_layout,
    is_stereo_packed,
    stereo_per_eye_args,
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


def _stereo_cmd(layout, per_eye_cmd, w, h):
    """Build a stereo-aware ImageMagick command string, or None if not packed."""
    if not is_stereo_packed(layout):
        return None
    per_eye, append_op = stereo_per_eye_args(layout, w, h, per_eye_cmd)
    args = build_stereo_imagemagick_args(layout, per_eye, append_op)
    import shlex

    return " ".join(shlex.quote(str(a)) if " " in str(a) else str(a) for a in args)


def _zoom_fn(filename):
    w, h = Util.get_primary_display_size()
    layout = get_stereo_layout(filename)
    if is_stereo_packed(layout):
        cmd = _stereo_cmd(layout, "", w, h)
        return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=cmd)
    return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=f"-scale {w}x{h}^")


def _fill_with_black_fn(filename):
    w, h = Util.get_primary_display_size()
    layout = get_stereo_layout(filename)
    per_eye = f"-resize {w}x{h} -size {w}x{h} xc:black +swap -gravity center -composite"
    if is_stereo_packed(layout):
        cmd = _stereo_cmd(layout, "", w, h)
        return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=cmd)
    return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=per_eye)


def _fill_with_blur_fn(filename):
    w, h = Util.get_primary_display_size()
    layout = get_stereo_layout(filename)
    blur = (
        f"-write mpr:src +delete "
        f"\\( mpr:src -resize {w}x{h}^ -gravity center -extent {w}x{h} -scale 10% -blur 0x3 -resize 1000% \\) "
        f"\\( mpr:src -resize {w}x{h} -background none -gravity center -extent {w}x{h} \\) "
        f"-composite"
    )
    if is_stereo_packed(layout):
        per_eye, append_op = stereo_per_eye_args(layout, w, h, blur)
        args = build_stereo_imagemagick_args(layout, per_eye, append_op)
        import shlex

        cmd = " ".join(str(a) for a in args)
        return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=cmd)
    return DisplayModeData(set_wallpaper_param="zoom", imagemagick_cmd=blur)


def _smart_fn(filename):
    try:
        image_w, image_h = Util.get_size(filename)
        primary_w, primary_h = Util.get_primary_display_size(hidpi_scaled=True)
        layout = get_stereo_layout(filename)

        if is_stereo_packed(layout):
            image_w = image_w // 2 if layout in (SBS_LEFT_FIRST, SBS_RIGHT_FIRST) else image_w
            image_h = image_h // 2 if layout == TOP_BOTTOM else image_h

        image_ratio = image_w / image_h
        primary_ratio = primary_w / primary_h
        if 2 * abs(image_ratio - primary_ratio) / (image_ratio + primary_ratio) < 0.2:
            return _zoom_fn(filename)
        else:
            return _fill_with_blur_fn(filename)
    except Exception:
        return DisplayModeData(set_wallpaper_param="zoom")


class StereoDisplayModesPlugin(IDisplayModesPlugin):
    """Display modes that process stereo images per eye and repack the pair.

    Provides the same mode IDs as ResizingDisplayModesPlugin but with lower
    order, so these modes take precedence. For non-stereo images they return
    the same ImageMagick commands as the original plugin. For packed stereo
    images (side-by-side, top-bottom) they split the pair, process each eye
    at the screen size, and repack.
    """

    @classmethod
    def get_info(cls):
        return {
            "name": "StereoDisplayModesPlugin",
            "description": "Stereo-aware display modes that process each eye separately",
            "version": "0.1",
            "author": "Variety contributors",
        }

    def display_modes(self) -> List[DisplayMode]:
        return [
            DisplayMode(
                id="smart",
                title=_("Smart: Variety picks best mode based on image size. Recommended."),
                description=_(
                    "Variety uses the fast OS-provided Zoom mode for images that are close to "
                    "screen proportions, and uses 'Fit & pad with a blurred background' when the "
                    "image proportions are significantly different. Stereo images are processed "
                    "per eye."
                ),
                fn=_smart_fn,
            ),
            DisplayMode(
                id="zoom",
                title=_("Zoom to fill screen"),
                description=_(
                    "Image is zoomed in or out so that it fully fills your primary screen. "
                    "Stereo images are processed per eye and repacked."
                ),
                fn=_zoom_fn,
            ),
            DisplayMode(
                id="fill-with-black",
                title=_("Fit within screen, pad with black"),
                description=_(
                    "Image is zoomed in or out so that it fully fits within your primary screen. "
                    "The rest of the screen is filled with black. Stereo images are processed "
                    "per eye and repacked."
                ),
                fn=_fill_with_black_fn,
            ),
            DisplayMode(
                id="fill-with-blur",
                title=_("Fit within screen, pad with a blurred background. Slower."),
                description=_(
                    "Image is zoomed in or out so that it fully fits within your primary screen. "
                    "The rest of the screen is a filled with blurred version of the image. "
                    "Stereo images are processed per eye and repacked."
                ),
                fn=_fill_with_blur_fn,
            ),
        ]

    def order(self):
        return 1500
