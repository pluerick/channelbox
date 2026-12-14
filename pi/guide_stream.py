#!/usr/bin/env python3
"""Cached-row 1280x720 yuv420p TV Guide renderer and loopback rawvideo server."""
from collections import OrderedDict
import ctypes
import ctypes.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import secrets
import socket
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
ROW_CACHE_LIMIT = 16
FPS = 20
FRAME_INTERVAL = 1.0 / FPS

CLIP_X = 324
CLIP_W = 344
TICKER_Y = 34
TICKER_H = 44

Y_PLANE_SIZE = WIDTH * HEIGHT
U_PLANE_SIZE = CHROMA_W * CHROMA_H
FRAME_SIZE = Y_PLANE_SIZE + 2 * U_PLANE_SIZE

# RGB tuples matching app/device/channelbox-guide.lua's ASS BBGGRR palette.
COLOR_HEADER_BG = (0x13 / 255.0, 0x25 / 255.0, 0x57 / 255.0)
COLOR_CARD_BG = (0x20 / 255.0, 0x39 / 255.0, 0x6A / 255.0)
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

        try:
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

    def _ensure_header(self, data):
        now_key = data.get('now')
        if self.header_planes is not None and now_key == self.cached_now_key:
            return
        online = data.get('online') or {}
        weather = online.get('weather') or []
        headers = data.get('headers') or []
        clock_label = data.get('clock') or '?'
        loc_text = f"{online.get('location') or '?'} / {online.get('zipCode') or 'ZIP ?'}"

        def draw_header(fill_rect, draw_text):
            fill_rect(0, 0, WIDTH, 180, COLOR_HEADER_BG)
            draw_text(24, 10, 28, 'CHANNELBOX', COLOR_BRAND)
            draw_text(24, 49, 20, 'TV GUIDE / 042', COLOR_SUBTITLE)
            draw_text(24, 81, 20, clock_label, COLOR_WHITE)
            defaults = ('TODAY', 'TOMORROW', 'NEXT DAY')
            for i in range(3):
                x = 687 + i * 194
                day = weather[i] if i < len(weather) and isinstance(weather[i], dict) else {}
                fill_rect(x, 10, 184, 118, COLOR_CARD_BG)
                draw_text(x + 10, 18, 16, day.get('label') or defaults[i], COLOR_DAY_LABEL)
                high = day.get('high')
                low = day.get('low')
                temp = f"H {'?' if high is None else high}  L {'?' if low is None else low} F"
                draw_text(x + 10, 48, 22, temp, COLOR_WHITE)
                draw_text(x + 10, 87, 17, day.get('condition') or '?', COLOR_WHITE)
            draw_text(693, 136, 16, loc_text, COLOR_LOCATION)
            fill_rect(0, 180, WIDTH, 42, COLOR_BAR_BG)
            draw_text(22, 188, 20, 'CH', COLOR_COLUMN_HDR)
            for i in range(3):
                label = headers[i] if i < len(headers) and headers[i] is not None else '?'
                draw_text(128 + i * 384 + 14, 188, 20, label, COLOR_COLUMN_HDR)

        self.header_planes = self.canvas.render_yuv420p(WIDTH, HEADER_H, draw_header)
        self.cached_now_key = now_key
        self.cached_start = None
        self.row_cache.clear()
        self.ticker_key = None
        self.ticker_strip = None

    def _ensure_ticker(self, headline):
        if self.ticker_strip is not None and headline == self.ticker_key:
            return self.ticker_strip
        measured_w, _ = self.canvas.measure_text(20, headline)
        text_w = max(32, min(3200, int(measured_w)))
        strip_w = (CLIP_W + text_w + CLIP_W + 3) & ~1

        def draw_ticker(fill_rect, draw_text):
            fill_rect(0, 0, strip_w, TICKER_H, COLOR_HEADER_BG)
            draw_text(CLIP_W, 6, 20, headline, COLOR_HEADLINE)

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
        self._ensure_header(data)
        hdr_y, hdr_u, hdr_v = self.header_planes

        # 1. Copy static header Y/U/V top region.
        hdr_y_bytes = WIDTH * HEADER_H
        hdr_c_bytes = CHROMA_W * (HEADER_H // 2)
        self.frame_y[:hdr_y_bytes] = hdr_y
        self.frame_u[:hdr_c_bytes] = hdr_u
        self.frame_v[:hdr_c_bytes] = hdr_v

        # 2. Blit horizontally scrolled news ticker slice into the header box.
        online = data.get('online') or {}
        news = online.get('headlines') or ['? HEADLINES UNAVAILABLE ?']
        headline = news[(math.floor(now_ms / NEWS_ROTATE_MS) * 2654435761) % len(news)]
        ty, tu, tv, strip_w, text_w = self._ensure_ticker(headline)
        offset = int(((now_ms % NEWS_ROTATE_MS) / 1000.0 * 45.0) % (text_w + CLIP_W))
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
                expected_path = f'/{parent._secret}/guide.raw'
                if parsed.path != expected_path:
                    self.send_response(404)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                with parent._lock:
                    guide_path = parent._guide_path
                    gen = parent._generation
                    stop_evt = parent._active_stop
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

    def activate(self, guide_path):
        with self._lock:
            if self._active_stop is not None:
                self._active_stop.set()
            self._ensure_server()
            self._generation += 1
            self._guide_path = str(guide_path)
            self._active_stop = threading.Event()
            return f'http://127.0.0.1:{self.port}/{self._secret}/guide.raw?gen={self._generation}'

    def deactivate(self):
        with self._lock:
            self._generation += 1
            self._guide_path = None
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
