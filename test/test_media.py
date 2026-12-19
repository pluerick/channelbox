import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('media_helper',Path(__file__).resolve().parents[1]/'pi/media-helper.py')
media=importlib.util.module_from_spec(spec);spec.loader.exec_module(media)

class MediaTests(unittest.TestCase):
    def test_only_usb_filesystems_are_mounted_read_only_and_labels_are_not_paths(self):
        devices=[{'path':'/dev/mmcblk0','type':'disk','tran':None,'children':[{'path':'/dev/mmcblk0p2','type':'part','fstype':'ext4','mountpoints':['/']}]},
          {'path':'/dev/sda','type':'disk','tran':'usb','children':[{'path':'/dev/sda1','type':'part','fstype':'exfat','uuid':'abc-123','label':'../../unsafe','mountpoints':[]}]},
          {'path':'/dev/sdb','type':'disk','tran':'usb','fstype':'crypto_LUKS','uuid':'secret','mountpoints':[]}]
        calls=[]
        def run(args,**kwargs):
            calls.append(args)
            return SimpleNamespace(stdout=json.dumps({'blockdevices':devices}) if 'lsblk' in args[0] else '')
        with tempfile.TemporaryDirectory() as directory:
            result=media.scan(run,Path(directory))
            self.assertEqual(len(result['roots']),1)
            self.assertEqual(Path(result['roots'][0]['path']).name,'abc-123')
            self.assertEqual(len(result['warnings']),1)
            lsblk_calls=[call for call in calls if 'lsblk' in call[0]]
            self.assertEqual(len(lsblk_calls),1)
            cols=lsblk_calls[0][lsblk_calls[0].index('--output')+1].split(',')
            self.assertIn('NAME',cols)
            self.assertIn('PKNAME',cols)
            mounts=[call for call in calls if call[0].endswith('/mount')]
            self.assertEqual(len(mounts),1)
            self.assertIn('ro,nodev,nosuid,noexec',mounts[0][2])
            self.assertEqual(mounts[0][-2],'/dev/sda1')
    def test_flat_lsblk_output_uses_pkname_and_mounts_vfat_usb_partition(self):
        devices=[
          {'name':'/dev/sda','pkname':None,'path':'/dev/sda','type':'disk','tran':'usb','fstype':None,'mountpoints':[]},
          {'name':'/dev/sda1','pkname':'/dev/sda','path':'/dev/sda1','type':'part','tran':None,'fstype':'vfat','label':'MEDIASTUFF','uuid':'9EEB-4985','mountpoints':[]},
        ]
        calls=[]
        def run(args,**kwargs):
            calls.append(args)
            return SimpleNamespace(stdout=json.dumps({'blockdevices':devices}) if 'lsblk' in args[0] else '')
        with tempfile.TemporaryDirectory() as directory:
            result=media.scan(run,Path(directory))
            self.assertEqual(len(result['roots']),1)
            self.assertEqual(Path(result['roots'][0]['path']).name,'9EEB-4985')
            mounts=[call for call in calls if call[0].endswith('/mount')]
            self.assertEqual(len(mounts),1)
            self.assertEqual(mounts[0][2],'ro,nodev,nosuid,noexec,umask=022')
            self.assertEqual(mounts[0][-2],'/dev/sda1')
    def test_nested_usb_child_without_tran_mounts_cleanly(self):
        devices=[{'name':'/dev/sda','pkname':None,'path':'/dev/sda','type':'disk','tran':'usb','fstype':None,'mountpoints':[],
          'children':[{'name':'/dev/sda1','pkname':'/dev/sda','path':'/dev/sda1','type':'part','tran':None,'fstype':'vfat','label':'MEDIASTUFF','uuid':'9EEB-4985','mountpoints':[]}]}]
        def run(args,**kwargs):
            return SimpleNamespace(stdout=json.dumps({'blockdevices':devices}) if 'lsblk' in args[0] else '')
        with tempfile.TemporaryDirectory() as directory:
            result=media.scan(run,Path(directory))
            self.assertEqual(len(result['roots']),1)
            self.assertEqual(Path(result['roots'][0]['path']).name,'9EEB-4985')
    def test_a_usb_drive_already_mounted_is_returned_without_remounting(self):
        calls=[]
        def run(args,**kwargs):
            calls.append(args)
            return SimpleNamespace(stdout=json.dumps({'blockdevices':[{'type':'disk','tran':'usb','path':'/dev/sda','fstype':'ntfs','label':'Movies','mountpoints':['/media/pi/Movies']}]}))
        result=media.scan(run)
        self.assertEqual(result['roots'][0]['path'],'/media/pi/Movies')
        self.assertEqual(len(calls),1)
    def test_unlocked_usb_volume_can_reuse_its_existing_mount(self):
        def run(args,**kwargs):
            return SimpleNamespace(stdout=json.dumps({'blockdevices':[{'type':'disk','tran':'usb','path':'/dev/sda',
              'children':[{'type':'crypt','path':'/dev/mapper/media','fstype':'ext4','mountpoints':['/media/unlocked']}]}]}))
        result=media.scan(run)
        self.assertEqual(result['roots'][0]['path'],'/media/unlocked')
    def test_stale_mount_for_removed_usb_device_is_lazily_unmounted(self):
        calls=[]
        def run(args,**kwargs):
            calls.append(args)
            return SimpleNamespace(stdout=json.dumps({'blockdevices':[]}) if 'lsblk' in args[0] else '')
        with tempfile.TemporaryDirectory() as directory:
            base=Path('/media/channelbox')
            stale='/media/channelbox/OLD-USB'
            mounts=Path(directory)/'mounts'
            mounts.write_text(f'/dev/sda1 {stale} vfat ro 0 0\n/dev/mmcblk0p2 / ext4 rw 0 0\n',encoding='utf-8')
            result=media.scan(run,base=base,mounts_path=mounts,device_exists=lambda dev: False)
            self.assertEqual(result['roots'],[])
            umounts=[call for call in calls if call[0].endswith('/umount')]
            self.assertEqual(umounts,[['/usr/bin/umount','-l',stale]])
