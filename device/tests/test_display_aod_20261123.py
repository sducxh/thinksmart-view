import asyncio
import json
import pathlib
import tempfile
import unittest

from thinksmart_display import DisplayControl, normalize_settings


class DisplaySettingsTests(unittest.TestCase):
    def test_monitor_subpage_cache_key_keeps_settings_path(self):
        source = pathlib.Path(__file__).resolve().parent.parent.joinpath('monitor/home_overlay.js').read_text(encoding='utf-8')
        self.assertIn("u.origin + (u.pathname === '/settings' ? '/settings' : '/')", source)
        self.assertIn("openSub(MON + '/settings', 'display-settings')", source)
        settings = pathlib.Path(__file__).resolve().parent.parent.joinpath('monitor/settings.html').read_text(encoding='utf-8')
        self.assertIn("postMessage({ts:'sub',cmd:'ready'}", settings)
        self.assertIn('id="home"', settings)
        self.assertIn('id="chimeStartBtn"', settings)
        self.assertIn('id="chimeEndBtn"', settings)
        self.assertIn('id="chimeMode"', settings)
        self.assertIn('id="dimVeil"', settings)
        self.assertIn('id="timeModal"', settings)
        self.assertIn('id="services"', settings)
        self.assertIn('id="showLunar"', settings)
        self.assertIn('value="flip"', settings)
        self.assertLess(settings.index('id="home"'), settings.index('id="cState"'))
        home_source = pathlib.Path(__file__).resolve().parent.parent.joinpath('home/thinksmart-home.py').read_text(encoding='utf-8')
        self.assertIn("f'现在时间 {now.hour}点整'", home_source)
        self.assertIn('_prewarm_hourly_voices', home_source)

    def test_display_tile_uses_short_subtitle(self):
        device = pathlib.Path(__file__).resolve().parent.parent
        apps = (device / 'home/apps.json').read_text(encoding='utf-8')
        self.assertIn('"sub": "亮度 · 时钟"', apps)

    def test_flip_clock_uses_split_flap_animation_and_balanced_colon(self):
        source = pathlib.Path(__file__).resolve().parent.parent.joinpath('monitor/home_overlay.js').read_text(encoding='utf-8')
        self.assertIn('flip-flap', source)
        self.assertIn('@keyframes tsFlipTop', source)
        self.assertIn('@keyframes tsFlipBottom', source)
        self.assertIn('@keyframes tsFlipTopShade', source)
        self.assertIn('i:first-child{top:33%', source)
        self.assertIn('i:last-child{top:67%', source)
        self.assertIn('flip-pair{display:flex;align-items:center;gap:12px}', source)
        self.assertIn('flip-unit:before', source)
        self.assertIn('height:2px;background:linear-gradient(180deg,#080a0d', source)
        self.assertIn("digits['second-tens'] = ss[0]", source)
        self.assertIn("digits['second-ones'] = ss[1]", source)
        self.assertIn('a-date-main{font-size:36px', source)
        self.assertIn('api/home/calendar?ym=', source)
        self.assertIn('paintFlip(', source)

    def test_airplay_waits_for_avahi_and_installer_unmasks_it(self):
        device = pathlib.Path(__file__).resolve().parent.parent
        airplay = (device / 'system/thinksmart-airplay.py').read_text(encoding='utf-8')
        installer = (device / 'install.sh').read_text(encoding='utf-8')
        diagnose = (device / 'diagnose-wake.sh').read_text(encoding='utf-8')
        self.assertIn('def avahi_ready()', airplay)
        self.assertIn('AirPlay paused to protect the microphone', airplay)
        self.assertIn('dnssd_failed = True', airplay)
        self.assertIn('AirPlay paused to protect microphone audio', airplay)
        self.assertIn('systemctl unmask avahi-daemon.service', installer)
        self.assertIn('avahi-daemon.service 未运行', diagnose)

    def test_old_display_json_gets_compatible_defaults(self):
        cfg = normalize_settings({'auto': False})
        self.assertEqual(cfg['display']['dim_veil'], 25)
        self.assertTrue(cfg['aod']['enabled'])
        self.assertTrue(cfg['aod']['show_lunar'])
        self.assertEqual(cfg['aod']['max_level'], 28)
        self.assertTrue(cfg['chime']['enabled'] is False)

    def test_strict_validation_rejects_bad_values(self):
        with self.assertRaises(ValueError):
            normalize_settings({'aod': {'max_level': 101}}, strict=True)
        with self.assertRaises(ValueError):
            normalize_settings({'chime': {'start': '25:00'}}, strict=True)
        with self.assertRaises(ValueError):
            normalize_settings({'chime': {'weekdays': []}}, strict=True)

    def test_settings_round_trip_and_aod_state(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            (root / 'mode').write_text(json.dumps({'auto': True, 'anchor': 50}), encoding='utf-8')
            (root / 'hint').write_text(json.dumps({'brightness': 50, 'idle': 180}), encoding='utf-8')
            (root / 'backlight').write_text('2000\n', encoding='utf-8')
            control = DisplayControl(mode=root / 'mode', hint=root / 'hint', als=root / 'als',
                                     backlight=root / 'backlight', aod=root / 'aod',
                                     wake_request=root / 'wake')
            (root / 'aod').write_text('1\n', encoding='utf-8')
            snap = control.snapshot()
            self.assertEqual(snap['state'], 'aod')
            self.assertTrue(snap['settings']['aod']['enabled'])
            body = {'display': {'dim_veil': 35}, 'aod': {'style': 'flip', 'show_lunar': False, 'show_seconds': True, 'max_level': 22},
                    'chime': {'enabled': True, 'start': '07:00', 'end': '21:30', 'volume': 42}}
            changed = asyncio.run(control.change_settings(body))
            self.assertEqual(changed['settings']['display']['dim_veil'], 35)
            self.assertEqual(changed['settings']['aod']['style'], 'flip')
            self.assertFalse(changed['settings']['aod']['show_lunar'])
            self.assertEqual(changed['settings']['chime']['volume'], 42)
            self.assertTrue((root / 'mode').read_text().find('flip') >= 0)

    def test_wake_request_is_created(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            async def scenario():
                control = DisplayControl(mode=root / 'mode', hint=root / 'hint', als=root / 'als',
                                         backlight=root / 'backlight', aod=root / 'aod',
                                         wake_request=root / 'wake')
                await control.request_wake()
            asyncio.run(scenario())
            self.assertTrue((root / 'wake').exists())


if __name__ == '__main__':
    unittest.main()
