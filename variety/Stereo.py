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
import os
import re

from PIL import Image, ImageChops, ImageStat

logger = logging.getLogger("variety")

# The five stereo layout values written to Xmp.variety.stereo, set by the
# source or detected when the source does not say.
SBS_LEFT_FIRST = "sbs-left-first"
SBS_RIGHT_FIRST = "sbs-right-first"
TOP_BOTTOM = "top-bottom"
MPO = "mpo"
ANAGLYPH_RED_CYAN = "anaglyph-red-cyan"

STEREO_LAYOUTS = (SBS_LEFT_FIRST, SBS_RIGHT_FIRST, TOP_BOTTOM, MPO, ANAGLYPH_RED_CYAN)

# Filename tokens, kept consistent with the production detection in
# sony-bravia-linux tools/bravia_3dcatalog.py.
TOK_SBS = re.compile(r"sbs|hsbs|side.?by.?side|parallel", re.I)
TOK_CROSS = re.compile(r"cross|crosseye|cross.?eye|xeye|crossview", re.I)
TOK_TAB = re.compile(r"\b(tb|tab|htb)\b|top.?bottom", re.I)
TOK_ANA = re.compile(r"anaglyph|anag|\bana\b|red.?cyan", re.I)


def detect_stereo_layout(path):
    """Detect the stereo layout of an image file using a cascade of evidence.

    The cascade, ported from sony-bravia-linux tools/bravia_3dcatalog.py:
    1. File extension (.jps, .mpo, .pns) -- certain.
    2. Filename tokens (sbs, cross, tab, anaglyph) -- likely.
    3. Pixel measurement (aspect ratio, half correlation, channel divergence) -- guess.

    Returns one of the STEREO_LAYOUTS values, or None.
    """
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()

    if ext == ".jps":
        return SBS_LEFT_FIRST
    if ext == ".pns":
        return SBS_LEFT_FIRST
    if ext == ".mpo":
        return MPO

    if TOK_CROSS.search(name):
        return SBS_RIGHT_FIRST
    if TOK_SBS.search(name):
        return SBS_LEFT_FIRST
    if TOK_TAB.search(name):
        return TOP_BOTTOM
    if TOK_ANA.search(name):
        return ANAGLYPH_RED_CYAN

    return _measure_photo(path)


def _measure_photo(path):
    """Guess the layout from pixel evidence. Always a guess."""
    try:
        im = Image.open(path)
        im.draft("RGB", (256, 256))
        im = im.convert("RGB")
    except Exception:
        return None

    w, h = im.size
    if w < 16 or h < 16:
        return None

    # Anaglyph: the red channel carries one eye, green+blue the other.
    # When two views are multiplexed into colour, red decorrelates from cyan.
    r, g, b = im.split()
    cyan = Image.blend(g, b, 0.5)
    c = _correlation_gray(r.convert("L"), cyan.convert("L"))
    if c < 0.86 and ImageStat.Stat(r).stddev[0] > 10:
        return ANAGLYPH_RED_CYAN

    # Side-by-side or top-bottom: the two halves correlate far better than
    # random halves of a normal photo do.
    gray = im.convert("L")
    half_w = w // 2
    half_h = h // 2
    if half_w < 8 or half_h < 8:
        return None

    cs = _correlation_gray(
        gray.crop((0, 0, half_w, h)).resize((64, 64)),
        gray.crop((half_w, 0, half_w * 2, h)).resize((64, 64)),
    )
    ct = _correlation_gray(
        gray.crop((0, 0, w, half_h)).resize((64, 64)),
        gray.crop((0, half_h, w, half_h * 2)).resize((64, 64)),
    )

    if cs > 0.62 and cs > ct and w >= h:
        return SBS_LEFT_FIRST
    if ct > 0.62 and ct >= cs and h >= w:
        return TOP_BOTTOM
    return None


def _correlation_gray(a, b):
    """Pearson correlation between two same-sized grayscale images."""
    if a.size != b.size:
        return 0.0
    data_a = a.tobytes()
    data_b = b.tobytes()
    n = len(data_a)
    if n == 0:
        return 0.0
    mean_a = sum(data_a) / n
    mean_b = sum(data_b) / n
    cov = 0.0
    var_a = 0.0
    var_b = 0.0
    for i in range(n):
        da = data_a[i] - mean_a
        db = data_b[i] - mean_b
        cov += da * db
        var_a += da * da
        var_b += db * db
    denom = (var_a * var_b) ** 0.5
    if denom < 1e-6:
        return 1.0
    return cov / denom


def get_stereo_layout(path):
    """Return the stereo layout from XMP metadata, or detect it if not set."""
    from variety.Util import Util

    meta = Util.read_metadata(path)
    if meta and "stereo" in meta and meta["stereo"] in STEREO_LAYOUTS:
        return meta["stereo"]
    return detect_stereo_layout(path)


def is_stereo_packed(layout):
    """True if the layout packs two views into one image that needs per-eye processing."""
    return layout in (SBS_LEFT_FIRST, SBS_RIGHT_FIRST, TOP_BOTTOM)


def build_stereo_imagemagick_args(layout, per_eye_args, append_op):
    """Build ImageMagick args that split, process each eye, and repack a stereo pair.

    :param layout: one of the packed stereo layouts
    :param per_eye_args: list of ImageMagick args to apply to each eye
    :param append_op: "+append" for side-by-side, "-append" for top-bottom
    :return: list of ImageMagick args (without the input file and output file)
    """
    if layout in (SBS_LEFT_FIRST, SBS_RIGHT_FIRST):
        crops = ("50%x100%+0+0", "50%x100%+50%+0")
    elif layout == TOP_BOTTOM:
        crops = ("100%x50%+0+0", "100%x50%+0+50%")
    else:
        return None

    args = []
    for crop in crops:
        args.extend(["(", "-clone", "0", "-crop", crop, "+repage"])
        args.extend(per_eye_args)
        args.append(")")
    args.extend(["-delete", "0", append_op])
    return args


def stereo_per_eye_args(layout, w, h, extra_cmd=""):
    """Build per-eye ImageMagick args for the common display modes.

    :param layout: the stereo layout
    :param w, h: screen dimensions (per eye)
    :param extra_cmd: additional ImageMagick command string (e.g. a filter)
    :return: (per_eye_args, append_op) or (None, None) if not a packed layout
    """
    import shlex

    if not is_stereo_packed(layout):
        return None, None

    per_eye = ["-scale", f"{w}x{h}^"]
    if extra_cmd:
        per_eye.extend(shlex.split(extra_cmd))
    per_eye.extend(["-gravity", "center", "-extent", f"{w}x{h}"])

    append_op = "+append" if layout in (SBS_LEFT_FIRST, SBS_RIGHT_FIRST) else "-append"
    return per_eye, append_op
