"""Settings: DEFAULTS, overridden by ~/.config/thinksmart-client/config.json.

The file holds only what belongs to this device or its user (ids, settings changed on the page or
by voice), never copies of the defaults, so a client update can change a default."""
import fcntl
import json
import logging
import os
import pathlib
import tempfile
import uuid

log = logging.getLogger(__name__)

PATH = pathlib.Path.home() / '.config' / 'thinksmart-client' / 'config.json'
_LOCK_PATH = PATH.with_name('.config.lock')

DEFAULTS = {
    'hub_ws': 'ws://127.0.0.1:16689/xiaozhi/v1/',
    'hub_http': 'http://127.0.0.1:16688',
    'token': 'test-token',
    'device_id': '',      # filled from the Wi-Fi MAC; the hub remembers the model per device id
    'client_id': '',
    # sherpa-onnx keywords: pinyin initials/finals with tones, then @label
    # 2026-10-31: renamed 小二 -> 小麦. Tested with 10 edge-tts voices x 3 speeds: 小麦小麦 and
    # 哈喽小麦 30/30 each, no false wakes on 20 confusable sentences x 10 voices (小麦色, 小卖部,
    # 晓梅...). 小麦 alone woke on nearly every sentence containing it. 小麦同学 added the same day:
    # 30/30, the other two unchanged, 1/10 false wake on 小美同学. 你好小麦 left out: 你好小妹 woke it
    # 8-9/10 at any threshold (the model can't tell 麦 from 妹 there).
    'wake_words': ['n ǐ h ǎo x iǎo zh ì @你好小智'],
    'kws_score': 2.0,
    'kws_threshold': 0.25,
    # beam width: with 2 a keyword easily loses its path before it is finished (哈喽阿满 woke only
    # 6/30, 你好小二 25/30 instead of 30/30); 8 costs ~6% more decoding CPU, only while there is sound
    'kws_paths': 8,
    # digital gain in front of the wake word model (not its quiet gate): it misses more at low
    # levels; with 10 dB eval/wake missed 15% -> 7% at -30 dBFS, 39% -> 32% across the room
    'kws_gain_db': 10,
    # second look at each wake word hit (wake_verify.py): 'hub' asks the hub's speech recogniser
    # whether the wake word is really there, '' trusts the wake word model. Off for now: the hub
    # takes 2-2.5 s here, which delays the answer to "小麦小麦今天天气怎么样" said in one go by ~4 s
    'wake_verify': '',
    'follow_up_seconds': 10,   # after a reply: keep listening this long for a follow-up (0: don't)
    'wake_sound': 'zai',       # what a wake answers with: 'zai' (the chime and 在), 'chime', 'off'
    'port': 8090,
    'brightness': 100,    # the screen's 0-100, set on the page or by voice (no automatic brightness: the user asked)
    # blank this long after the last touch or conversation (device.SCREEN_OFF_MINUTES); off: never
    'screen_off': {'enabled': True, 'minutes': 5},
    # The low-brightness clock shown instead of a black screen. It follows the room light up to
    # max_level; 0 means stay at the panel's dim hardware floor. The overlay reads this through
    # /api/display, while idle-blanker.py owns the backlight.
    'clock': {
        'enabled': True,
        'style': 'flip',
        'max_level': 18,
        'show_date': True,
        'show_weekday': True,
        'show_lunar': True,
        'show_seconds': False,
        'hour24': True,
        'pixel_shift': True,
    },
    # Home-dock visibility only. Static apps.json stays the catalogue/default order and the
    # services for hidden apps keep running. XiaoZhi and Settings cannot be hidden.
    'hidden_apps': [],
    'alarm_volume': 70,   # countdowns, alarms and reminders ring at this, whatever the device volume (alarms.py)
    'alarm_tone': 'coffee',   # alarms.TONES
    'bluetooth': True,    # the Bluetooth speaker switch (bt.py): off powers the adapter down
}

CLOCK_STYLES = ('modern', 'classic', 'flip')
CLOCK_BOOL_KEYS = ('enabled', 'show_date', 'show_weekday', 'show_lunar', 'show_seconds', 'hour24', 'pixel_shift')
HIDEABLE_APPS = ('clock', 'music', 'focus', 'messages', 'server', 'tutor')


def normalize_clock(setting, changes=None):
    """A complete, valid clock card setting. Unknown keys are ignored; bad values raise ValueError."""
    source = setting if isinstance(setting, dict) else {}
    patch = changes if isinstance(changes, dict) else {}
    out = {k: DEFAULTS['clock'][k] for k in DEFAULTS['clock']}
    out.update({k: source[k] for k in out if k in source})
    out.update({k: patch[k] for k in out if k in patch})
    for key in CLOCK_BOOL_KEYS:
        if type(out[key]) is not bool:
            raise ValueError(f'clock.{key} must be true or false')
    if out['style'] not in CLOCK_STYLES:
        raise ValueError(f'未知的时钟样式：{out["style"]!r}')
    level = out['max_level']
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 60:
        raise ValueError('常显时钟亮度上限需为 0 到 60 的整数')
    return out


def normalize_hidden_apps(value):
    if not isinstance(value, list):
        raise ValueError('hidden_apps must be a list')
    if any(not isinstance(item, str) for item in value):
        raise ValueError('应用标识必须是文字')
    unknown = sorted(set(value) - set(HIDEABLE_APPS))
    if unknown:
        raise ValueError(f'不能隐藏这个应用：{unknown[0]}')
    return [app for app in HIDEABLE_APPS if app in value]


def _mac():
    for iface in ('wlan0', 'eth0', 'end0'):
        try:
            return pathlib.Path(f'/sys/class/net/{iface}/address').read_text().strip()
        except OSError:
            continue
    return ''


def load():
    cfg = dict(DEFAULTS)
    try:
        if PATH.is_symlink():
            raise OSError(f'refusing symlink config: {PATH}')
        loaded = json.loads(PATH.read_text(encoding='utf-8'))
        if not isinstance(loaded, dict):
            raise ValueError(f'config must be a JSON object: {type(loaded).__name__}')
        cfg.update(loaded)
    except FileNotFoundError:
        pass
    except (ValueError, TypeError, OSError):
        log.error('%s is not valid JSON, using defaults', PATH)
    changed = False
    if not cfg['device_id']:
        cfg['device_id'], changed = _mac() or uuid.uuid4().hex[:12], True
    if not cfg['client_id']:
        cfg['client_id'], changed = str(uuid.uuid4()), True
    if changed:
        save(device_id=cfg['device_id'], client_id=cfg['client_id'])
    return cfg


def save(**values):
    """Store these keys in the user file, keeping whatever else it has."""
    PATH.parent.mkdir(parents=True, exist_ok=True)
    if PATH.is_symlink():
        raise OSError(f'refusing symlink config: {PATH}')
    lock_path = PATH.with_name('.config.lock')
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        mode = 0o644
        try:
            st = os.lstat(PATH)
            if st.st_mode & 0o777:
                mode = st.st_mode & 0o777
            with open(PATH, 'r', encoding='utf-8') as f:
                data = json.loads(f.read())
            if not isinstance(data, dict):
                data = {}
        except (FileNotFoundError, ValueError, OSError):
            data = {}
        data.update(values)
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        tmp_fd, tmp_name = tempfile.mkstemp(dir=PATH.parent, prefix='.config.', suffix='.tmp')
        try:
            try:
                os.fchmod(tmp_fd, mode)
            except OSError:
                pass
            with os.fdopen(tmp_fd, 'w', encoding='utf-8') as tf:
                tf.write(payload)
                tf.flush()
                os.fsync(tf.fileno())
            os.replace(tmp_name, PATH)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        try:
            dfd = os.open(PATH.parent, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)
