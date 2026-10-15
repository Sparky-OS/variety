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
import struct
import tempfile

from PIL import Image, ImageStat

from variety.Util import Util

logger = logging.getLogger("variety")

# The five stereo layout values written to Xmp.variety.stereo, set by the
# source or detected when the source does not say.  The values are the
# Stereo3DLayout words shared by the stereo picture libraries (the packings of
# H.264/H.265 Table D-8 and the Matroska StereoMode of RFC 9559, section
# 5.1.4.1.28.3, written as words), so a file keeps one name everywhere.
SBS_LEFT_FIRST = "sideBySideLeftFirst"
SBS_RIGHT_FIRST = "sideBySideRightFirst"
TOP_BOTTOM = "topBottomLeftFirst"
MPO = "multiView"
ANAGLYPH_RED_CYAN = "anaglyphCyanRed"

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


# The words stereo photographers tag their pictures with (Flickr's stereo groups
# ask members to say the viewing method): each names one layout.
_TAG_LAYOUTS = {
    SBS_RIGHT_FIRST: ("crossview", "cross-view", "crosseye", "cross-eye", "crossed-eye", "xview", "x-view"),
    SBS_LEFT_FIRST: ("parallelview", "parallel-view", "parallel", "wallview", "wall-eyed"),
    ANAGLYPH_RED_CYAN: ("anaglyph", "redcyan", "red-cyan"),
}


def stereo_layout_from_tags(tags):
    """The layout named by a picture's tags, or None when they name none or two."""
    words = {str(t).strip().lower() for t in tags if t}
    found = [layout for layout, names in _TAG_LAYOUTS.items() if words.intersection(names)]
    return found[0] if len(found) == 1 else None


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
    is processed with per_eye_args, then the results are repacked side by
    side, left view first, whatever the input's order.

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

    # The output is always left view first: a cross-view picture holds the left
    # view in its second tile, so its tiles change places.
    left_tile, right_tile = ("1", "0") if layout == SBS_RIGHT_FIRST else ("0", "1")
    args = []
    # Left eye: clone, reset gravity, crop into tiles, keep its tile.
    args.extend(["(", "-clone", "0", "+gravity", "-crop", tile, "+repage", "-delete", right_tile])
    args.extend(per_eye_args)
    args.append(")")
    # Right eye: the same with the other tile.
    args.extend(["(", "-clone", "0", "+gravity", "-crop", tile, "+repage", "-delete", left_tile])
    args.extend(per_eye_args)
    args.append(")")
    # Remove original, repack.
    args.extend(["-delete", "0", append])
    return args


MPO_FRAME2_PREFIX = "variety_mpo_frame2_"


def _jpeg_segments(data):
    """Yield (marker, offset, length) for the segments before the image data."""
    if data[:2] != b"\xff\xd8":
        return
    offset = 2
    while offset + 4 <= len(data) and data[offset] == 0xFF:
        marker = data[offset + 1]
        if marker in (0xDA, 0xD9):
            return
        length = struct.unpack_from(">H", data, offset + 2)[0]
        if length < 2 or offset + 2 + length > len(data):
            return
        yield marker, offset, length
        offset += 2 + length


def mpo_second_frame_bytes(data):
    """Return the bytes of the second picture of an MPO, or None.

    The MP Index IFD of the first picture's MPF segment (CIPA DC-007, section
    5.2.3) lists every picture's size and its offset from the MP endian field.
    The second picture is cut out of the file as it is, not decoded.
    """
    for marker, offset, length in _jpeg_segments(data):
        if marker != 0xE2 or length < 14 or data[offset + 4 : offset + 8] != b"MPF\x00":
            continue
        tiff = offset + 8
        endian = data[tiff : tiff + 2]
        if endian == b"II":
            bo = "<"
        elif endian == b"MM":
            bo = ">"
        else:
            return None
        ifd = tiff + struct.unpack_from(bo + "I", data, tiff + 4)[0]
        fields = struct.unpack_from(bo + "H", data, ifd)[0]
        count = None
        entries = None
        for at in range(ifd + 2, ifd + 2 + fields * 12, 12):
            tag, typ, n = struct.unpack_from(bo + "HHI", data, at)
            if tag == 0xB001 and typ == 4 and n == 1:
                count = struct.unpack_from(bo + "I", data, at + 8)[0]
            elif tag == 0xB002 and typ == 7:
                entries = tiff + struct.unpack_from(bo + "I", data, at + 8)[0]
        if not count or count < 2 or entries is None:
            return None
        _attr, size, start = struct.unpack_from(bo + "III", data, entries + 16)
        if size == 0 or start == 0:
            return None
        start += tiff
        if start + size > len(data) or data[start : start + 2] != b"\xff\xd8":
            return None
        return data[start : start + size]
    return None


def extract_mpo_second_frame(path):
    """Extract the second picture of an MPO file to a temp file.

    ImageMagick reads a real two-picture MPO as a single frame, so the
    second eye must be taken out in Python.  The picture's bytes are copied
    as they are, so the eye is not recompressed.  Returns the temp file
    path, or None if the file does not contain two pictures.  The caller
    removes the file with cleanup_mpo_temp once ImageMagick has run.
    """
    try:
        with open(path, "rb") as f:
            data = f.read()
        second = mpo_second_frame_bytes(data)
        if second is None:
            logger.warning(lambda: "MPO %s does not hold two pictures" % path)
            return None
        fd, tmp = tempfile.mkstemp(suffix=".jpg", prefix=MPO_FRAME2_PREFIX)
        with os.fdopen(fd, "wb") as f:
            f.write(second)
        return tmp
    except Exception:
        logger.exception(lambda: "Could not extract second MPO frame from %s" % path)
        return None


def cleanup_mpo_temp(cmd_args):
    """Remove the second-picture temp files named in an ImageMagick command."""
    for arg in cmd_args:
        if isinstance(arg, str) and os.path.basename(arg).startswith(MPO_FRAME2_PREFIX):
            Util.safe_unlink(arg)


# The repacked wallpaper is one JPEG holding both views side by side, left
# first, each at full size: the JPS stereoscopic descriptor says so (APP3
# "_JPSJPS_": media type 1 stereoscopic, layout 2 side by side, flags bit 2
# the left view first, no half width or half height).
JPS_DESCRIPTOR = b"_JPSJPS_" + struct.pack(">H", 4) + bytes([0, 0x04, 2, 1]) + struct.pack(">H", 0)


def mark_side_by_side(path):
    """Mark a repacked JPEG as a side-by-side pair, left first.

    Writes the JPS descriptor after the JFIF/Exif segments and the layout to
    Xmp.variety.stereo, so a viewer that reads either knows the file is a pair.
    """
    try:
        with open(path, "rb") as f:
            data = f.read()
        if data[:2] != b"\xff\xd8":
            return False
        insert = 2
        for marker, offset, length in _jpeg_segments(data):
            if marker == 0xE3 and data[offset + 4 : offset + 12] == b"_JPSJPS_":
                return True
            if marker in (0xE0, 0xE1):
                insert = offset + 2 + length
            else:
                break
        segment = b"\xff\xe3" + struct.pack(">H", len(JPS_DESCRIPTOR) + 2) + JPS_DESCRIPTOR
        with open(path, "wb") as f:
            f.write(data[:insert] + segment + data[insert:])
        Util.write_metadata(path, {"stereo": SBS_LEFT_FIRST})
        return True
    except Exception:
        logger.exception(lambda: "Could not mark %s as a stereo pair" % path)
        return False


def finish_stereo_command(cmd_args, source, target):
    """After an ImageMagick command ran: drop the MPO temp file and, when the
    source was a pair, mark the repacked output as side by side, left first."""
    cleanup_mpo_temp(cmd_args)
    if os.path.exists(target) and needs_per_eye_processing(get_stereo_layout(source)):
        mark_side_by_side(target)


def has_side_by_side_mark(path):
    """True if the JPEG carries the JPS descriptor written by mark_side_by_side."""
    with open(path, "rb") as f:
        data = f.read(65536)
    for marker, offset, length in _jpeg_segments(data):
        if marker == 0xE3 and data[offset + 4 : offset + 12] == b"_JPSJPS_":
            return data[offset + 4 : offset + 4 + len(JPS_DESCRIPTOR)] == JPS_DESCRIPTOR
    return False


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
