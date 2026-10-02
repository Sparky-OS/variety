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
import random
import time

from variety.Stereo import SBS_LEFT_FIRST, SBS_RIGHT_FIRST
from variety.plugins.downloaders.SimpleDownloader import SimpleDownloader
from variety.Util import USER_AGENT, Util, _

logger = logging.getLogger("variety")

random.seed()

API_URL = "https://commons.wikimedia.org/w/api.php"

# Categories with a known stereo layout. The two side-by-side categories
# are the default-on candidate per the research note
# (sparky-os/notes/variety-stereo-sources.md): clear licences, stable API,
# direct URLs, layout known per category.
STEREO_CATEGORIES = [
    ("Category:Stereoscopic 3D files (side-by-side parallel)", SBS_LEFT_FIRST),
    ("Category:Stereoscopic 3D files (side-by-side crosseye)", SBS_RIGHT_FIRST),
]

# Wikimedia asks for a descriptive User-Agent. Variety's default already names
# the app; we add the contact purpose for the Commons API.
COMMONS_HEADERS = {"User-Agent": USER_AGENT + " (fetching stereo photos from Wikimedia Commons)"}


class WikimediaCommonsStereoDownloader(SimpleDownloader):
    DESCRIPTION = _("Wikimedia Commons Stereo Photos")

    @classmethod
    def get_info(cls):
        return {
            "name": "WikimediaCommonsStereoDownloader",
            "description": WikimediaCommonsStereoDownloader.DESCRIPTION,
            "author": "Variety contributors",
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

        queue = []
        for category, layout in STEREO_CATEGORIES:
            items = self._fetch_category(category, layout)
            queue.extend(items)
            time.sleep(1)

        random.shuffle(queue)
        return queue

    def _fetch_category(self, category, layout):
        """Fetch file members of a Commons category and build queue items."""
        params = (
            "?action=query"
            "&generator=categorymembers"
            "&gcmtitle=%s" % category + "&gcmtype=file"
            "&gcmlimit=50"
            "&prop=imageinfo"
            "&iiprop=url|size|mime|extmetadata"
            "&iiextmetadatafilter=LicenseShortName|UsageTerms|Artist"
            "&format=json"
        )
        url = API_URL + params

        try:
            data = Util.fetch_json(url, headers=COMMONS_HEADERS)
        except Exception:
            logger.exception(lambda: "Could not fetch Wikimedia Commons category: " + category)
            return []

        return self._parse_category(data, layout)

    @staticmethod
    def _parse_category(data, layout):
        """Parse the API response into queue items.

        Each item is (origin_url, image_url, extra_metadata) with the stereo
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
                if not mime.startswith("image/"):
                    continue

                image_url = info.get("url", "")
                if not image_url:
                    continue

                width = info.get("width", 0)
                height = info.get("height", 0)
                if width < 640 or height < 240:
                    continue

                origin_url = "https://commons.wikimedia.org/wiki/" + page.get("title", "").replace(
                    " ", "_"
                )

                extra = {"stereo": layout, "sourceType": "wikicommons-stereo"}

                em = info.get("extmetadata", {})
                license_name = em.get("LicenseShortName", {}).get("value", "")
                if license_name:
                    extra["extraData"] = {"license": license_name}

                artist_html = em.get("Artist", {}).get("value", "")
                if artist_html:
                    import bs4

                    artist = bs4.BeautifulSoup(artist_html, "lxml").get_text(strip=True)
                    if artist:
                        extra["author"] = artist

                usage_terms = em.get("UsageTerms", {}).get("value", "")
                if usage_terms:
                    if "extraData" not in extra:
                        extra["extraData"] = {}
                    extra["extraData"]["usageTerms"] = usage_terms

                queue.append((origin_url, image_url, extra))
            except Exception:
                logger.exception(lambda: "Could not parse a Commons category member")

        return queue

    def download_queue_item(self, queue_item):
        origin_url, image_url, extra_metadata = queue_item
        return self.save_locally(origin_url, image_url, extra_metadata=extra_metadata)
