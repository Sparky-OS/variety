#!/usr/bin/python3
# Created by Daniel Ramos (Capitain Jack) 2026/12/10
# Copyright 2026 under the GNU GPL3 License
"""A refresh never puts an earlier picture back, and never cancels a change (rows 677 and 676, continuation 7).

At its start Variety refreshes the picture the desktop showed (reload_config's threading.Timer(0.1, refresh_wallpaper)).
Refreshes went through do_set_wp's throttle (one call a second, the last call trailing) with the picture captured when
they were asked: a --set handled while Variety started ran first, and the start's refresh, arriving within the second,
ran as the trailing call and put the earlier picture back; and a refresh arriving while a change was pending cancelled
it. Measured in the rig: the pair written, then the earlier picture 0.93 s later. Refreshes now have their own throttle
and read the current picture when they run; load_history, the start's read of the desktop, waits for a set in progress.

The calls go through Variety's own paths (do_set_wp, refresh_wallpaper, the real throttles and threads) on a
VarietyWindow made with __new__, whose steps before the desktop write are stand-ins and whose desktop write is recorded."""
import os
import threading
import time
import unittest

from variety.VarietyWindow import VarietyWindow


class TestStaleRefresh(unittest.TestCase):
    def setUp(self):
        time.sleep(1.1)  # the throttles are the class's: let the previous test's second pass
        w = VarietyWindow.__new__(VarietyWindow)
        w.do_set_wp_lock = threading.Lock()
        w.current = "/pictures/earlier.jpg"
        w.position = 0
        w.used = []
        w.no_effects_on = None
        w.written = []
        w.slow = {}

        class Options:
            change_lock_screen = False
            icon = "Light"

        class Thumbs:
            def mark_active(self, **kw):
                pass

        w.options = Options()
        w.thumbs_manager = Thumbs()
        w.wallpaper_folder = "/nowhere/wallpaper"
        w.config_folder = "/nowhere"
        w.ind = None
        w.write_filtered_wallpaper_origin = lambda f: None
        w.picture_for_wallpaper_type = lambda f: f
        w.apply_auto_rotate = lambda f: f
        w.apply_filters = lambda f, level: f
        w.apply_display_mode = lambda f: (f, None)
        w.apply_quote = lambda f: f
        w.apply_clock = lambda f: f
        w.apply_copyto_operation = lambda f: f
        w.cleanup_old_wallpapers = lambda *a: None
        w.update_indicator = lambda *a, **k: None
        w.save_last_change_time = lambda: None
        w.save_history = lambda: None

        def write(to_set, filename, level, mode, lock_screen=False):
            time.sleep(w.slow.get(filename, 0))
            w.written.append(filename)

        w.set_desktop_wallpaper = write
        self.w = w
        self.access = os.access
        os.access = lambda path, mode: True
        self.addCleanup(setattr, os, "access", self.access)

    def settle(self):
        time.sleep(1.6)  # the trailing calls of both throttles

    def test_a_set_during_the_start_is_not_undone_by_the_start_refresh(self):
        w = self.w
        w.slow["/pictures/pair.pns"] = 0.3
        # the --set handled while Variety starts: the pair is being written, the earlier picture still current
        threading.Thread(target=w.do_set_wp, args=("/pictures/pair.pns",)).start()
        time.sleep(0.05)
        w.refresh_wallpaper()  # the start's refresh
        self.settle()
        self.assertEqual(w.written[-1], "/pictures/pair.pns")
        self.assertNotIn("/pictures/earlier.jpg", w.written)
        self.assertEqual(w.current, "/pictures/pair.pns")

    def test_a_refresh_does_not_cancel_a_pending_change(self):
        w = self.w
        w.do_set_wp("/pictures/b.jpg")  # runs at once
        w.do_set_wp("/pictures/c.jpg")  # within the second: pending, trailing
        w.refresh_wallpaper()  # a refresh in that second
        self.settle()
        self.assertIn("/pictures/c.jpg", w.written)
        self.assertEqual(w.written[-1], "/pictures/c.jpg")
        self.assertEqual(w.current, "/pictures/c.jpg")

    def test_a_refresh_reapplies_the_current_picture(self):
        w = self.w
        w.refresh_wallpaper()
        w.refresh_texts()
        w.refresh_clock()
        self.settle()
        self.assertTrue(w.written)
        self.assertEqual(set(w.written), {"/pictures/earlier.jpg"})

    def test_a_change_is_written(self):
        w = self.w
        w.do_set_wp("/pictures/another.jpg")
        self.assertEqual(w.written, ["/pictures/another.jpg"])
        self.assertEqual(w.current, "/pictures/another.jpg")

    def test_the_start_reads_the_desktop_after_a_set_in_progress(self):
        # load_history reads the desktop's picture under do_set_wp's lock: a set begun before it is finished and read
        # back, so the start's refresh carries the newer picture
        w = self.w
        desktop = {"picture": "/pictures/earlier.jpg"}
        w.get_desktop_wallpaper = lambda: desktop["picture"]
        started = threading.Event()

        def a_set_in_progress():
            with w.do_set_wp_lock:
                started.set()
                time.sleep(0.3)
                desktop["picture"] = "/pictures/pair.pns"
                w.current = "/pictures/pair.pns"

        thread = threading.Thread(target=a_set_in_progress)
        thread.start()
        started.wait(2)
        w.load_history()
        thread.join()
        self.assertEqual(w.current, "/pictures/pair.pns")
        self.assertEqual(w.used[0], "/pictures/pair.pns")


if __name__ == "__main__":
    unittest.main()
