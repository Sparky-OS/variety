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
import shlex
import tempfile

from PIL import Image, ImageStat

from variety.Util import Util

logger = logging.getLogger("variety")

# The five stereo layout values written to Xmp.variety.stereo, set by the
# source or detected when the source does not say.
SBS_LEFT_FIRST = "sbs-left-first"
SBS_RIGHT_FIRST = "sbs-right-first"
TOP_BOTTOM = "top-bottom"
MPO = "mpo"
ANAGLYPH_RED_CYAN = "anaglyph-red-cyan"

STEREO_LAYOUTS = (SBS_LEFT_FIRST, SBS_RIGHT_FIRST, TOP_BOTTOM, MPO, ANAGLYPH_RED_CYAN)

# Extensions that unambiguously indicate a stereo file.  JPS and PNS follow
# the cross-view convention: the right eye is on the left half.
_EXT_LAYOUT = {
    ".jps": SBS_RIGHT_FIRST,
    ".pns": SBS_RIGHT_FIRST,
    ".mpo": MPO,
}

# Filename tokens, anchored to avoid false positives on ordinary filenames.
TOK_SBS = re.compile(r"\b(sbs|hsbs|side[-_]?by[-_]?side)\b", re.I)
TOK_CROSS = re.compile(r"(?<![a-z])cross(eye|view|[-_]?eye)?(?![a-z])", re.I)
TOK_TAB = re.compile(r"\b(tb|tab|htb|top[-_]?bottom)\b", re.I)
TOK_ANA = re.compile(r"\b(anaglyph|red[-_]?cyan)\b", re.I)


def detect_stereo_layout(path):
    """Return the certain stereo layout from the file extension, or None.

    The extension is the only certain signal without metadata.  Filename
    tokens and pixel measurement are guesses and are not used for processing
    decisions; use suggest_stereo_layout for those.
    """
    ext = os.path.splitext(path)[1].lower()
    return _EXT_LAYOUT.get(ext)


def suggest_stereo_layout(path):
    """Suggest a stereo layout from filename tokens or pixel measurement.

    This is a guess, not certain.  Sources that want a hint can call this,
    but processing (display modes, filters) only acts on layouts from
    get_stereo_layout, which requires XMP metadata or a certain extension.
    """
    name = os.path.basename(path)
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
    """Guess the layout from pixel evidence.  Always a guess."""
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
    """Return the stereo layout from XMP metadata or certain extension, or None.

    Only certain signals drive processing.  Filename tokens and pixel
    measurement are not used here; they are available via
    suggest_stereo_layout.
    """
    meta = Util.read_metadata(path)
    if meta and meta.get("stereo") in STEREO_LAYOUTS:
        return meta["stereo"]
    return detect_stereo_layout(path)


def needs_per_eye_processing(layout):
    """True if the layout requires splitting and per-eye processing."""
    return layout in (SBS_LEFT_FIRST, SBS_RIGHT_FIRST, TOP_BOTTOM, MPO)


def is_stereo_packed(layout):
    """True if the layout packs two views into one image needing per-eye processing."""
    return needs_per_eye_processing(layout)


def build_stereo_imagemagick_args(layout, per_eye_args):
    """Build ImageMagick args that split, process each eye, and repack a stereo pair.

    For SBS and TB, crops the packed image into two tiles with -crop NxM@.
    For MPO, uses each frame directly (MPO stores two JPEG frames).  Each eye
    is processed with per_eye_args, then the results are repacked side by side.

    :param layout: one of the stereo layouts that needs per-eye processing
    :param per_eye_args: list of ImageMagick args to apply to each eye
    :return: list of ImageMagick args (without the input file and output file)
    """
    if layout in (SBS_LEFT_FIRST, SBS_RIGHT_FIRST):
        tile, append = "2x1@", "+append"
    elif layout == TOP_BOTTOM:
        tile, append = "1x2@", "-append"
    elif layout == MPO:
        # Each frame is a separate eye; no crop needed.
        args = []
        for idx in (0, 1):
            args.extend(["(", "-clone", str(idx)])
            args.extend(per_eye_args)
            args.append(")")
        args.extend(["-delete", "0-1", "+append"])
        return args
    else:
        return None

    args = []
    # First eye: clone, reset gravity, crop into tiles, keep tile 0.
    args.extend(["(", "-clone", "0", "+gravity", "-crop", tile, "+repage", "-delete", "1"])
    args.extend(per_eye_args)
    args.append(")")
    # Second eye: clone, reset gravity, crop into tiles, keep tile 1.
    args.extend(["(", "-clone", "0", "+gravity", "-crop", tile, "+repage", "-delete", "0"])
    args.extend(per_eye_args)
    args.append(")")
    # Remove original, repack.
    args.extend(["-delete", "0", append])
    return args


def extract_mpo_second_frame(path):
    """Extract the second JPEG frame from an MPO file to a temp file.

    ImageMagick reads a real two-frame MPO as a single frame, so the
    second eye must be extracted in Python.  Returns the temp file path,
    or None if the file does not contain two frames.
    """
    try:
        im = Image.open(path)
        n = getattr(im, "n_frames", 1)
        if n < 2:
            logger.warning(lambda: "MPO %s has %d frames, expected 2" % (path, n))
            return None
        im.seek(1)
        fd, tmp = tempfile.mkstemp(suffix=".jpg", prefix="mpo_frame2_")
        os.close(fd)
        im.save(tmp)
        return tmp
    except Exception:
        logger.exception(lambda: "Could not extract second MPO frame from %s" % path)
        return None


def stereo_cmd_string(layout, per_eye_args, filename=None):
    """Build a stereo IM command string from per_eye_args, or None if not stereo.

    For MPO, extracts the second frame and includes its path as a second
    input before the stereo args.  Requires filename for MPO.
    """
    if not needs_per_eye_processing(layout):
        return None
    if layout == MPO:
        if filename is None:
            return None
        frame2 = extract_mpo_second_frame(filename)
        if frame2 is None:
            return None
        args = build_stereo_imagemagick_args(MPO, per_eye_args)
        return shlex.quote(frame2) + " " + " ".join(shlex.quote(str(a)) for a in args)
    args = build_stereo_imagemagick_args(layout, per_eye_args)
    return " ".join(shlex.quote(str(a)) for a in args)
