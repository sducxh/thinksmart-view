"""Shared display preferences; the existing blanker remains the sole backlight owner."""
import asyncio
import copy
import json
import math
import os
import re
import socket
import stat
import threading
import time
from pathlib import Path

MODE_PATH = Path('/var/lib/thinksmart-monitor/display.json')
HINT_PATH = Path('/run/user/1000/thinksmart-screen.json')
ALS_PATH = Path('/run/user/1000/thinksmart-als.json')
BACKLIGHT_PATH = Path('/sys/class/backlight/backlight/brightness')
MINIMUM, MAXIMUM = 1250, 4095
PREVIEW_SOCKET = Path('/run/user/1000/thinksmart-display.sock')
AOD_FLAG_PATH = Path('/run/user/1000/thinksmart-aod')
# The monitor service has a read-only /run; its StateDirectory is writable and
# idle-blanker reads this same file as the user ubuntu.
WAKE_REQUEST_PATH = MODE_PATH.parent / 'wake-request'
PREVIEW_TTL = 2.0

DEFAULT_SETTINGS = {
    'display': {
        'dim_veil': 25,
    },
    'aod': {
        'enabled': True,
        'style': 'minimal',
        'show_date': True,
        'show_weekday': True,
        'show_lunar': False,
        'show_seconds': False,
        'hour24': True,
        'pixel_shift': True,
        'max_level': 28,
    },
    'chime': {
        'enabled': False,
        'start': '08:00',
        'end': '22:00',
        'weekdays': [1, 2, 3, 4, 5, 6, 7],
        'volume': 35,
        'mode': 'chime',
        'media_policy': 'skip',
    },
}

_HHMM_RE = re.compile(r'^(?:[01]\d|2[0-3]):[0-5]\d$')


def valid_level(level):
    return type(level) is int and 0 <= level <= 100


def _bool(value, default):
    return value if type(value) is bool else default


def _int(value, default, low, high):
    return value if type(value) is int and low <= value <= high else default


def normalize_settings(raw, strict=False):
    """Validate persisted display settings while remaining compatible with old display.json files."""
    if not isinstance(raw, dict):
        if strict:
            raise ValueError('配置格式不正确')
        raw = {}
    out = copy.deepcopy(DEFAULT_SETTINGS)
    display = raw.get('display') if isinstance(raw.get('display'), dict) else {}
    aod = raw.get('aod') if isinstance(raw.get('aod'), dict) else {}
    chime = raw.get('chime') if isinstance(raw.get('chime'), dict) else {}

    if 'dim_veil' in display:
        if strict and (type(display['dim_veil']) is not int or not 0 <= display['dim_veil'] <= 60):
            raise ValueError('夜间遮罩需为 0 到 60')
        out['display']['dim_veil'] = _int(display['dim_veil'], out['display']['dim_veil'], 0, 60)

    if 'enabled' in aod:
        if strict and type(aod['enabled']) is not bool:
            raise ValueError('常显开关格式不正确')
        out['aod']['enabled'] = _bool(aod['enabled'], out['aod']['enabled'])
    if 'style' in aod:
        if strict and aod['style'] not in ('minimal', 'classic', 'flip'):
            raise ValueError('常显样式不正确')
        if aod['style'] in ('minimal', 'classic', 'flip'):
            out['aod']['style'] = aod['style']
    for key in ('show_date', 'show_weekday', 'show_lunar', 'show_seconds', 'hour24', 'pixel_shift'):
        if key in aod:
            if strict and type(aod[key]) is not bool:
                raise ValueError(f'{key} 需要布尔值')
            out['aod'][key] = _bool(aod[key], out['aod'][key])
    if 'max_level' in aod:
        if strict and (type(aod['max_level']) is not int or not 0 <= aod['max_level'] <= 100):
            raise ValueError('常显最高亮度需为 0 到 100')
        out['aod']['max_level'] = _int(aod['max_level'], out['aod']['max_level'], 0, 100)

    if 'enabled' in chime:
        if strict and type(chime['enabled']) is not bool:
            raise ValueError('报时开关格式不正确')
        out['chime']['enabled'] = _bool(chime['enabled'], out['chime']['enabled'])
    for key in ('start', 'end'):
        if key in chime:
            if strict and (not isinstance(chime[key], str) or not _HHMM_RE.fullmatch(chime[key])):
                raise ValueError('报时时间需使用 HH:MM')
            if isinstance(chime[key], str) and _HHMM_RE.fullmatch(chime[key]):
                out['chime'][key] = chime[key]
    if 'weekdays' in chime:
        days = chime['weekdays']
        if strict and (not isinstance(days, list) or not days
                       or any(type(day) is not int or not 1 <= day <= 7 for day in days)):
            raise ValueError('报时星期格式不正确')
        if isinstance(days, list):
            clean = sorted(set(day for day in days if type(day) is int and 1 <= day <= 7))
            if clean:
                out['chime']['weekdays'] = clean
    if 'volume' in chime:
        if strict and (type(chime['volume']) is not int or not 0 <= chime['volume'] <= 100):
            raise ValueError('报时音量需为 0 到 100')
        out['chime']['volume'] = _int(chime['volume'], out['chime']['volume'], 0, 100)
    if 'mode' in chime:
        if strict and chime['mode'] not in ('chime', 'voice'):
            raise ValueError('报时方式不正确')
        if chime['mode'] in ('chime', 'voice'):
            out['chime']['mode'] = chime['mode']
    if 'media_policy' in chime:
        if strict and chime['media_policy'] not in ('skip', 'duck'):
            raise ValueError('媒体播放策略不正确')
        if chime['media_policy'] in ('skip', 'duck'):
            out['chime']['media_policy'] = chime['media_policy']
    return out


def read_settings(path=MODE_PATH):
    return normalize_settings(read_json(path))


def send_preview(body, path=PREVIEW_SOCKET):
    """Wake the backlight owner immediately, with no config writes or polling delay."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
        channel.setblocking(False)
        channel.sendto(json.dumps(body).encode(), str(path))


class BrightnessPreview:
    """Ephemeral drag state. The existing blanker remains the sole sysfs writer."""
    def __init__(self, path=PREVIEW_SOCKET):
        self.path = Path(path)
        self.channel = None
        self.level = None
        self.received = None

    def open(self):
        if os.path.lexists(self.path):
            info = self.path.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
                raise OSError('Unexpected preview socket owner/type')
            self.path.unlink()
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        try:
            sock.bind(str(self.path))
            self.path.chmod(0o600)
            sock.setblocking(False)
        except BaseException:
            sock.close()
            raise
        self.channel = sock
        return self

    def receive(self):
        if self.channel is None:
            return
        for _ in range(32):
            try:
                raw = self.channel.recv(512)
            except BlockingIOError:
                break
            try:
                data = json.loads(raw)
                if isinstance(data, dict) and set(data) == {'level'} and valid_level(data['level']):
                    self.level, self.received = data['level'], time.monotonic()
                elif isinstance(data, dict) and data == {'clear': True}:
                    self.level, self.received = None, None
            except (ValueError, TypeError, UnicodeError):
                pass

    def current(self):
        return self.level if self.level is not None and self.received is not None and time.monotonic()-self.received < PREVIEW_TTL else None

    def close(self):
        if self.channel is not None:
            self.channel.close()
            self.channel = None
            self.path.unlink(missing_ok=True)


def read_json(path):
    try:
        value = path.read_text() if isinstance(path, Path) else Path(path).read_text()
        data = json.loads(value)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def automatic_for(hint, mode):
    # A subsequent voice/original-settings change takes priority over automatic mode.
    level = hint.get('brightness', 100)
    anchor = mode.get('anchor')
    try:
        return (type(level) in (int, float) and math.isfinite(level) and 0 <= level <= 100
                and mode.get('auto') is True and type(anchor) in (int, float) and math.isfinite(anchor) and anchor == level)
    except OverflowError:
        return False


def ambient(path=ALS_PATH):
    data = read_json(path)
    if type(data.get('lux')) is bool or type(data.get('at')) is bool:
        return None
    try:
        lux, age = float(data['lux']), time.time() - float(data['at'])
        return lux if math.isfinite(lux) and 0 <= lux <= 2000 and 0 <= age < 15 else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


class DisplayControl:
    def __init__(self, mode=MODE_PATH, hint=HINT_PATH, als=ALS_PATH,
                 backlight=BACKLIGHT_PATH, core_url='http://127.0.0.1:8090', preview_socket=PREVIEW_SOCKET,
                 aod=AOD_FLAG_PATH, wake_request=WAKE_REQUEST_PATH):
        self.mode, self.hint, self.als, self.backlight = map(Path, (mode, hint, als, backlight))
        self.core_url = core_url
        self.preview_socket = Path(preview_socket)
        self.aod = Path(aod)
        self.wake_request = Path(wake_request)
        self.lock = asyncio.Lock()

    def snapshot(self):
        hint, mode = read_json(self.hint), read_json(self.mode)
        b = hint.get('brightness', 100)
        fallback = round(max(0, min(100, b))) if type(b) in (int, float) and math.isfinite(b) else 100
        try:
            raw = int(self.backlight.read_text())
            level = round(max(0, min(100, (raw - MINIMUM) * 100 / (MAXIMUM - MINIMUM)))) if raw > 10 else fallback
        except (OSError, ValueError):
            raw, level = None, fallback
        lux = ambient(self.als)
        aod = self.aod.exists()
        if aod:
            state = 'aod'
        elif raw is None or raw > 10:
            state = 'active'
        else:
            state = 'off'
        return {'auto': automatic_for(hint, mode), 'level': level,
                'lux': round(lux, 2) if lux is not None else None,
                'sensor_ok': lux is not None, 'dimmed': bool(hint.get('dim')),
                'screen_off': not (type(hint.get('idle')) is int and hint.get('idle') == 0),
                'screen_on': raw is not None and raw > 10, 'state': state, 'aod': aod,
                'settings': normalize_settings(mode)}

    def save(self, mode):
        self.mode.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(mode)
        temporary = self.mode.parent / f'.{self.mode.name}.{os.getpid()}.{threading.get_ident()}.tmp'
        created = False
        try:
            if self.mode.is_symlink():
                raise OSError('Refusing symlink mode path')
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0), 0o600)
            created = True
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(payload)
            if self.mode.is_symlink():
                raise OSError('Refusing symlink mode path')
            os.replace(temporary, self.mode)
        finally:
            if created:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    async def change(self, body):
        if not isinstance(body, dict) or len(body) != 1 or not set(body) <= {'auto', 'level'}:
            raise ValueError('请只指定自动模式或亮度')
        saved_level = None
        async with self.lock:
            if 'auto' in body:
                if type(body['auto']) is not bool:
                    raise ValueError('自动模式格式不正确')
                if body['auto']:
                    if ambient(self.als) is None:
                        raise ValueError('暂时没有光线读数，请先手动调整')
                    hint = read_json(self.hint)
                    b = hint.get('brightness', 100)
                    if type(b) not in (int, float) or not math.isfinite(b) or not 0 <= b <= 100:
                        raise ValueError('暂时无法读取屏幕设置')
                    self._update_mode({'auto': True, 'anchor': b})
                    self.clear_preview()
                else:
                    # Freeze the current automatic level when switching to manual.
                    saved_level = self.snapshot()['level']
                    await self.manual(saved_level)
            else:
                level = body['level']
                if not valid_level(level):
                    raise ValueError('亮度需为 0 到 100 的整数')
                saved_level = level
                await self.manual(level)
        value = self.snapshot()
        if saved_level is not None:
            # The sysfs owner may still be consuming the hint; acknowledge the saved
            # target, never return an old physical value that pulls the thumb back.
            value.update(level=saved_level, auto=False)
        return value

    async def preview(self, body):
        if not isinstance(body, dict) or set(body) != {'level'} or not valid_level(body['level']):
            raise ValueError('亮度需为 0 到 100 的整数')
        async with self.lock:
            send_preview(body, self.preview_socket)
        return {'level': body['level'], 'auto': False}

    def clear_preview(self):
        try:
            send_preview({'clear': True}, self.preview_socket)
        except OSError:
            pass  # Old/missing blanker still supports the durable manual API.

    async def manual(self, level):
        import aiohttp
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3), trust_env=False) as session:
            async with session.post(self.core_url + '/api/brightness', json={'level': level}) as response:
                try:
                    result = await response.json(content_type=None)
                except (ValueError, TypeError) as exc:
                    raise RuntimeError('亮度没有保存，请重试') from exc
                if response.status != 200 or not isinstance(result, dict) or result.get('ok') is not True:
                    raise RuntimeError('亮度没有保存，请重试')
        self._update_mode({'auto': False})
        self.clear_preview()

    def _update_mode(self, values):
        mode = read_json(self.mode)
        mode.update(values)
        self.save(mode)

    async def change_settings(self, body):
        if not isinstance(body, dict):
            raise ValueError('配置格式不正确')
        unknown = set(body) - {'display', 'aod', 'chime'}
        if unknown:
            raise ValueError('包含未知设置')
        async with self.lock:
            current = read_json(self.mode)
            proposed = copy.deepcopy(current)
            for section in ('display', 'aod', 'chime'):
                incoming = body.get(section)
                if incoming is None:
                    continue
                if not isinstance(incoming, dict):
                    raise ValueError('配置分区格式不正确')
                current_section = proposed.get(section)
                merged = dict(current_section) if isinstance(current_section, dict) else {}
                merged.update(incoming)
                proposed[section] = merged
            normal = normalize_settings(proposed, strict=True)
            proposed['display'] = normal['display']
            proposed['aod'] = normal['aod']
            proposed['chime'] = normal['chime']
            self.save(proposed)
        return self.snapshot()

    async def request_wake(self):
        async with self.lock:
            self.wake_request.write_text(json.dumps({'at': time.time()}))
        return {'ok': True}
