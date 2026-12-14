#!/usr/bin/env python3
"""Cached-row 1280x720 yuv420p TV Guide renderer and loopback rawvideo server."""
from collections import OrderedDict
import ctypes
import ctypes.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import inspect
import json
import math
import os
from pathlib import Path
import secrets
import socket
import textwrap
import threading
import time
import urllib.parse

WIDTH = 1280
HEIGHT = 720
CHROMA_W = WIDTH // 2
CHROMA_H = HEIGHT // 2
HEADER_H = 222
GRID_Y = HEADER_H
GRID_H = HEIGHT - GRID_Y
ROW_H = 68
ROW_CH = ROW_H // 2
HALF_HOUR_MS = 1800000
WINDOW_MS = 5400000
NEWS_ROTATE_MS = 90000
FEATURED_NEWS_MS = 12000
ROW_CACHE_LIMIT = 16
FPS = 20
FRAME_INTERVAL = 1.0 / FPS

CLIP_X = 264
CLIP_W = 400
TICKER_Y = 136
TICKER_H = 32

Y_PLANE_SIZE = WIDTH * HEIGHT
U_PLANE_SIZE = CHROMA_W * CHROMA_H
FRAME_SIZE = Y_PLANE_SIZE + 2 * U_PLANE_SIZE

# RGB tuples matching app/device/channelbox-guide.lua's ASS BBGGRR palette.
COLOR_HEADER_BG = (0x13 / 255.0, 0x25 / 255.0, 0x57 / 255.0)
COLOR_CARD_BG = (0x20 / 255.0, 0x39 / 255.0, 0x6A / 255.0)
COLOR_NEWS_HDR = (0x7A / 255.0, 0x29 / 255.0, 0x32 / 255.0)
COLOR_TICKER_BG = (0x16 / 255.0, 0x2A / 255.0, 0x56 / 255.0)
COLOR_NOW_BAR = (0x1C / 255.0, 0x33 / 255.0, 0x62 / 255.0)
COLOR_NOW_MINT = (0xCF / 255.0, 0xE4 / 255.0, 0xFF / 255.0)
COLOR_FEATURED = (1.0, 0.992, 0.95)
COLOR_BAR_BG = (0x3E / 255.0, 0x4C / 255.0, 0x94 / 255.0)
COLOR_ROW_EVEN = (0x19 / 255.0, 0x2B / 255.0, 0x78 / 255.0)
COLOR_ROW_ODD = (0x14 / 255.0, 0x22 / 255.0, 0x6A / 255.0)
COLOR_DIVIDER = (0xDB / 255.0, 0xE1 / 255.0, 0xF6 / 255.0)
COLOR_BRAND = (0xE9 / 255.0, 0xEF / 255.0, 0xFF / 255.0)
COLOR_SUBTITLE = (0xFF / 255.0, 0xEB / 255.0, 0x81 / 255.0)
COLOR_WHITE = (1.0, 1.0, 1.0)
COLOR_HEADLINE = (0xFF / 255.0, 0xED / 255.0, 0x9C / 255.0)
COLOR_DAY_LABEL = (0xFF / 255.0, 0xEC / 255.0, 0x99 / 255.0)
COLOR_LOCATION = (0xC8 / 255.0, 0xD9 / 255.0, 0xF4 / 255.0)
COLOR_COLUMN_HDR = (0xFF / 255.0, 0xFF / 255.0, 0xAA / 255.0)
COLOR_CH_NUM = (0xFF / 255.0, 0xF5 / 255.0, 0xA1 / 255.0)

ICON_SUN = (1.0, 0.84, 0.25)
ICON_CLOUD = (0.95, 0.97, 1.0)
ICON_CLOUD_SHADE = (0.68, 0.77, 0.90)
ICON_RAIN = (0.44, 0.82, 1.0)
ICON_SNOW = (0.88, 0.96, 1.0)
ICON_BOLT = (1.0, 0.88, 0.30)
ICON_FOG = (0.76, 0.84, 0.93)


def extract_mp3_audio_frames(raw):
    """Strip ID3v2/ID3v1 tags and return MPEG frames cleanly for gapless looping."""
    if not raw:
        return b''
    start = 0
    if len(raw) >= 10 and raw[:3] == b'ID3':
        size_bytes = raw[6:10]
        tag_size = (
            ((size_bytes[0] & 0x7F) << 21)
            | ((size_bytes[1] & 0x7F) << 14)
            | ((size_bytes[2] & 0x7F) << 7)
            | (size_bytes[3] & 0x7F)
        )
        start = min(len(raw), 10 + tag_size)
    end = len(raw)
    if end - start >= 128 and raw[end - 128 : end - 125] == b'TAG':
        end -= 128
    # Align start to first MPEG audio sync word if present.
    pos = start
    limit = min(end - 1, start + 4096)
    while pos < limit:
        if raw[pos] == 0xFF and (raw[pos + 1] & 0xE0) == 0xE0:
            start = pos
            break
        pos += 1
    trimmed = raw[start:end]
    return trimmed if trimmed else raw


_BITRATES_V1 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0)
_BITRATES_V2 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)
_SAMPLERATES = {
    3: (44100, 48000, 32000),
    2: (22050, 24000, 16000),
    0: (11025, 12000, 8000),
}


def mp3_start_byte_for_offset(audio_data, offset_sec, duration_sec=0.0):
    """Find the exact MPEG frame byte offset matching a virtual live-clock elapsed time."""
    if not audio_data or offset_sec <= 0.0:
        return 0
    frames = []
    pos = 0
    total_dur = 0.0
    n = len(audio_data)
    while pos + 4 <= n:
        if audio_data[pos] == 0xFF and (audio_data[pos + 1] & 0xE0) == 0xE0:
            b1 = audio_data[pos + 1]
            b2 = audio_data[pos + 2]
            ver = (b1 >> 3) & 0x03
            layer = (b1 >> 1) & 0x03
            br_idx = (b2 >> 4) & 0x0F
            sr_idx = (b2 >> 2) & 0x03
            pad = (b2 >> 1) & 0x01
            if ver in _SAMPLERATES and layer == 1 and 1 <= br_idx <= 14 and sr_idx < 3:
                sr = _SAMPLERATES[ver][sr_idx]
                br = (_BITRATES_V1 if ver == 3 else _BITRATES_V2)[br_idx] * 1000
                samples = 1152 if ver == 3 else 576
                flen = (samples // 8) * br // sr + pad
                if flen >= 24:
                    frames.append((pos, total_dur))
                    total_dur += samples / float(sr)
                    pos += flen
                    continue
        pos += 1

    if len(frames) >= 2 and total_dur > 0.0:
        target = offset_sec % total_dur
        lo, hi = 0, len(frames) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if frames[mid][1] <= target:
                lo = mid
            else:
                hi = mid - 1
        return frames[lo][0]

    if duration_sec and duration_sec > 0.5:
        target = offset_sec % duration_sec
        approx = int((target / duration_sec) * n)
        for scan in range(approx, min(n - 1, approx + 4096)):
            if audio_data[scan] == 0xFF and (audio_data[scan + 1] & 0xE0) == 0xE0:
                return scan
    return 0


def infer_weather_icon(day):
    if not isinstance(day, dict):
        return 'unknown'
    icon = str(day.get('icon') or '').strip().lower()
    if icon in ('sun', 'mostly-sunny', 'partly-cloudy', 'cloudy', 'fog', 'drizzle', 'rain', 'snow', 'storm', 'unknown'):
        return icon
    cond = str(day.get('condition') or '').strip().lower()
    if not cond or cond == '?':
        return 'unknown'
    if 'thunder' in cond:
        return 'storm'
    if 'snow' in cond:
        return 'snow'
    if 'drizzle' in cond:
        return 'drizzle'
    if 'rain' in cond or 'shower' in cond:
        return 'rain'
    if 'fog' in cond:
        return 'fog'
    if 'overcast' in cond:
        return 'cloudy'
    if 'partly' in cond:
        return 'partly-cloudy'
    if 'mostly clear' in cond:
        return 'mostly-sunny'
    if 'clear' in cond:
        return 'sun'
    return 'unknown'


def _safe_text(value):
    return str(value or '').replace('\r', ' ').replace('\n', ' ')


def _rounded_half_hour(timestamp_ms):
    return math.floor(timestamp_ms / HALF_HOUR_MS + 0.5) * HALF_HOUR_MS


def program_cells(row, start):
    """Split a channel row into merged half-hour display intervals for the grid."""
    kind = row.get('kind')
    if kind in ('guide', 'empty'):
        return [{'a': 0.0, 'b': 3.0, 'title': row.get('title') or 'NO PROGRAM'}]
    programs = row.get('programs') or []
    if not programs:
        programs = [{'title': row.get('title'), 'startsAt': start, 'endsAt': start + WINDOW_MS}]
    valid = []
    exact = set()
    for index, prog in enumerate(programs):
        a = prog.get('startsAt')
        b = prog.get('endsAt')
        if (
            isinstance(a, (int, float)) and isinstance(b, (int, float))
            and not isinstance(a, bool) and not isinstance(b, bool)
            and math.isfinite(a) and math.isfinite(b) and b > a
        ):
            valid.append({'index': index, 'title': prog.get('title') or 'Untitled video', 'a': a, 'b': b})
            if _rounded_half_hour(b) <= _rounded_half_hour(a):
                exact.add(a)
                exact.add(b)
    intervals = []
    points = {start, start + WINDOW_MS}
    for prog in valid:
        a = max(start, prog['a'] if prog['a'] in exact else _rounded_half_hour(prog['a']))
        b = min(start + WINDOW_MS, prog['b'] if prog['b'] in exact else _rounded_half_hour(prog['b']))
        if b > a:
            intervals.append({'index': prog['index'], 'title': prog['title'], 'a': a, 'b': b})
            points.add(a)
            points.add(b)
    edges = sorted(points)
    cells = []
    for i in range(len(edges) - 1):
        a = edges[i]
        b = edges[i + 1]
        selected = next((p for p in intervals if p['a'] <= a and p['b'] >= b), None)
        index = selected['index'] if selected else None
        if cells and cells[-1]['index'] == index:
            cells[-1]['b'] = (b - start) / HALF_HOUR_MS
        else:
            cells.append({
                'a': (a - start) / HALF_HOUR_MS,
                'b': (b - start) / HALF_HOUR_MS,
                'index': index,
                'title': selected['title'] if selected else 'Schedule unavailable',
            })
    return cells


class _NativeCanvas:
    """Thin ctypes wrapper around Cairo, PangoCairo, and libswscale."""
    CAIRO_FORMAT_ARGB32 = 0
    PANGO_SCALE = 1024
    SWS_FAST_BILINEAR = 1
    _libs = None

    @classmethod
    def _load(cls):
        if cls._libs is not None:
            return cls._libs
        names = ('cairo', 'pango-1.0', 'pangocairo-1.0', 'gobject-2.0', 'swscale', 'avutil')
        paths = {name: ctypes.util.find_library(name) for name in names}
        if not all(paths.values()):
            cls._libs = False
            return False
        try:
            cairo = ctypes.CDLL(paths['cairo'])
            pango = ctypes.CDLL(paths['pango-1.0'])
            pangocairo = ctypes.CDLL(paths['pangocairo-1.0'])
            gobject = ctypes.CDLL(paths['gobject-2.0'])
            swscale = ctypes.CDLL(paths['swscale'])
            avutil = ctypes.CDLL(paths['avutil'])
        except OSError:
            cls._libs = False
            return False

        cairo.cairo_image_surface_create.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
        cairo.cairo_image_surface_create.restype = ctypes.c_void_p
        cairo.cairo_image_surface_get_data.argtypes = [ctypes.c_void_p]
        cairo.cairo_image_surface_get_data.restype = ctypes.c_void_p
        cairo.cairo_image_surface_get_stride.argtypes = [ctypes.c_void_p]
        cairo.cairo_image_surface_get_stride.restype = ctypes.c_int
        cairo.cairo_surface_flush.argtypes = [ctypes.c_void_p]
        cairo.cairo_surface_destroy.argtypes = [ctypes.c_void_p]
        cairo.cairo_create.argtypes = [ctypes.c_void_p]
        cairo.cairo_create.restype = ctypes.c_void_p
        cairo.cairo_destroy.argtypes = [ctypes.c_void_p]
        cairo.cairo_set_source_rgb.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        cairo.cairo_rectangle.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        cairo.cairo_fill.argtypes = [ctypes.c_void_p]
        cairo.cairo_move_to.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_double]
        cairo.cairo_line_to.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_double]
        cairo.cairo_close_path.argtypes = [ctypes.c_void_p]
        cairo.cairo_arc.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        cairo.cairo_set_line_width.argtypes = [ctypes.c_void_p, ctypes.c_double]
        cairo.cairo_set_line_cap.argtypes = [ctypes.c_void_p, ctypes.c_int]
        cairo.cairo_stroke.argtypes = [ctypes.c_void_p]
        cairo.cairo_save.argtypes = [ctypes.c_void_p]
        cairo.cairo_restore.argtypes = [ctypes.c_void_p]
        cairo.cairo_clip.argtypes = [ctypes.c_void_p]

        pangocairo.pango_cairo_create_layout.argtypes = [ctypes.c_void_p]
        pangocairo.pango_cairo_create_layout.restype = ctypes.c_void_p
        pangocairo.pango_cairo_show_layout.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

        pango.pango_font_description_new.argtypes = []
        pango.pango_font_description_new.restype = ctypes.c_void_p
        pango.pango_font_description_free.argtypes = [ctypes.c_void_p]
        pango.pango_font_description_set_family.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        pango.pango_font_description_set_absolute_size.argtypes = [ctypes.c_void_p, ctypes.c_double]
        pango.pango_layout_set_font_description.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        pango.pango_layout_set_text.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        pango.pango_layout_get_pixel_size.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)
        ]

        gobject.g_object_unref.argtypes = [ctypes.c_void_p]

        avutil.av_get_pix_fmt.argtypes = [ctypes.c_char_p]
        avutil.av_get_pix_fmt.restype = ctypes.c_int
        fmt_bgra = avutil.av_get_pix_fmt(b'bgra')
        fmt_yuv420p = avutil.av_get_pix_fmt(b'yuv420p')
        if fmt_bgra < 0 or fmt_yuv420p < 0:
            cls._libs = False
            return False

        swscale.sws_getContext.argtypes = [
            ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ]
        swscale.sws_getContext.restype = ctypes.c_void_p
        swscale.sws_scale.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_int),
            ctypes.c_int, ctypes.c_int,
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_int),
        ]
        swscale.sws_scale.restype = ctypes.c_int
        swscale.sws_freeContext.argtypes = [ctypes.c_void_p]

        cls._libs = {
            'cairo': cairo,
            'pango': pango,
            'pangocairo': pangocairo,
            'gobject': gobject,
            'swscale': swscale,
            'fmt_bgra': fmt_bgra,
            'fmt_yuv420p': fmt_yuv420p,
        }
        return cls._libs

    @classmethod
    def available(cls):
        return bool(cls._load())

    def __init__(self):
        libs = self._load()
        if not libs:
            raise RuntimeError('Cairo/Pango/Swscale libraries are unavailable.')
        self.libs = libs
        self._font_descs = {}
        self._sws = {}
        self._measure_surf = libs['cairo'].cairo_image_surface_create(self.CAIRO_FORMAT_ARGB32, 16, 16)
        self._measure_cr = libs['cairo'].cairo_create(self._measure_surf)
        self._measure_layout = libs['pangocairo'].pango_cairo_create_layout(self._measure_cr)

    def _font(self, px_size):
        key = int(px_size)
        fd = self._font_descs.get(key)
        if fd is None:
            pango = self.libs['pango']
            fd = pango.pango_font_description_new()
            pango.pango_font_description_set_family(fd, b'Sans')
            pango.pango_font_description_set_absolute_size(fd, float(key) * self.PANGO_SCALE * 0.80)
            self._font_descs[key] = fd
        return fd

    def measure_text(self, size, value):
        pango = self.libs['pango']
        raw = _safe_text(value).encode('utf-8')
        pango.pango_layout_set_font_description(self._measure_layout, self._font(size))
        pango.pango_layout_set_text(self._measure_layout, raw, -1)
        w = ctypes.c_int()
        h = ctypes.c_int()
        pango.pango_layout_get_pixel_size(self._measure_layout, ctypes.byref(w), ctypes.byref(h))
        return w.value, h.value

    def render_yuv420p(self, w, h, draw_fn):
        cairo = self.libs['cairo']
        pango = self.libs['pango']
        pangocairo = self.libs['pangocairo']
        swscale = self.libs['swscale']
        surf = cairo.cairo_image_surface_create(self.CAIRO_FORMAT_ARGB32, w, h)
        cr = cairo.cairo_create(surf)
        layout = pangocairo.pango_cairo_create_layout(cr)

        def fill_rect(x, y, rw, rh, rgb):
            cairo.cairo_set_source_rgb(cr, rgb[0], rgb[1], rgb[2])
            cairo.cairo_rectangle(cr, float(x), float(y), float(rw), float(rh))
            cairo.cairo_fill(cr)

        def draw_text(x, y, size, value, rgb, clip=None):
            cairo.cairo_save(cr)
            if clip is not None:
                cx0, cy0, cw, ch = clip
                cairo.cairo_rectangle(cr, float(cx0), float(cy0), float(cw), float(ch))
                cairo.cairo_clip(cr)
            cairo.cairo_set_source_rgb(cr, rgb[0], rgb[1], rgb[2])
            cairo.cairo_move_to(cr, float(x), float(y))
            pango.pango_layout_set_font_description(layout, self._font(size))
            pango.pango_layout_set_text(layout, _safe_text(value).encode('utf-8'), -1)
            pangocairo.pango_cairo_show_layout(cr, layout)
            cairo.cairo_restore(cr)

        def _draw_cloud(ox, oy, scale, rgb):
            cairo.cairo_set_source_rgb(cr, rgb[0], rgb[1], rgb[2])
            for dx, dy, rad in ((10, 14, 7.5), (18, 9.5, 9.0), (26.5, 13.5, 7.0)):
                cairo.cairo_arc(cr, ox + dx * scale, oy + dy * scale, rad * scale, 0.0, 2.0 * math.pi)
                cairo.cairo_fill(cr)
            cairo.cairo_rectangle(cr, ox + 9.0 * scale, oy + 12.0 * scale, 18.0 * scale, 9.5 * scale)
            cairo.cairo_fill(cr)

        def _draw_sun(cx, cy, rad, ray_len, rgb):
            cairo.cairo_set_source_rgb(cr, rgb[0], rgb[1], rgb[2])
            cairo.cairo_arc(cr, cx, cy, rad, 0.0, 2.0 * math.pi)
            cairo.cairo_fill(cr)
            cairo.cairo_set_line_width(cr, 2.4)
            cairo.cairo_set_line_cap(cr, 1)  # CAIRO_LINE_CAP_ROUND
            for k in range(8):
                ang = k * (math.pi / 4.0)
                cairo.cairo_move_to(cr, cx + math.cos(ang) * (rad + 2.8), cy + math.sin(ang) * (rad + 2.8))
                cairo.cairo_line_to(cr, cx + math.cos(ang) * (rad + 2.8 + ray_len), cy + math.sin(ang) * (rad + 2.8 + ray_len))
                cairo.cairo_stroke(cr)

        def draw_icon(x, y, icon):
            if not icon or icon == 'unknown':
                return
            cairo.cairo_save(cr)
            if icon == 'sun':
                _draw_sun(x + 23.0, y + 21.0, 8.5, 5.5, ICON_SUN)
            elif icon == 'mostly-sunny':
                _draw_sun(x + 27.0, y + 16.0, 7.5, 4.5, ICON_SUN)
                _draw_cloud(x + 5.0, y + 17.0, 0.78, ICON_CLOUD)
            elif icon == 'partly-cloudy':
                _draw_sun(x + 29.0, y + 15.0, 7.0, 4.2, ICON_SUN)
                _draw_cloud(x + 4.0, y + 14.0, 0.96, ICON_CLOUD)
            elif icon == 'cloudy':
                _draw_cloud(x + 12.0, y + 8.0, 0.85, ICON_CLOUD_SHADE)
                _draw_cloud(x + 3.0, y + 14.0, 0.95, ICON_CLOUD)
            elif icon == 'fog':
                _draw_cloud(x + 6.0, y + 5.0, 0.90, ICON_CLOUD_SHADE)
                cairo.cairo_set_source_rgb(cr, ICON_FOG[0], ICON_FOG[1], ICON_FOG[2])
                cairo.cairo_set_line_width(cr, 2.8)
                cairo.cairo_set_line_cap(cr, 1)
                for row_y, pad in ((29.0, 6.0), (35.0, 9.0), (41.0, 7.0)):
                    cairo.cairo_move_to(cr, x + pad, y + row_y)
                    cairo.cairo_line_to(cr, x + 46.0 - pad, y + row_y)
                    cairo.cairo_stroke(cr)
            elif icon == 'drizzle':
                _draw_cloud(x + 6.0, y + 4.0, 0.92, ICON_CLOUD_SHADE)
                cairo.cairo_set_source_rgb(cr, ICON_RAIN[0], ICON_RAIN[1], ICON_RAIN[2])
                for dx in (14.0, 23.0, 32.0):
                    cairo.cairo_arc(cr, x + dx, y + 31.0, 2.1, 0.0, 2.0 * math.pi)
                    cairo.cairo_fill(cr)
                    cairo.cairo_arc(cr, x + dx - 2.0, y + 38.0, 2.0, 0.0, 2.0 * math.pi)
                    cairo.cairo_fill(cr)
            elif icon == 'rain':
                _draw_cloud(x + 6.0, y + 4.0, 0.94, ICON_CLOUD_SHADE)
                cairo.cairo_set_source_rgb(cr, ICON_RAIN[0], ICON_RAIN[1], ICON_RAIN[2])
                cairo.cairo_set_line_width(cr, 2.6)
                cairo.cairo_set_line_cap(cr, 1)
                for dx in (14.0, 23.0, 32.0):
                    cairo.cairo_move_to(cr, x + dx, y + 27.0)
                    cairo.cairo_line_to(cr, x + dx - 4.0, y + 39.0)
                    cairo.cairo_stroke(cr)
            elif icon == 'snow':
                _draw_cloud(x + 6.0, y + 4.0, 0.92, ICON_CLOUD_SHADE)
                cairo.cairo_set_source_rgb(cr, ICON_SNOW[0], ICON_SNOW[1], ICON_SNOW[2])
                for dx, dy in ((14.0, 31.0), (23.0, 36.0), (32.0, 31.0), (23.0, 29.0)):
                    cairo.cairo_arc(cr, x + dx, y + dy, 2.4, 0.0, 2.0 * math.pi)
                    cairo.cairo_fill(cr)
            elif icon == 'storm':
                _draw_cloud(x + 6.0, y + 3.0, 0.94, ICON_CLOUD_SHADE)
                cairo.cairo_set_source_rgb(cr, ICON_BOLT[0], ICON_BOLT[1], ICON_BOLT[2])
                cairo.cairo_move_to(cr, x + 24.0, y + 23.0)
                cairo.cairo_line_to(cr, x + 17.0, y + 33.0)
                cairo.cairo_line_to(cr, x + 22.5, y + 33.0)
                cairo.cairo_line_to(cr, x + 18.0, y + 42.0)
                cairo.cairo_line_to(cr, x + 29.0, y + 30.5)
                cairo.cairo_line_to(cr, x + 23.5, y + 30.5)
                cairo.cairo_close_path(cr)
                cairo.cairo_fill(cr)
            cairo.cairo_restore(cr)

        try:
            if len(inspect.signature(draw_fn).parameters) >= 3:
                draw_fn(fill_rect, draw_text, draw_icon)
            else:
                draw_fn(fill_rect, draw_text)
            cairo.cairo_surface_flush(surf)
            stride = cairo.cairo_image_surface_get_stride(surf)
            data_ptr = cairo.cairo_image_surface_get_data(surf)

            key = (w, h)
            ctx = self._sws.get(key)
            if ctx is None:
                ctx = swscale.sws_getContext(
                    w, h, self.libs['fmt_bgra'],
                    w, h, self.libs['fmt_yuv420p'],
                    self.SWS_FAST_BILINEAR, None, None, None,
                )
                self._sws[key] = ctx

            cw, ch = w // 2, h // 2
            dst_y = (ctypes.c_ubyte * (w * h))()
            dst_u = (ctypes.c_ubyte * (cw * ch))()
            dst_v = (ctypes.c_ubyte * (cw * ch))()
            src_ptrs = (ctypes.c_void_p * 4)(data_ptr, 0, 0, 0)
            src_strides = (ctypes.c_int * 4)(stride, 0, 0, 0)
            dst_ptrs = (ctypes.c_void_p * 4)(
                ctypes.addressof(dst_y), ctypes.addressof(dst_u), ctypes.addressof(dst_v), 0
            )
            dst_strides = (ctypes.c_int * 4)(w, cw, cw, 0)
            swscale.sws_scale(ctx, src_ptrs, src_strides, 0, h, dst_ptrs, dst_strides)
            return bytes(dst_y), bytes(dst_u), bytes(dst_v)
        finally:
            self.libs['gobject'].g_object_unref(layout)
            cairo.cairo_destroy(cr)
            cairo.cairo_surface_destroy(surf)

    def close(self):
        pango = self.libs['pango']
        swscale = self.libs['swscale']
        cairo = self.libs['cairo']
        for fd in self._font_descs.values():
            pango.pango_font_description_free(fd)
        self._font_descs.clear()
        for ctx in self._sws.values():
            swscale.sws_freeContext(ctx)
        self._sws.clear()
        if getattr(self, '_measure_layout', None):
            self.libs['gobject'].g_object_unref(self._measure_layout)
            self._measure_layout = None
        if getattr(self, '_measure_cr', None):
            cairo.cairo_destroy(self._measure_cr)
            self._measure_cr = None
        if getattr(self, '_measure_surf', None):
            cairo.cairo_surface_destroy(self._measure_surf)
            self._measure_surf = None


class GuideRenderer:
    """Renders 1280x720 yuv420p TV Guide frames using cached header, ticker, and row strips."""

    def __init__(self, source_path, canvas=None):
        self.source_path = str(source_path)
        self.canvas = canvas if canvas is not None else _NativeCanvas()
        self.data = None
        self.last_load = -10.0
        self.cached_now_key = None
        self.cached_start = None
        self.header_planes = None
        self.cached_featured_idx = None
        self.ticker_key = None
        self.ticker_strip = None  # (y_bytes, u_bytes, v_bytes, strip_w, text_w)
        self.row_cache = OrderedDict()  # (idx, start) -> (y_bytes, u_bytes, v_bytes)
        self.frame_y = bytearray(Y_PLANE_SIZE)
        self.frame_u = bytearray(U_PLANE_SIZE)
        self.frame_v = bytearray(U_PLANE_SIZE)

    def _maybe_reload(self, tick):
        if self.data is not None and (tick - self.last_load) < 1.0:
            return
        self.last_load = tick
        try:
            raw = Path(self.source_path).read_text(encoding='utf-8')
            value = json.loads(raw)
        except (OSError, ValueError):
            return
        if isinstance(value, dict) and (self.data is None or value.get('now') != self.data.get('now')):
            self.data = value

    def _ensure_header(self, data, featured_idx=0):
        now_key = data.get('now')
        if self.header_planes is not None and now_key == self.cached_now_key and featured_idx == self.cached_featured_idx:
            return
        online = data.get('online') or {}
        weather = online.get('weather') or []
        curr = online.get('currentWeather') or {}
        headers = data.get('headers') or []
        clock_label = data.get('clock') or '?'
        loc_text = f"{online.get('location') or '?'} · {online.get('zipCode') or 'ZIP ?'}"
        news = online.get('headlines') or ['? HEADLINES UNAVAILABLE ?']
        featured = _safe_text(news[featured_idx % len(news)])
        featured_lines = textwrap.wrap(featured, 33)[:3]

        def draw_header(fill_rect, draw_text, draw_icon=None):
            fill_rect(0, 0, WIDTH, 180, COLOR_HEADER_BG)
            draw_text(24, 14, 28, 'CHANNELBOX', COLOR_BRAND)
            draw_text(24, 54, 20, 'TV GUIDE / 042', COLOR_SUBTITLE)
            draw_text(24, 88, 22, clock_label, COLOR_WHITE)

            # Full-size framed News Panel (featured 3-line story + ticker bar below)
            fill_rect(256, 10, 415, 160, COLOR_CARD_BG)
            fill_rect(256, 10, 415, 30, COLOR_NEWS_HDR)
            draw_text(266, 16, 15, 'WORLD NEWS', COLOR_SUBTITLE)
            draw_text(534, 17, 13, 'BBC HEADLINES', COLOR_LOCATION)
            for li, line in enumerate(featured_lines):
                draw_text(266, 48 + li * 25, 19, line, COLOR_FEATURED, clip=(262, 42, 404, 86))
            fill_rect(256, 132, 415, 38, COLOR_TICKER_BG)
            fill_rect(256, 132, 415, 1, COLOR_DIVIDER)

            # Right Weather Panel: 3-day cards + Now temperature strip
            defaults = ('TODAY', 'TOMORROW', 'NEXT DAY')
            for i in range(3):
                x = 687 + i * 194
                day = weather[i] if i < len(weather) and isinstance(weather[i], dict) else {}
                fill_rect(x, 10, 184, 118, COLOR_CARD_BG)
                draw_text(x + 10, 18, 16, day.get('label') or defaults[i], COLOR_DAY_LABEL)
                if draw_icon is not None:
                    draw_icon(x + 128, 12, infer_weather_icon(day))
                high = day.get('high')
                low = day.get('low')
                temp = f"H {'?' if high is None else high}  L {'?' if low is None else low} F"
                draw_text(x + 10, 58, 21, temp, COLOR_WHITE)
                draw_text(x + 10, 90, 16, day.get('condition') or '?', COLOR_WHITE, clip=(x + 6, 86, 172, 36))

            fill_rect(687, 134, 572, 36, COLOR_NOW_BAR)
            fill_rect(687, 134, 4, 36, COLOR_SUBTITLE)
            curr_temp = '?' if curr.get('temp') is None else curr.get('temp')
            curr_cond = _safe_text(curr.get('condition') or '?')
            draw_text(700, 143, 15, 'NOW', COLOR_DAY_LABEL)
            draw_text(750, 140, 20, f"{curr_temp}\N{DEGREE SIGN}F · {curr_cond}", COLOR_WHITE, clip=(746, 136, 285, 32))
            draw_text(1038, 143, 15, loc_text, COLOR_LOCATION, clip=(1034, 136, 218, 32))

            fill_rect(0, 180, WIDTH, 42, COLOR_BAR_BG)
            draw_text(22, 188, 20, 'CH', COLOR_COLUMN_HDR)
            for i in range(3):
                label = headers[i] if i < len(headers) and headers[i] is not None else '?'
                draw_text(128 + i * 384 + 14, 188, 20, label, COLOR_COLUMN_HDR)

        self.header_planes = self.canvas.render_yuv420p(WIDTH, HEADER_H, draw_header)
        if now_key != self.cached_now_key:
            self.cached_start = None
            self.row_cache.clear()
            self.ticker_key = None
            self.ticker_strip = None
        self.cached_now_key = now_key
        self.cached_featured_idx = featured_idx

    def _ensure_ticker(self, headline):
        if self.ticker_strip is not None and headline == self.ticker_key:
            return self.ticker_strip
        measured_w, _ = self.canvas.measure_text(17, headline)
        text_w = max(32, min(4800, int(measured_w)))
        strip_w = (CLIP_W + text_w + CLIP_W + 3) & ~1

        def draw_ticker(fill_rect, draw_text):
            fill_rect(0, 0, strip_w, TICKER_H, COLOR_TICKER_BG)
            draw_text(CLIP_W, 5, 17, headline, COLOR_HEADLINE)

        ty, tu, tv = self.canvas.render_yuv420p(strip_w, TICKER_H, draw_ticker)
        self.ticker_key = headline
        self.ticker_strip = (ty, tu, tv, strip_w, text_w)
        return self.ticker_strip

    def _get_row(self, idx, row, start):
        key = (idx, start)
        cached = self.row_cache.get(key)
        if cached is not None:
            self.row_cache.move_to_end(key)
            return cached
        cells = program_cells(row, start)
        bg = COLOR_ROW_EVEN if (idx % 2 == 0) else COLOR_ROW_ODD
        ch_num = f'{int(row.get("channel") or 0):03d}'

        def draw_row(fill_rect, draw_text):
            fill_rect(0, 0, WIDTH, ROW_H - 1, bg)
            draw_text(22, 18, 28, ch_num, COLOR_CH_NUM)
            for cell in cells:
                a = cell['a']
                b = cell['b']
                if b > a:
                    x = math.floor(128 + a * 384)
                    right = math.floor(128 + b * 384)
                    fill_rect(x, 0, 1, ROW_H, COLOR_DIVIDER)
                    title = _safe_text(cell.get('title'))
                    maxchars = max(5, math.floor((right - x - 24) / 12))
                    if len(title) > maxchars * 2:
                        title = title[: maxchars * 2 - 3] + '...'
                    clip = (x + 8, 0, max(1, right - x - 14), ROW_H - 2)
                    draw_text(x + 12, 10, 22, title[:maxchars], COLOR_WHITE, clip=clip)
                    if len(title) > maxchars:
                        draw_text(x + 12, 35, 22, title[maxchars:], COLOR_WHITE, clip=clip)
            fill_rect(0, ROW_H - 1, WIDTH, 1, COLOR_DIVIDER)

        rendered = self.canvas.render_yuv420p(WIDTH, ROW_H, draw_row)
        self.row_cache[key] = rendered
        if len(self.row_cache) > ROW_CACHE_LIMIT:
            self.row_cache.popitem(last=False)
        return rendered

    def render_frame(self, now_ms, tick):
        self._maybe_reload(tick)
        data = self.data
        if data is None:
            return None
        featured_idx = math.floor(now_ms / FEATURED_NEWS_MS)
        self._ensure_header(data, featured_idx)
        hdr_y, hdr_u, hdr_v = self.header_planes

        # 1. Copy static header Y/U/V top region.
        hdr_y_bytes = WIDTH * HEADER_H
        hdr_c_bytes = CHROMA_W * (HEADER_H // 2)
        self.frame_y[:hdr_y_bytes] = hdr_y
        self.frame_u[:hdr_c_bytes] = hdr_u
        self.frame_v[:hdr_c_bytes] = hdr_v

        # 2. Blit horizontally scrolled full-width news ticker into the bottom news track.
        online = data.get('online') or {}
        news = online.get('headlines') or ['? HEADLINES UNAVAILABLE ?']
        ticker_text = '   •   '.join(_safe_text(item) for item in news[:6])
        ty, tu, tv, strip_w, text_w = self._ensure_ticker(ticker_text)
        offset = int((now_ms / 1000.0 * 52.0) % (text_w + CLIP_W))
        max_x = max(0, strip_w - CLIP_W)
        src_x = min(offset, max_x) & ~1
        for row_y in range(TICKER_H):
            src_off = row_y * strip_w + src_x
            dst_off = (TICKER_Y + row_y) * WIDTH + CLIP_X
            self.frame_y[dst_off : dst_off + CLIP_W] = ty[src_off : src_off + CLIP_W]
        c_strip_w = strip_w // 2
        c_clip_w = CLIP_W // 2
        c_src_x = src_x // 2
        c_dst_x = CLIP_X // 2
        c_tick_y = TICKER_Y // 2
        for row_cy in range(TICKER_H // 2):
            src_off = row_cy * c_strip_w + c_src_x
            dst_off = (c_tick_y + row_cy) * CHROMA_W + c_dst_x
            self.frame_u[dst_off : dst_off + c_clip_w] = tu[src_off : src_off + c_clip_w]
            self.frame_v[dst_off : dst_off + c_clip_w] = tv[src_off : src_off + c_clip_w]

        # 3. Blit vertically scrolled cached channel rows into the grid area.
        rows = data.get('channels') or [{'channel': 42, 'title': 'TV GUIDE', 'kind': 'guide'}]
        clock_cfg = data.get('scroll') or {}
        started_at = clock_cfg.get('startedAt')
        if started_at is None:
            started_at = now_ms
        offset_rows = clock_cfg.get('offsetRows') or 0
        pps = clock_cfg.get('pixelsPerSecond')
        if pps is None:
            pps = 22
        total_h = len(rows) * ROW_H
        scroll = (offset_rows * ROW_H + max(0.0, now_ms - started_at) / 1000.0 * pps) % total_h
        scroll_px = int(scroll)
        first = scroll_px // ROW_H
        shift = scroll_px % ROW_H
        start = math.floor(now_ms / HALF_HOUR_MS) * HALF_HOUR_MS
        if start != self.cached_start:
            self.cached_start = start
            self.row_cache.clear()

        dst_y = GRID_Y
        dst_cy = GRID_Y // 2
        for j in range(9):
            if dst_y >= HEIGHT and dst_cy >= CHROMA_H:
                break
            idx = (first + j) % len(rows)
            ry, ru, rv = self._get_row(idx, rows[idx], start)
            if dst_y < HEIGHT:
                src_y0 = shift if j == 0 else 0
                y_lines = min(ROW_H - src_y0, HEIGHT - dst_y)
                src_off = src_y0 * WIDTH
                dst_off = dst_y * WIDTH
                count = y_lines * WIDTH
                self.frame_y[dst_off : dst_off + count] = ry[src_off : src_off + count]
                dst_y += y_lines
            if dst_cy < CHROMA_H:
                src_cy0 = (shift // 2) if j == 0 else 0
                c_lines = min(ROW_CH - src_cy0, CHROMA_H - dst_cy)
                src_off = src_cy0 * CHROMA_W
                dst_off = dst_cy * CHROMA_W
                count = c_lines * CHROMA_W
                self.frame_u[dst_off : dst_off + count] = ru[src_off : src_off + count]
                self.frame_v[dst_off : dst_off + count] = rv[src_off : src_off + count]
                dst_cy += c_lines

        return self.frame_y, self.frame_u, self.frame_v

    def close(self):
        self.row_cache.clear()
        self.header_planes = None
        self.ticker_strip = None


class GuideStreamServer:
    """Loopback-only HTTP rawvideo server streaming cached 30 FPS yuv420p TV Guide frames."""

    @classmethod
    def available(cls):
        return _NativeCanvas.available()

    def __init__(self, canvas_factory=None, max_frames=None):
        self._canvas_factory = canvas_factory or _NativeCanvas
        self._max_frames = max_frames
        self._lock = threading.Lock()
        self._secret = secrets.token_urlsafe(12)
        self._generation = 0
        self._guide_path = None
        self._music_path = None
        self._music_started_at = 0.0
        self._music_duration = 0.0
        self._active_stop = None
        self._server = None
        self._thread = None
        self.port = None

    def _ensure_server(self):
        if self._server is not None:
            return
        parent = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                pass

            def do_GET(self):
                parsed = urllib.parse.urlsplit(self.path)
                video_path = f'/{parent._secret}/guide.raw'
                music_route = f'/{parent._secret}/guide.mp3'
                if parsed.path not in (video_path, music_route):
                    self.send_response(404)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                with parent._lock:
                    guide_path = parent._guide_path
                    music_path = parent._music_path
                    music_started_at = parent._music_started_at
                    music_duration = parent._music_duration
                    gen = parent._generation
                    stop_evt = parent._active_stop
                if parsed.path == music_route:
                    if not music_path or stop_evt is None or stop_evt.is_set():
                        self.send_response(503)
                        self.send_header('Content-Length', '0')
                        self.end_headers()
                        return
                    try:
                        audio_data = extract_mp3_audio_frames(Path(music_path).read_bytes())
                    except OSError:
                        self.send_response(404)
                        self.send_header('Content-Length', '0')
                        self.end_headers()
                        return
                    if not audio_data:
                        self.send_response(404)
                        self.send_header('Content-Length', '0')
                        self.end_headers()
                        return
                    elapsed = max(0.0, time.time() - (music_started_at / 1000.0)) if music_started_at > 0 else 0.0
                    start_off = mp3_start_byte_for_offset(audio_data, elapsed, music_duration)
                    self.send_response(200)
                    self.send_header('Content-Type', 'audio/mpeg')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Connection', 'close')
                    self.end_headers()
                    try:
                        chunk_size = 16384
                        pos_off = start_off
                        while not stop_evt.is_set():
                            with parent._lock:
                                if parent._generation != gen:
                                    break
                            for off in range(pos_off, len(audio_data), chunk_size):
                                if stop_evt.is_set():
                                    break
                                with parent._lock:
                                    if parent._generation != gen:
                                        break
                                self.wfile.write(audio_data[off : off + chunk_size])
                                self.wfile.flush()
                            pos_off = 0
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    return
                if not guide_path or stop_evt is None or stop_evt.is_set():
                    self.send_response(503)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                try:
                    self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 262144)
                except OSError:
                    pass
                self.send_response(200)
                self.send_header('Content-Type', 'application/octet-stream')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Connection', 'close')
                self.end_headers()
                canvas = None
                renderer = None
                try:
                    canvas = parent._canvas_factory()
                    renderer = GuideRenderer(guide_path, canvas=canvas)
                    origin_tick = time.monotonic()
                    origin_wall = time.time() * 1000.0
                    sent = 0
                    while not stop_evt.is_set():
                        if parent._max_frames is not None and sent >= parent._max_frames:
                            break
                        with parent._lock:
                            if parent._generation != gen:
                                break
                        tick = time.monotonic()
                        now_ms = origin_wall + sent * (1000.0 / FPS)
                        real_wall = time.time() * 1000.0
                        if abs(real_wall - now_ms) > 2000.0:
                            origin_wall = real_wall - sent * (1000.0 / FPS)
                            now_ms = real_wall
                        planes = renderer.render_frame(now_ms, tick)
                        if planes is None:
                            stop_evt.wait(0.05)
                            continue
                        fy, fu, fv = planes
                        self.wfile.write(fy)
                        self.wfile.write(fu)
                        self.wfile.write(fv)
                        self.wfile.flush()
                        sent += 1
                        target = origin_tick + sent * FRAME_INTERVAL
                        delay = target - time.monotonic()
                        if delay > 0.002:
                            stop_evt.wait(delay)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    if renderer is not None:
                        renderer.close()
                    if canvas is not None:
                        canvas.close()

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def activate(self, guide_path, music_path=None, music_started_at=0, music_duration=0):
        with self._lock:
            if self._active_stop is not None:
                self._active_stop.set()
            self._ensure_server()
            self._generation += 1
            self._guide_path = str(guide_path)
            self._music_path = str(music_path) if music_path else None
            self._music_started_at = float(music_started_at or 0)
            self._music_duration = float(music_duration or 0)
            self._active_stop = threading.Event()
            return f'http://127.0.0.1:{self.port}/{self._secret}/guide.raw?gen={self._generation}'

    def music_url(self):
        with self._lock:
            if not self._music_path or self.port is None:
                return None
            return f'http://127.0.0.1:{self.port}/{self._secret}/guide.mp3?gen={self._generation}'

    def deactivate(self):
        with self._lock:
            self._generation += 1
            self._guide_path = None
            self._music_path = None
            self._music_started_at = 0.0
            self._music_duration = 0.0
            if self._active_stop is not None:
                self._active_stop.set()
                self._active_stop = None

    def close(self):
        self.deactivate()
        srv, self._server = self._server, None
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
