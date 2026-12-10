#!/usr/bin/python3
# Created by Daniel Ramos (Capitain Jack) 2026/12/10
# Copyright 2026 under the GNU GPL3 License
"""Variety's word for a picture of a flat source (rows 677 and 676, continuation 5): a source of flat pictures (Bing,
NASA's picture of the day, Earth View, Unsplash, Wallhaven, ArtStation) saves its downloads with the word "mono", in the
file's own metadata (Xmp.variety.stereo) or, where Variety cannot write into the file, its sidecar; a file with a mark of
its own and a stereo source's layout are left as they are, and a source that does not know (a feed) writes no word.
Each picture is saved by the source's own code (DefaultDownloader.save_locally) with Util.request answering from a
local picture: no network. Continuation 6: the word, once, for the pictures Variety downloaded from those sources before
it wrote the word (Stereo.write_flat_words)."""
import io
import os
import shutil
import struct
import tempfile
import unittest
import zlib

from PIL import Image

import importlib
import inspect
import json
import pkgutil

import variety.plugins.builtin.downloaders as builtin_downloaders
from variety.Stereo import FLAT_SOURCE_TYPES, MONO, get_stereo_layout, sidecar_stereo_word, write_flat_words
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



MARKER = ".variety_download_folder"  # VarietyWindow.DL_FOLDER_FILE


class TestFlatWordForEarlierDownloads(unittest.TestCase):
    """Variety's earlier downloads from its flat sources get the word once (rows 677 and 676, continuation 6), by the
    rule new downloads follow, where each file's record is: the sidecar Variety 0.9.2-1+stereo3d2 wrote (its XMP write
    failed), or the file's own metadata."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        with open(os.path.join(self.dir, MARKER), "w") as f:
            f.write("2026-11-01 10:00:00")

    def download(self, folder, name, data, sidecar=None, xmp=None):
        os.makedirs(os.path.join(self.dir, folder), exist_ok=True)
        path = os.path.join(self.dir, folder, name)
        with open(path, "wb") as f:
            f.write(data)
        if sidecar is not None:
            with open(path + ".metadata.json", "w", encoding="utf8") as f:
                json.dump(sidecar, f)
        if xmp is not None:
            self.assertTrue(Util.write_metadata(path, xmp))
        return path

    def sidecar(self, path):
        with open(path + ".metadata.json", encoding="utf8") as f:
            return json.load(f)

    def test_the_flat_source_types_are_the_flat_downloaders(self):
        # every downloader with flat_source = True records one of FLAT_SOURCE_TYPES, and nothing else is in it
        from variety.plugins.builtin.downloaders.ArtStationSource import ArtStationSource
        from variety.plugins.builtin.downloaders.WallhavenSource import WallhavenSource

        sources_of = {"WallhavenDownloader": WallhavenSource, "WallhavenLegacyDownloader": WallhavenSource,
                      "ArtStationDownloader": ArtStationSource}
        found = set()
        for info in pkgutil.iter_modules(builtin_downloaders.__path__):
            module = importlib.import_module(builtin_downloaders.__name__ + "." + info.name)
            for name, cls in inspect.getmembers(module, inspect.isclass):
                if cls.__module__ != module.__name__ or not getattr(cls, "flat_source", False):
                    continue
                source = sources_of[name]() if name in sources_of else cls()
                found.add(source.get_source_type())
        self.assertEqual(found, set(FLAT_SOURCE_TYPES))

    def test_earlier_downloads_get_the_word_where_their_record_is(self):
        record = {"sourceType": "bing", "sourceName": "Bing", "sourceURL": "https://www.bing.com/x", "imageURL": "u"}
        in_sidecar = self.download("Bing", "Old_3440x1440.jpg", jpeg(), sidecar=record)
        before = open(in_sidecar, "rb").read()
        in_xmp = self.download("nasa_apod", "Old_apod.jpg", jpeg(), xmp={"sourceType": "apod", "sourceName": "APOD"})
        feed = self.download("reddit_x", "Feed.jpg", jpeg(), sidecar={"sourceType": "reddit"})
        stereo = self.download("Bing", "Said_pair.jpg", jpeg(3840, 1080), sidecar=dict(record, stereo="sideBySideLeftFirst"))
        marked = self.download("Bing", "Own_mark.pns", png_with_ster(), sidecar=record)
        unknown = self.download("Bing", "No_record.jpg", jpeg())
        looked, written = write_flat_words(self.dir, MARKER)
        self.assertEqual((looked, written), (6, 2))
        # the sidecar that holds the record gets the word, every other key kept; the picture is not touched
        self.assertEqual(self.sidecar(in_sidecar), dict(record, stereo=MONO))
        self.assertEqual(open(in_sidecar, "rb").read(), before)
        # a record in the file's own metadata gets it there
        self.assertEqual((Util.read_metadata(in_xmp) or {}).get("stereo"), MONO)
        self.assertFalse(os.path.exists(in_xmp + ".metadata.json"))
        # a source that does not know, a stereo source's word, a file's own mark, a file with no record: left
        self.assertNotIn("stereo", self.sidecar(feed))
        self.assertEqual(self.sidecar(stereo)["stereo"], "sideBySideLeftFirst")
        self.assertNotIn("stereo", self.sidecar(marked))
        self.assertFalse(os.path.exists(unknown + ".metadata.json"))
        self.assertNotIn("stereo", Util.read_metadata(unknown) or {})
        # a second run finds every word in place
        self.assertEqual(write_flat_words(self.dir, MARKER), (6, 0))

    def test_a_folder_variety_did_not_make_is_not_read(self):
        path = self.download("Bing", "Old.jpg", jpeg(), sidecar={"sourceType": "bing"})
        os.unlink(os.path.join(self.dir, MARKER))
        self.assertEqual(write_flat_words(self.dir, MARKER), (0, 0))
        self.assertNotIn("stereo", self.sidecar(path))
        self.assertEqual(write_flat_words(os.path.join(self.dir, "missing"), MARKER), (0, 0))


if __name__ == "__main__":
    unittest.main()
