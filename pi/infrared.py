"""Read kernel-decoded IR frames. No lircd daemon or desktop is required."""
from pathlib import Path
import os
import select
import struct
import threading
import time
import queue

# Linux UAPI include/uapi/linux/lirc.h, ARM/ARM64 generic ioctl encoding.
SCANCODE = struct.Struct('=QHHIQ')
LIRC_SET_REC_MODE = 0x40046912
LIRC_MODE_SCANCODE = 0x00000008
# Protocol 23 (iMon) lacks a preamble/checksum and decodes ambient flicker as fake keys.
IGNORED_PROTOCOLS = frozenset({23})

def decode_frames(data):
    if len(data) % SCANCODE.size: raise ValueError('Incomplete IR frame')
    for offset in range(0, len(data), SCANCODE.size):
        timestamp, flags, protocol, _keycode, scancode = SCANCODE.unpack_from(data, offset)
        yield {'timestamp': timestamp, 'protocol': protocol, 'scancode': hex(scancode),
               'toggle': bool(flags & 1), 'repeat': bool(flags & 2)}

def gpio_receivers(root=Path('/sys/class/rc')):
    for rc in sorted(root.glob('rc*')):
        driver = (rc / 'device/driver').resolve().name.replace('-', '_')
        if 'gpio_ir' not in driver: continue
        for node in sorted(rc.glob('lirc*')):
            if node.name[4:].isdigit(): yield Path('/dev') / node.name

class KernelReader:
    def __init__(self):
        import fcntl
        devices = list(gpio_receivers())
        if not devices: raise RuntimeError('IR hardware not configured. Run install-ir.sh and reboot the Pi once.')
        self.fd = os.open(devices[0], os.O_RDONLY | os.O_NONBLOCK)
        try: fcntl.ioctl(self.fd, LIRC_SET_REC_MODE, struct.pack('=I', LIRC_MODE_SCANCODE))
        except Exception: os.close(self.fd); raise
    def read(self):
        if not select.select([self.fd], [], [], .2)[0]: return []
        data = os.read(self.fd, SCANCODE.size * 32)
        if not data: raise RuntimeError('IR receiver disconnected')
        return list(decode_frames(data))
    def close(self): os.close(self.fd)

class IrWorker:
    def __init__(self, send, reader_factory=KernelReader):
        self.send = send; self.reader_factory = reader_factory
        self.lock = threading.Lock(); self.stopping = threading.Event()
        self.enabled = False; self.learning_id = None; self.barrier = 0
        self.ready = False; self.error = ''; self.thread = None
        self.frames = queue.Queue()
        self.sender = None
    def start(self):
        self.sender = threading.Thread(target=self.send_frames, name='ChannelBox-IR-send', daemon=True)
        self.sender.start()
        self.thread = threading.Thread(target=self.run, name='ChannelBox-IR', daemon=True); self.thread.start()
    def configure(self, desired):
        with self.lock:
            enabled = desired.get('enabled') is True; learning = desired.get('learningId')
            if enabled != self.enabled or learning != self.learning_id: self.barrier = time.monotonic_ns()
            self.enabled = enabled; self.learning_id = learning
            if not enabled: self.ready = False; self.error = ''
    def status(self):
        with self.lock: return {'supported': True, 'ready': self.ready, 'error': self.error}
    def close(self):
        self.stopping.set()
        if self.thread: self.thread.join(timeout=5)
        if self.sender: self.sender.join(timeout=5)
    def send_frames(self):
        while not self.stopping.is_set():
            try: timestamp, frame = self.frames.get(timeout=.2)
            except queue.Empty: continue
            with self.lock:
                if not self.enabled or timestamp < self.barrier: continue
            frame['ageMs'] = max(0, (time.monotonic_ns() - timestamp) / 1_000_000)
            try: self.send(frame)
            except Exception:
                # Discard old presses across a disconnect, never replay power.
                with self.lock:
                    self.error = 'IR signal could not reach the server. Check the PC connection.'
                    self.barrier = time.monotonic_ns()
    def run(self):
        reader = None
        try:
            while not self.stopping.is_set():
                with self.lock: enabled = self.enabled
                if not enabled:
                    if reader: reader.close(); reader = None
                    self.stopping.wait(.2); continue
                try:
                    if reader is None: reader = self.reader_factory()
                    with self.lock: self.ready = True; self.error = ''
                    for frame in reader.read():
                        with self.lock: active, learning, barrier = self.enabled, self.learning_id, self.barrier
                        timestamp = frame.pop('timestamp')
                        if not active or timestamp < barrier: continue
                        if not 1 <= frame['protocol'] <= 255 or frame['protocol'] in IGNORED_PROTOCOLS: continue
                        frame['learningId'] = learning
                        self.frames.put((timestamp, frame))
                except PermissionError:
                    with self.lock: self.ready = False; self.error = 'IR device permission denied. Run install-ir.sh and restart the receiver.'
                    if reader: reader.close(); reader = None
                    self.stopping.wait(2)
                except (OSError, RuntimeError, ValueError) as error:
                    with self.lock: self.ready = False; self.error = str(error)[:400]
                    if reader: reader.close(); reader = None
                    self.stopping.wait(2)
        finally:
            if reader: reader.close()
