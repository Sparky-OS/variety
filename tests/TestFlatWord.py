#!/usr/bin/python3
# Created by Daniel Ramos (Capitain Jack) 2026/12/10
# Copyright 2026 under the GNU GPL3 License
"""Variety's word for a picture of a flat source (rows 677 and 676, continuation 5): a source of flat pictures (Bing,
NASA's picture of the day, Earth View, Unsplash, Wallhaven, ArtStation) saves its downloads with the word "mono", in the
file's own metadata (Xmp.variety.stereo) or, where Variety cannot write into the file, its sidecar; a file with a mark of
its own and a stereo source's layout are left as they are, and a source that does not know (a feed) writes no word.
Each picture is saved by the source's own code (DefaultDownloader.save_locally) with Util.request answering from a
local picture: no network."""
import io
import os
import shutil
import struct
import tempfile
import unittest
import zlib

from PIL import Image

from variety.Stereo import MONO, get_stereo_layout, sidecar_stereo_word
from variety.Util import Util
from variety.plugins.builtin.downloaders.BingDownloader import BingDownloader
from variety.plugins.builtin.downloaders.EarthviewDownloader import EarthviewDownloader
from variety.plugins.builtin.downloaders.WikimediaCommonsStereoDownloader import WikimediaCommonsStereoDownloader
from variety.plugins.downloaders.DefaultDownloader import DefaultDownloader


def jpeg(width=3440, height=1440):
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (120, 130, 140)).save(buf, "JPEG", quality=80)
    return buf.getvalue()


def png_with_ster(width=3840, height=1080):
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (120, 130, 140)).save(buf, "PNG")
    data = buf.getvalue()
    body = b"sTER" + b"\x01"
    chunk = struct.pack(">I", 1) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    return data[:33] + chunk + data[33:]  # after the signature and IHDR


class Response:
    def __init__(self, data):
        self.data = data

    def iter_content(self, n):
        for i in range(0, len(self.data), n):
            yield self.data[i : i + n]


class TestFlatWord(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.served = jpeg()
        self.request = Util.request
        Util.request = staticmethod(lambda url, **kw: Response(self.served))
        self.addCleanup(setattr, Util, "request", self.request)

    def save(self, source, name="Flat_3440x1440.jpg", extra=None):
        source.target_folder = self.dir
        return source.save_locally("https://example.org/page", "https://example.org/" + name, local_filename=name,
                                   force_download=True, extra_metadata=extra)

    def word(self, path):
        meta = Util.read_metadata(path) or {}
        return meta.get("stereo") or sidecar_stereo_word(path)

    def test_a_flat_source_says_mono(self):
        for source in (BingDownloader(), EarthviewDownloader()):
            path = self.save(source)
            self.assertEqual(self.word(path), MONO, type(source).__name__)
            # the word says one picture: Variety's own processing sees no layout
            self.assertIsNone(get_stereo_layout(path))

    def test_where_the_file_cannot_hold_it_the_sidecar_does(self):
        write = Util.write_metadata

        def refuse(filename, info):
            # as Util.write_metadata does when the file cannot be written: the sidecar JSON
            with open(filename + ".metadata.json", "w", encoding="utf8") as f:
                import json
                json.dump(info, f)
            return False

        Util.write_metadata = staticmethod(refuse)
        self.addCleanup(setattr, Util, "write_metadata", write)
        path = self.save(BingDownloader())
        self.assertEqual(sidecar_stereo_word(path), MONO)

    def test_a_file_with_its_own_mark_keeps_deciding(self):
        self.served = png_with_ster()
        path = self.save(BingDownloader(), name="Pair_3840x1080.pns")
        self.assertNotEqual(self.word(path), MONO)
        self.assertIsNotNone(get_stereo_layout(path))

    def test_a_stereo_source_keeps_its_layout(self):
        path = self.save(WikimediaCommonsStereoDownloader(), name="Pair.jpg", extra={"stereo": "sideBySideRightFirst"})
        self.assertEqual(self.word(path), "sideBySideRightFirst")

    def test_a_source_that_does_not_know_writes_no_word(self):
        self.assertFalse(DefaultDownloader.flat_source)

        class Feed(BingDownloader):
            flat_source = False

        path = self.save(Feed())
        self.assertIsNone(self.word(path))


if __name__ == "__main__":
    unittest.main()
