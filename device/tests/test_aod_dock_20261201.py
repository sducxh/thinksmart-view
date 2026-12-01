#!/usr/bin/env python3
"""Regression checks for the migrated idle clock and configurable home dock."""
import importlib.util
import json
import os
import pathlib
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEVICE = ROOT / 'device'
CLIENT = DEVICE / 'xiaozhi-client'
Kiosk = DEVICE / 'kiosk'

RUNTIME = tempfile.TemporaryDirectory(prefix='ts-aod-test-')
os.environ['XDG_RUNTIME_DIR'] = RUNTIME.name
sys.path[:0] = [str(CLIENT), str(Kiosk)]

from thinksmart_client import config  # noqa: E402
from thinksmart_client.device import HINT_PATH, Screen  # noqa: E402

_idle_spec = importlib.util.spec_from_file_location('idle_blanker', Kiosk / 'idle-blanker.py')
idle_blanker = importlib.util.module_from_spec(_idle_spec)
_idle_spec.loader.exec_module(idle_blanker)


class SettingsTests(unittest.TestCase):
    def test_clock_defaults_and_validation(self):
        clock = config.normalize_clock(None)
        self.assertEqual(clock['style'], 'flip')
        self.assertTrue(clock['show_lunar'])
        changed = config.normalize_clock(clock, {'style': 'classic', 'max_level': 30})
        self.assertEqual(changed['style'], 'classic')
        self.assertEqual(changed['max_level'], 30)
        with self.assertRaises(ValueError):
            config.normalize_clock(clock, {'style': 'unknown'})
        with self.assertRaises(ValueError):
            config.normalize_clock(clock, {'max_level': 61})

    def test_hidden_apps_are_limited_to_optional_tiles(self):
        self.assertEqual(config.normalize_hidden_apps(['music', 'server', 'music']), ['music', 'server'])
        with self.assertRaises(ValueError):
            config.normalize_hidden_apps(['settings'])
        with self.assertRaises(ValueError):
            config.normalize_hidden_apps('music')

    def test_screen_hint_carries_complete_clock(self):
        clock = config.normalize_clock(None, {'style': 'flip', 'show_seconds': True})
        screen = Screen(clock=clock)
        screen.release()
        hint = json.loads(HINT_PATH.read_text(encoding='utf-8'))
        self.assertEqual(hint['clock'], clock)
        screen.set_clock(config.normalize_clock(clock, {'style': 'modern'}))
        self.assertEqual(json.loads(HINT_PATH.read_text(encoding='utf-8'))['clock']['style'], 'modern')

    def test_aod_brightness_has_low_floor_and_cap(self):
        self.assertEqual(idle_blanker.aod_brightness(None, {'max_level': 0}), idle_blanker.AOD_MIN_BRIGHTNESS)
        dark = idle_blanker.aod_brightness(0.1, {'max_level': 18})
        bright = idle_blanker.aod_brightness(100.0, {'max_level': 18})
        self.assertEqual(dark, idle_blanker.AOD_MIN_BRIGHTNESS)
        self.assertGreater(bright, dark)
        self.assertLessEqual(bright, idle_blanker.manual_brightness(18))

    def test_aod_is_exempt_from_xiaozhi_covered_visibility_rule(self):
        overlay = (DEVICE / 'monitor/web/home_overlay.js').read_text(encoding='utf-8')
        self.assertIn('not(#tsAod):not(#tsRotCover)', overlay)
        self.assertIn('body.aod-mode #tsAod.show{visibility:visible!important', overlay)

    def test_clock_has_independent_settings_and_preview(self):
        index = (CLIENT / 'web/v2/index.html').read_text(encoding='utf-8')
        settings = (CLIENT / 'web/v2/settings.js').read_text(encoding='utf-8')
        self.assertLess(index.index('data-sec="study"'), index.index('data-sec="clock"'))
        self.assertIn('<section class="sec" data-sec="clock">', index)
        self.assertIn('id="clockPreview"', index)
        self.assertIn("clock: ['clock', 'chime']", settings)
        self.assertIn('function paintClockPreview()', settings)

    def test_external_aod_wake_resets_idle_timer(self):
        source = (DEVICE / 'kiosk/idle-blanker.py').read_text(encoding='utf-8')
        marker = 'wake("External AOD wake")'
        self.assertIn(marker, source)
        tail = source.split(marker, 1)[1][:180]
        self.assertIn('last_input = time.monotonic()', tail)
        self.assertIn('timeout = idle_timeout', tail)

    def test_app_catalogue_adds_clock_and_applies_hidden(self):
        if sys.version_info < (3, 10):
            self.skipTest('home service uses PEP 604 annotations; run this check on the device Python')
        if 'aiohttp' not in sys.modules:
            aiohttp = types.ModuleType('aiohttp')
            aiohttp.ClientSession = type('ClientSession', (), {})
            aiohttp.web = types.SimpleNamespace(AppKey=lambda *a, **k: a, json_response=lambda *a, **k: None)
            sys.modules['aiohttp'] = aiohttp
        spec = importlib.util.spec_from_file_location('ts_home_test', DEVICE / 'home' / 'thinksmart-home.py')
        home = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(home)
        with tempfile.TemporaryDirectory(prefix='ts-home-test-') as td:
            base = pathlib.Path(td)
            share = base / 'share'
            share.mkdir()
            catalog = json.loads((DEVICE / 'home/web/apps.json').read_text(encoding='utf-8'))
            (share / 'apps.json').write_text(json.dumps(catalog), encoding='utf-8')
            client_cfg = base / 'client.json'
            client_cfg.write_text(json.dumps({'hidden_apps': ['music', 'server']}), encoding='utf-8')
            old_share, old_cfg = home.SHARE, home.CLIENT_CONFIG_PATH
            home.SHARE, home.CLIENT_CONFIG_PATH = share, client_cfg
            try:
                merged = home.app_catalog()
            finally:
                home.SHARE, home.CLIENT_CONFIG_PATH = old_share, old_cfg
        visible = {x['id'] for x in merged['apps'] if not x.get('hidden')}
        hidden = {x['id'] for x in merged['apps'] if x.get('hidden')}
        self.assertIn('clock', visible)
        self.assertIn('settings', visible)
        self.assertEqual(hidden, {'music', 'server', 'study', 'brightness'})


if __name__ == '__main__':
    unittest.main(verbosity=2)
