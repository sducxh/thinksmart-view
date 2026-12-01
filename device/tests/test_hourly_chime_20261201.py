#!/usr/bin/env python3
"""Regression checks for the local hourly time announcement."""
import array
import datetime as dt
import importlib.util
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEVICE = ROOT / 'device'
if not (DEVICE / 'home/thinksmart-home.py').is_file():
    HOME_SRC = pathlib.Path('/usr/local/bin/thinksmart-home.py')
    STUDY_SRC = pathlib.Path('/usr/local/bin/thinksmart-study.py')
    CLIENT_SRC = pathlib.Path('/opt/thinksmart/client/current')
else:
    HOME_SRC = DEVICE / 'home/thinksmart-home.py'
    STUDY_SRC = DEVICE / 'study/thinksmart-study.py'
    CLIENT_SRC = DEVICE / 'xiaozhi-client'
RUNTIME = __import__('tempfile').TemporaryDirectory(prefix='ts-chime-test-')


def load_home():
    if sys.version_info < (3, 10):
        raise unittest.SkipTest('home service uses PEP 604 annotations')
    if 'aiohttp' not in sys.modules:
        aiohttp = types.ModuleType('aiohttp')
        aiohttp.ClientSession = type('ClientSession', (), {})
        aiohttp.ClientTimeout = type('ClientTimeout', (), {'__init__': lambda self, **kw: None})
        aiohttp.ClientConnector = type('ClientConnector', (), {})
        aiohttp.TCPConnector = type('TCPConnector', (), {'__init__': lambda self, **kw: None})
        aiohttp.web = types.SimpleNamespace(AppKey=lambda *a, **k: a, json_response=lambda *a, **k: None)
        sys.modules['aiohttp'] = aiohttp
        sys.modules['aiohttp.web'] = aiohttp.web
    spec = importlib.util.spec_from_file_location('ts_home_chime_test', HOME_SRC)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class HourlyChimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = load_home()

    def test_normalize_and_merge(self):
        cfg = self.home.normalize_chime(None)
        self.assertFalse(cfg['enabled'])
        self.assertEqual(cfg['mode'], 'voice')
        merged = self.home.merge_chime(cfg, {'enabled': True, 'start': '07:00', 'end': '23:00',
                                             'weekdays': [1, 2, 3, 4, 5], 'volume': 42,
                                             'media_policy': 'skip'})
        self.assertTrue(merged['enabled'])
        self.assertEqual(merged['weekdays'], [1, 2, 3, 4, 5])
        with self.assertRaises(ValueError):
            self.home.merge_chime(cfg, {'start': '25:00'})
        with self.assertRaises(ValueError):
            self.home.merge_chime(cfg, {'weekdays': []})

    def test_time_window_and_cross_midnight(self):
        cfg = self.home.normalize_chime({'enabled': True, 'start': '08:00', 'end': '22:00'})
        self.assertTrue(self.home.chime_allowed(dt.datetime(2026, 12, 1, 8, 0), cfg))
        self.assertTrue(self.home.chime_allowed(dt.datetime(2026, 12, 1, 21, 59), cfg))
        self.assertFalse(self.home.chime_allowed(dt.datetime(2026, 12, 1, 22, 0), cfg))
        night = self.home.normalize_chime({'enabled': True, 'start': '22:00', 'end': '07:00'})
        self.assertTrue(self.home.chime_allowed(dt.datetime(2026, 12, 1, 23, 0), night))
        self.assertTrue(self.home.chime_allowed(dt.datetime(2026, 12, 1, 6, 59), night))
        self.assertFalse(self.home.chime_allowed(dt.datetime(2026, 12, 1, 12, 0), night))

    def test_weekday_filter(self):
        cfg = self.home.normalize_chime({'enabled': True, 'weekdays': [1, 2, 3, 4, 5]})
        self.assertTrue(self.home.chime_allowed(dt.datetime(2026, 12, 1, 9, 0), cfg))   # Tuesday
        self.assertFalse(self.home.chime_allowed(dt.datetime(2026, 12, 6, 9, 0), cfg))  # Sunday

    def test_chime_volume_changes_pcm_amplitude(self):
        player = self.home.SpeakerClipPlayer
        full = array.array('f', player._get_chime_raw(100))
        quiet = array.array('f', player._get_chime_raw(25))
        self.assertEqual(len(full), len(quiet))
        self.assertGreater(max(map(abs, full)), max(map(abs, quiet)) * 3.5)

    def test_routes_and_settings_proxy_exist(self):
        home = HOME_SRC.read_text(encoding='utf-8')
        study = STUDY_SRC.read_text(encoding='utf-8')
        api = (CLIENT_SRC / 'thinksmart_client/settings_api.py').read_text(encoding='utf-8')
        ui = (CLIENT_SRC / 'web/v2/settings.js').read_text(encoding='utf-8')
        self.assertIn("'/api/home/chime'", home)
        self.assertIn("'/api/home/chime/test'", home)
        self.assertIn("'/api/voice/prepare'", study)
        self.assertIn("source': 'hourly'", home)
        self.assertIn("duck_source", study)
        self.assertIn("'chime': read_chime", api)
        self.assertIn("function paintChime()", ui)
        self.assertIn("data-c=\"test-chime\"", ui)


if __name__ == '__main__':
    unittest.main(verbosity=2)
