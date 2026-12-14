import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
import threading
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pi'))
import infrared

class IrTests(unittest.TestCase):
    def test_linux_scancode_frames_preserve_protocol_64bit_code_and_repeat_toggle(self):
        data=infrared.SCANCODE.pack(12345,3,9,0,0x123456789abcdef0)
        frame=list(infrared.decode_frames(data))[0]
        self.assertEqual(frame,{'timestamp':12345,'protocol':9,'scancode':'0x123456789abcdef0','toggle':True,'repeat':True})
        self.assertEqual(infrared.SCANCODE.size,24)
        with self.assertRaises(ValueError):list(infrared.decode_frames(data[:-1]))

    def test_reader_closes_its_own_descriptor_if_linux_mode_setup_fails(self):
        fake=SimpleNamespace(ioctl=lambda *args:(_ for _ in ()).throw(OSError('unsupported mode')))
        with patch.dict(sys.modules,{'fcntl':fake}),patch.object(infrared.os,'O_NONBLOCK',2048,create=True),patch.object(infrared,'gpio_receivers',return_value=iter([Path('/dev/lirc2')])),patch.object(infrared.os,'open',return_value=42),patch.object(infrared.os,'close') as close:
            with self.assertRaises(OSError):infrared.KernelReader()
            close.assert_called_once_with(42)

    def test_worker_discards_old_frames_and_tags_new_frames_with_the_current_learning_request(self):
        sent=[];closed=[]
        worker=infrared.IrWorker(lambda event:(sent.append(event),worker.stopping.set()))
        class Reader:
            def __init__(self): self.first=True
            def read(self):
                if self.first:
                    self.first=False
                    return [{'timestamp':999,'protocol':9,'scancode':'0x10','repeat':False,'toggle':False},{'timestamp':1001,'protocol':9,'scancode':'0x11','repeat':False,'toggle':False}]
                worker.stopping.wait(.01)
                return []
            def close(self):closed.append(True)
        worker.reader_factory=Reader
        with patch.object(infrared.time,'monotonic_ns',return_value=1000):worker.configure({'enabled':True,'learningId':'learn-one'})
        worker.start();worker.thread.join(2);worker.close()
        self.assertEqual(len(sent),1);self.assertEqual(sent[0]['scancode'],'0x11');self.assertEqual(sent[0]['learningId'],'learn-one')
        self.assertNotIn('timestamp',sent[0]);self.assertEqual(closed,[True])
        worker.configure({'enabled':False});self.assertFalse(worker.status()['ready'])

    def test_network_failure_does_not_replay_an_old_power_press(self):
        attempts=[]
        def fail(value):
            attempts.append(value)
            raise OSError('server down')
        worker=infrared.IrWorker(fail)
        with patch.object(infrared.time,'monotonic_ns',return_value=1000):worker.configure({'enabled':True})
        worker.frames.put((1001,{'protocol':9,'scancode':'0x10'}))
        worker.frames.put((1001,{'protocol':9,'scancode':'0x10'}))
        sender=threading.Thread(target=worker.send_frames,daemon=True)
        with patch.object(infrared.time,'monotonic_ns',return_value=2000):
            sender.start()
            for _ in range(100):
                if worker.frames.empty(): break
                worker.stopping.wait(.01)
            worker.stopping.set();sender.join(1)
        self.assertEqual(len(attempts),1)

    def test_reader_keeps_collecting_buttons_while_a_send_is_blocked(self):
        sending=threading.Event();reading=threading.Event();release=threading.Event()
        def send(frame):
            sending.set();release.wait(2)
        worker=infrared.IrWorker(send)
        class Reader:
            def __init__(self): self.first=True
            def read(self):
                if self.first:
                    self.first=False
                    return [{'timestamp':infrared.time.monotonic_ns(),'protocol':9,'scancode':'0x10'}]
                reading.set();worker.stopping.wait(.01);return []
            def close(self):pass
        worker.reader_factory=Reader;worker.configure({'enabled':True});worker.start()
        try:
            self.assertTrue(sending.wait(1));self.assertTrue(reading.wait(1))
        finally:
            release.set();worker.close()

    def test_worker_drops_noisy_imon_protocol_frames_and_prepare_script_restricts_decoders(self):
        sent=[]
        worker=infrared.IrWorker(lambda event:(sent.append(event),worker.stopping.set()))
        class Reader:
            def __init__(self): self.first=True
            def read(self):
                if self.first:
                    self.first=False
                    return [
                        {'timestamp':1001,'protocol':23,'scancode':'0x7fffffff','repeat':False,'toggle':False},
                        {'timestamp':1002,'protocol':10,'scancode':'0x860500','repeat':False,'toggle':False},
                    ]
                worker.stopping.wait(.01)
                return []
            def close(self):pass
        worker.reader_factory=Reader
        with patch.object(infrared.time,'monotonic_ns',return_value=1000):
            worker.configure({'enabled':True})
        worker.start();worker.thread.join(2);worker.close()
        self.assertEqual(len(sent),1)
        self.assertEqual(sent[0]['protocol'],10)
        self.assertEqual(sent[0]['scancode'],'0x860500')

        prep=(Path(__file__).resolve().parents[1]/'pi/prepare-ir.sh').read_text(encoding='utf-8')
        self.assertIn('-p lirc -p nec -p rc-5 -p rc-6 -p jvc -p sony',prep)
        self.assertNotIn('-p all',prep)
        self.assertNotIn('imon',prep)

if __name__=='__main__':unittest.main()
