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

# Categories whose name states the stereo layout of every file in them, so the
# layout needs no guess.  Each file states its own licence and author, which
# are written to the image's metadata for the credit.
STEREO_CATEGORIES = [
    ("Category:Stereoscopic 3D files (side-by-side parallel)", SBS_LEFT_FIRST),
    ("Category:Stereoscopic 3D files (side-by-side crosseye)", SBS_RIGHT_FIRST),
]

# Scans of stereo cards (the Library of Congress and the New York Public Library's
# Robert N. Dennis collection are on Commons too).  A card holds the two views on a
# mount with borders, so the pair only shows right once the mount is trimmed and
# the picture is split in two: `-fuzz 15% -trim +repage -crop 2x1@` per card, left
# view first, with the trim fuzz as the one setting per collection.  Not fetched
# until that trim exists in the per-eye processing.
STEREO_CARD_CATEGORIES = [
    "Category:Stereo cards",
    "Category:Robert N. Dennis collection of stereoscopic views",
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

        # The continue tokens of the last fill carry on from where it stopped;
        # its queue is not reused, so an expired fill does not pile up as duplicates.
        continues = self._load_continues()
        queue = []
        ok = True
        for category, layout in STEREO_CATEGORIES:
            items, cont = self._fetch_category(
                category, layout, continues.get(category)
            )
            if items is None:
                ok = False
                break
            queue.extend(items)
            if cont is not None:
                continues[category] = cont
            else:
                continues.pop(category, None)
            time.sleep(1)

        # Only a complete fill is cached: a 429 on one category would otherwise
        # leave the other category's files alone for a day.
        if queue and ok:
            self._save_cache(queue, continues)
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
                data = json.load(f)
            if isinstance(data, dict):
                return data.get("queue") or None
            return None
        except Exception:
            return None

    def _load_continues(self):
        try:
            path = self._cache_path()
            if not os.path.exists(path):
                return {}
            with open(path) as f:
                data = json.load(f)
            if isinstance(data, dict):
                return dict(data.get("continues", {}))
            return {}
        except Exception:
            return {}

    def _save_cache(self, queue, continues=None):
        try:
            path = self._cache_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                json.dump({"queue": queue, "continues": continues or {}}, f)
        except Exception:
            logger.exception(lambda: "Could not save Commons stereo cache")

    def _fetch_category(self, category, layout, gcmcontinue=None):
        """Fetch one page of file members of a Commons category.

        Returns (items, continue_token).  items is None on 429 or error to
        signal the caller to stop the fill.  continue_token is the API's
        gcmcontinue value for the next page, or None when exhausted.
        """
        params = (
            "?action=query"
            + "&generator=categorymembers"
            + "&gcmtitle="
            + category
            + "&gcmtype=file"
            + "&gcmlimit=50"
            + "&gcmsort=timestamp"
            + "&prop=imageinfo"
            + "&iiprop=url|size|mime|extmetadata"
            + "&iiextmetadatafilter=LicenseShortName|UsageTerms|LicenseUrl|Artist|AttributionRequired"
            + "&format=json"
        )
        if gcmcontinue:
            params += "&gcmcontinue=" + gcmcontinue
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
                wait = min(wait, 300)
                logger.warning(
                    lambda: "Wikimedia Commons returned 429, backing off %d seconds" % wait
                )
                time.sleep(wait)
                return None, None
            logger.exception(lambda: "Could not fetch Wikimedia Commons category: " + category)
            return None, None
        except Exception:
            logger.exception(lambda: "Could not fetch Wikimedia Commons category: " + category)
            return None, None

        cont = data.get("continue", {}).get("gcmcontinue")
        return self._parse_category(data, layout), cont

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
                    artist = bs4.BeautifulSoup(artist_html, "lxml").get_text(" ", strip=True)
                    if artist:
                        # The file page names the author and the licence, so it
                        # is the author link the menu offers.
                        extra["author"] = artist
                        extra["authorURL"] = origin_url

                queue.append([origin_url, image_url, extra])
            except Exception:
                logger.exception(lambda: "Could not parse a Commons category member")

        return queue

    def download_queue_item(self, queue_item):
        origin_url, image_url, extra_metadata = queue_item
        return self.save_locally(origin_url, image_url, extra_metadata=extra_metadata)
