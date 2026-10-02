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

import json
import logging
import os
import random
import time

import bs4
import requests

from variety.Stereo import SBS_LEFT_FIRST, SBS_RIGHT_FIRST
from variety.plugins.downloaders.SimpleDownloader import SimpleDownloader
from variety.Util import USER_AGENT, Util, _

logger = logging.getLogger("variety")

random.seed()

API_URL = "https://commons.wikimedia.org/w/api.php"

# Categories with a known stereo layout.  The two side-by-side categories
# are the default-on candidate per the research note
# (sparky-os/notes/variety-stereo-sources.md): clear licences, stable API,
# direct URLs, layout known per category.
STEREO_CATEGORIES = [
    ("Category:Stereoscopic 3D files (side-by-side parallel)", SBS_LEFT_FIRST),
    ("Category:Stereoscopic 3D files (side-by-side crosseye)", SBS_RIGHT_FIRST),
]

# Wikimedia asks for a descriptive User-Agent.  Variety's default already names
# the app; we add the contact purpose for the Commons API.
COMMONS_HEADERS = {"User-Agent": USER_AGENT + " (fetching stereo photos from Wikimedia Commons)"}

CACHE_FILE = ".stereo_listing_cache.json"
CACHE_MAX_AGE = 86400  # 24 hours: the research note says fetch listings at most daily.

ACCEPTED_MIMES = ("image/jpeg", "image/png")


class WikimediaCommonsStereoDownloader(SimpleDownloader):
    DESCRIPTION = _("Wikimedia Commons Stereo Photos")

    @classmethod
    def get_info(cls):
        return {
            "name": "WikimediaCommonsStereoDownloader",
            "description": WikimediaCommonsStereoDownloader.DESCRIPTION,
            "author": "Peter Levi",
            "version": "0.1",
        }

    def get_description(self):
        return WikimediaCommonsStereoDownloader.DESCRIPTION

    def get_source_type(self):
        return "wikicommons-stereo"

    def get_source_name(self):
        return "Wikimedia Commons Stereo"

    def get_folder_name(self):
        return "wikimedia_commons_stereo"

    def get_source_location(self):
        return API_URL

    def get_default_throttling(self):
        from variety.plugins.downloaders.ImageSource import Throttling

        return Throttling(max_downloads_per_hour=20, max_queue_fills_per_hour=4)

    def fill_queue(self):
        logger.info(lambda: "Filling Wikimedia Commons stereo queue")

        cached = self._load_cache()
        if cached is not None:
            random.shuffle(cached)
            return cached

        queue = []
        for category, layout in STEREO_CATEGORIES:
            items = self._fetch_category(category, layout)
            if items is None:
                # 429 or error: stop the fill, use what we have.
                break
            queue.extend(items)
            time.sleep(1)

        self._save_cache(queue)
        random.shuffle(queue)
        return queue

    def _cache_path(self):
        if self.target_folder:
            return os.path.join(self.target_folder, CACHE_FILE)
        return os.path.join(os.path.expanduser("~"), ".variety", CACHE_FILE)

    def _load_cache(self):
        try:
            path = self._cache_path()
            if not os.path.exists(path):
                return None
            age = time.time() - os.path.getmtime(path)
            if age > CACHE_MAX_AGE:
                return None
            with open(path) as f:
                return json.load(f)
        except Exception:
            return None

    def _save_cache(self, queue):
        try:
            path = self._cache_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                json.dump(queue, f)
        except Exception:
            logger.exception(lambda: "Could not save Commons stereo cache")

    def _fetch_category(self, category, layout):
        """Fetch file members of a Commons category and build queue items.

        Returns a list of items, or None on 429/error to signal the caller
        to stop the fill.
        """
        hexsort = "".join(random.choice("0123456789abcdef") for _ in range(14))
        params = (
            "?action=query"
            + "&generator=categorymembers"
            + "&gcmtitle="
            + category
            + "&gcmtype=file"
            + "&gcmlimit=50"
            + "&gcmsort=timestamp"
            + "&gcmstarthexsortkey="
            + hexsort
            + "&prop=imageinfo"
            + "&iiprop=url|size|mime|extmetadata"
            + "&iiextmetadatafilter=LicenseShortName|UsageTerms|LicenseUrl|Artist|AttributionRequired"
            + "&format=json"
        )
        url = API_URL + params

        try:
            data = Util.fetch_json(url, headers=COMMONS_HEADERS)
        except requests.exceptions.HTTPError as e:
            resp = e.response
            if resp is not None and resp.status_code == 429:
                retry_after = resp.headers.get("Retry-After", "60")
                try:
                    wait = int(retry_after)
                except ValueError:
                    wait = 60
                logger.warning(
                    lambda: "Wikimedia Commons returned 429, backing off %d seconds" % wait
                )
                time.sleep(wait)
                return None
            logger.exception(lambda: "Could not fetch Wikimedia Commons category: " + category)
            return None
        except Exception:
            logger.exception(lambda: "Could not fetch Wikimedia Commons category: " + category)
            return None

        return self._parse_category(data, layout)

    @staticmethod
    def _parse_category(data, layout):
        """Parse the API response into queue items.

        Each item is [origin_url, image_url, extra_metadata] with the stereo
        layout and licence/author metadata for attribution.
        """
        queue = []
        pages = data.get("query", {}).get("pages", {})
        for page in pages.values():
            try:
                info = page.get("imageinfo", [None])[0]
                if not info:
                    continue

                mime = info.get("mime", "")
                if mime not in ACCEPTED_MIMES:
                    continue

                image_url = info.get("url", "")
                if not image_url:
                    continue

                width = info.get("width", 0)
                height = info.get("height", 0)
                if width < 640 or height < 240:
                    continue

                if width < 1.5 * height:
                    continue

                origin_url = "https://commons.wikimedia.org/wiki/" + page.get("title", "").replace(
                    " ", "_"
                )

                extra = {"stereo": layout, "sourceType": "wikicommons-stereo"}

                em = info.get("extmetadata", {})
                license_name = em.get("LicenseShortName", {}).get("value", "")
                if license_name:
                    extra["extraData"] = {"license": license_name}

                license_url = em.get("LicenseUrl", {}).get("value", "")
                if license_url:
                    if "extraData" not in extra:
                        extra["extraData"] = {}
                    extra["extraData"]["licenseUrl"] = license_url

                usage_terms = em.get("UsageTerms", {}).get("value", "")
                if usage_terms:
                    if "extraData" not in extra:
                        extra["extraData"] = {}
                    extra["extraData"]["usageTerms"] = usage_terms

                artist_html = em.get("Artist", {}).get("value", "")
                if artist_html:
                    artist = bs4.BeautifulSoup(artist_html, "lxml").get_text(strip=True)
                    if artist:
                        extra["author"] = artist

                queue.append([origin_url, image_url, extra])
            except Exception:
                logger.exception(lambda: "Could not parse a Commons category member")

        return queue

    def download_queue_item(self, queue_item):
        origin_url, image_url, extra_metadata = queue_item
        return self.save_locally(origin_url, image_url, extra_metadata=extra_metadata)
