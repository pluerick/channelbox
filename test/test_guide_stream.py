import importlib.util
import inspect
import json
from pathlib import Path
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

MODULE = Path(__file__).resolve().parents[1] / 'pi/guide_stream.py'
sys.path.insert(0, str(MODULE.parent))
spec = importlib.util.spec_from_file_location('channelbox_guide_stream', MODULE)
guide_stream = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guide_stream)


class FakeCanvas:
    def __init__(self):
        self.renders = []
        self.icons = []
        self.closed = False

    def measure_text(self, size, value):
        return len(str(value or '')) * 12, size

    def render_yuv420p(self, w, h, draw_fn):
        texts = []
        rects = []

        def fill_rect(x, y, rw, rh, rgb):
            rects.append((x, y, rw, rh, rgb))

        def draw_text(x, y, size, value, rgb, clip=None):
            texts.append(str(value))

        def draw_icon(x, y, icon):
            self.icons.append((x, y, icon))

        if len(inspect.signature(draw_fn).parameters) >= 3:
            draw_fn(fill_rect, draw_text, draw_icon)
        else:
            draw_fn(fill_rect, draw_text)
        tag = (w, h, tuple(texts))
        self.renders.append(tag)
        # Deterministic pixel byte derived from first text string so tests can verify
        # exact row placement and header blit.
        y_val = (sum(ord(ch) for ch in (texts[0] if texts else 'bg')) % 200) + 16
        u_val = (len(rects) * 17) % 240
        v_val = (len(texts) * 29) % 240
        y_bytes = bytes([y_val]) * (w * h)
        cw, ch = w // 2, h // 2
        return y_bytes, bytes([u_val]) * (cw * ch), bytes([v_val]) * (cw * ch)

    def close(self):
        self.closed = True


class GuideStreamTests(unittest.TestCase):
    def test_program_cells_rounding_short_episodes_and_fallbacks(self):
        cells = guide_stream.program_cells(
            {'kind': 'video', 'programs': [
                {'title': 'Movie', 'startsAt': 0, 'endsAt': 44 * 60000},
                {'title': 'Next', 'startsAt': 44 * 60000, 'endsAt': 120 * 60000},
            ]},
            0,
        )
        self.assertEqual(len(cells), 2)
        self.assertEqual((cells[0]['a'], cells[0]['b']), (0.0, 1.0))
        self.assertEqual((cells[1]['a'], cells[1]['b']), (1.0, 3.0))

        short_progs = [{'title': f'Episode {i}', 'startsAt': i * 600000, 'endsAt': (i + 1) * 600000} for i in range(9)]
        short_cells = guide_stream.program_cells({'kind': 'video', 'programs': short_progs}, 0)
        self.assertEqual(len(short_cells), 9)
        self.assertAlmostEqual(sum(c['b'] - c['a'] for c in short_cells), 3.0, places=5)

        empty_cells = guide_stream.program_cells({'kind': 'empty'}, 0)
        self.assertEqual(empty_cells, [{'a': 0.0, 'b': 3.0, 'title': 'NO PROGRAM'}])

        gap_cells = guide_stream.program_cells(
            {'kind': 'video', 'programs': [{'title': 'Bad', 'startsAt': float('nan'), 'endsAt': 100}]},
            0,
        )
        self.assertEqual(len(gap_cells), 1)
        self.assertEqual(gap_cells[0]['title'], 'Schedule unavailable')

    def test_renderer_caches_rows_bounds_lru_and_outputs_exact_yuv420p_across_shifts(self):
        with tempfile.TemporaryDirectory() as directory:
            guide_file = Path(directory) / 'guide.json'
            now = 1800000000000
            snapshot = {
                'now': now,
                'clock': '3:12 PM',
                'headers': ['3:00 PM', '3:30 PM', '4:00 PM'],
                'scroll': {'startedAt': now, 'offsetRows': 0, 'pixelsPerSecond': 22},
                'online': {
                    'currentWeather': {'temp': 68, 'condition': 'Clear', 'icon': 'sun'},
                    'weather': [{'label': 'TODAY', 'high': 72, 'low': 50, 'condition': 'Clear', 'icon': 'sun'}],
                    'location': 'Austin',
                    'zipCode': '78701',
                    'headlines': [
                        'Breaking local headline story for ticker width check',
                        'Second rotating headline confirms slot advance',
                    ],
                },
                'channels': [
                    {'channel': i + 1, 'kind': 'video', 'title': f'Show {i}',
                     'programs': [{'title': f'Show {i}', 'startsAt': now - 1800000, 'endsAt': now + 5400000}]}
                    for i in range(40)
                ],
            }
            guide_file.write_text(json.dumps(snapshot), encoding='utf-8')
            canvas = FakeCanvas()
            renderer = guide_stream.GuideRenderer(guide_file, canvas=canvas)

            # Verify multiple sub-row scroll shifts produce exact YUV420P buffer dimensions and reuse row cache.
            for ms_offset in (0, 50, 1500, 3050):
                planes = renderer.render_frame(now + ms_offset, tick=ms_offset / 1000.0)
                self.assertIsNotNone(planes)
                fy, fu, fv = planes
                self.assertEqual(len(fy), guide_stream.WIDTH * guide_stream.HEIGHT)
                self.assertEqual(len(fu), (guide_stream.WIDTH // 2) * (guide_stream.HEIGHT // 2))
                self.assertEqual(len(fv), (guide_stream.WIDTH // 2) * (guide_stream.HEIGHT // 2))
                self.assertEqual(len(fy) + len(fu) + len(fv), guide_stream.FRAME_SIZE)

            # Frame 1 (50ms -> scroll 1px) must NOT re-render header or already cached rows.
            render_count_before = len(canvas.renders)
            renderer.render_frame(now + 60, tick=0.06)
            self.assertEqual(len(canvas.renders), render_count_before)
            self.assertEqual(canvas.icons[0][2], 'sun')
            hdr_tag_texts = canvas.renders[0][2]
            self.assertIn('CHANNELBOX', hdr_tag_texts)
            self.assertIn('WORLD NEWS', hdr_tag_texts)
            self.assertNotIn('BBC HEADLINES', hdr_tag_texts)
            self.assertTrue(any('Breaking local headline' in t for t in hdr_tag_texts))

            # Advancing FEATURED_NEWS_MS rotates featured headline without BBC HEADLINES label.
            renderer.render_frame(now + guide_stream.FEATURED_NEWS_MS + 100, tick=13.0)
            rotated_hdr = [r for r in canvas.renders if r[0] == guide_stream.WIDTH and r[1] == guide_stream.HEADER_H][-1]
            self.assertTrue(any('Second rotating headline' in t for t in rotated_hdr[2]))

            # Scroll through >20 rows and ensure LRU cache never exceeds ROW_CACHE_LIMIT (16).
            for sec in range(4, 90, 3):
                renderer.render_frame(now + sec * 1000, tick=float(sec))
                self.assertLessEqual(len(renderer.row_cache), guide_stream.ROW_CACHE_LIMIT)

            # Advancing past half-hour boundary invalidates cached_start and clears stale rows.
            prev_start = renderer.cached_start
            renderer.render_frame(now + guide_stream.HALF_HOUR_MS + 1000, tick=1801.0)
            self.assertNotEqual(renderer.cached_start, prev_start)
            renderer.close()

    def test_loopback_stream_server_serves_frames_rejects_bad_paths_and_deactivates(self):
        with tempfile.TemporaryDirectory() as directory:
            guide_file = Path(directory) / 'guide.json'
            now = 1800000000000
            guide_file.write_text(json.dumps({
                'now': now, 'clock': '3:12 PM', 'headers': ['3:00 PM', '3:30 PM', '4:00 PM'],
                'scroll': {'startedAt': now, 'offsetRows': 2, 'pixelsPerSecond': 22},
                'channels': [{'channel': 1, 'kind': 'video', 'title': 'Show 1',
                              'programs': [{'title': 'Show 1', 'startsAt': now - 1000, 'endsAt': now + 3600000}]}],
            }), encoding='utf-8')
            created = []

            def factory():
                c = FakeCanvas()
                created.append(c)
                return c

            srv = guide_stream.GuideStreamServer(canvas_factory=factory, max_frames=3)
            try:
                url = srv.activate(guide_file)
                self.assertTrue(url.startswith('http://127.0.0.1:'))
                with urllib.request.urlopen(url, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    data = resp.read()
                self.assertEqual(len(data), 3 * guide_stream.FRAME_SIZE)

                bad_url = f'http://127.0.0.1:{srv.port}/wrong/guide.raw'
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(bad_url, timeout=5)
                self.assertEqual(ctx.exception.code, 404)

                srv.deactivate()
                with self.assertRaises(urllib.error.HTTPError) as ctx2:
                    urllib.request.urlopen(url, timeout=5)
                self.assertEqual(ctx2.exception.code, 503)
                self.assertTrue(all(c.closed for c in created))
            finally:
                srv.close()

    def test_offline_usb_guide_replaces_news_and_weather_with_setup_message(self):
        with tempfile.TemporaryDirectory() as directory:
            guide_file = Path(directory) / 'guide.json'
            now = 1800000000000
            guide_file.write_text(json.dumps({
                'now': now, 'clock': '3:12 PM', 'headers': ['3:00 PM', '3:30 PM', '4:00 PM'],
                'offlineUsb': True,
                'online': {'offlineUsb': True, 'headlines': ['Should not appear']},
                'channels': [{'channel': 1, 'kind': 'video', 'title': 'USB Show',
                              'programs': [{'title': 'USB Show', 'startsAt': now - 1000, 'endsAt': now + 3600000}]}],
            }), encoding='utf-8')
            canvas = FakeCanvas()
            renderer = guide_stream.GuideRenderer(guide_file, canvas=canvas)
            renderer.render_frame(now, tick=1.0)
            hdr_texts = canvas.renders[0][2]
            self.assertIn('Network not available.', hdr_texts)
            self.assertIn('Restart with no USB drive connected to configure network.', hdr_texts)
            self.assertNotIn('WORLD NEWS', hdr_texts)
            self.assertNotIn('Should not appear', hdr_texts)
            renderer.close()

    def test_extract_mp3_audio_frames_and_music_stream_looping(self):
        # Build synthetic ID3v2 header (10 + 5 bytes) + valid 417-byte MPEG-1 Layer III 128kbps 44.1kHz frames + ID3v1 tail.
        # Header: 0xFF 0xFB (MPEG1 Layer3), 0x90 (128kbps idx=9, 44100Hz idx=0, pad=0) -> 417 bytes/frame, ~0.026122s/frame
        id3v2 = b'ID3\x03\x00\x00\x00\x00\x00\x05hello'
        frame_hdr = b'\xff\xfb\x90\x64'
        frame0 = frame_hdr + b'\xaa' * (417 - 4)
        frame1 = frame_hdr + b'\xbb' * (417 - 4)
        frame2 = frame_hdr + b'\xcc' * (417 - 4)
        frame3 = frame_hdr + b'\xdd' * (417 - 4)
        frames = frame0 + frame1 + frame2 + frame3
        id3v1 = b'TAG' + b'\x00' * 125
        stripped = guide_stream.extract_mp3_audio_frames(id3v2 + frames + id3v1)
        self.assertEqual(stripped, frames)

        # Offset 0.06s -> past frames 0+1 (0.05224s) into frame2 (byte offset 834)
        self.assertEqual(guide_stream.mp3_start_byte_for_offset(stripped, 0.06), 834)
        # Wraparound past total duration (~0.1045s): 0.1645s -> same ~0.06s -> frame2 (834)
        self.assertEqual(guide_stream.mp3_start_byte_for_offset(stripped, 0.1044898 + 0.06), 834)

        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            guide_file = tmp / 'guide.json'
            mp3_file = tmp / 'guide-music.mp3'
            now = 1800000000000
            guide_file.write_text(json.dumps({'now': now, 'channels': []}), encoding='utf-8')
            mp3_file.write_bytes(id3v2 + frames + id3v1)

            srv = guide_stream.GuideStreamServer(canvas_factory=FakeCanvas, max_frames=1)
            try:
                started_ms = (guide_stream.time.time() - 0.06) * 1000.0
                srv.activate(guide_file, music_path=mp3_file, music_started_at=started_ms, music_duration=0.10449)
                music_url = srv.music_url()
                self.assertIsNotNone(music_url)
                with urllib.request.urlopen(music_url, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    # Starts at frame2 (or frame3 depending on 1-2ms jitter), then wraps cleanly back to frame0
                    chunk = resp.read(len(frame2) + len(frame3) + len(frames))
                self.assertIn(frame0 + frame1, chunk)
                self.assertTrue(chunk.startswith(frame2) or chunk.startswith(frame3))
                srv.deactivate()
                self.assertIsNone(srv.music_url())
            finally:
                srv.close()


if __name__ == '__main__':
    unittest.main()
