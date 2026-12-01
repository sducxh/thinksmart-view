#!/usr/bin/env python3
"""Guard against duplicate QQ Music AEC readers in the native client process."""
import importlib.util
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
BRIDGE = ROOT / 'device/xiaozhi-client/thinksmart_client/bridge.py'
if not BRIDGE.is_file():
    BRIDGE = pathlib.Path('/opt/thinksmart/client/current/thinksmart_client/bridge.py')


class MusicBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sys.version_info < (3, 10):
            raise unittest.SkipTest('bridge uses PEP 604 annotations')
        spec = importlib.util.spec_from_file_location('music_bridge_test', BRIDGE)
        cls.bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.bridge)

    def test_native_package_is_not_started_by_sitecustomize(self):
        self.assertTrue(self.bridge._is_native_package_argv(['python', '-m', 'thinksmart_client']))
        self.assertFalse(self.bridge._is_native_package_argv(['python', 'thinksmart-client']))

    def test_socket_reader_is_idempotent(self):
        source = BRIDGE.read_text(encoding='utf-8')
        self.assertIn('def _ensure_socket_reader()', source)
        self.assertGreaterEqual(source.count('_ensure_socket_reader()'), 2)
        self.assertIn('if _is_native_package_argv(orig_argv):', source)


if __name__ == '__main__':
    unittest.main(verbosity=2)
