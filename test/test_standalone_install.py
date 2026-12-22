"""Run the installer's real tar selection against a small Node-shaped archive."""
import io
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

INSTALLER=Path(__file__).resolve().parents[1]/'pi/install-standalone.sh'
SOURCE=INSTALLER.read_text(encoding='utf-8')
TAR_LINE=next(line.strip() for line in SOURCE.splitlines() if line.strip().startswith('tar -xJf '))
SPACE_CHECK=SOURCE.split('python3 - "$cb_temp" /opt <<\'PY\'\n',1)[1].split('\nPY\n',1)[0]

class StandaloneInstallTests(unittest.TestCase):
    def extract(self,directory,license=True):
        prefix='node-v22.99.0-linux-arm64'
        archive=directory/(prefix+'.tar.xz')
        members={'bin/node':b'fixture executable','include/node/openssl/archs/linux64-loongarch64/header.h':b'x'*1048576,
                 'share/man/man1/node.1':b'not needed','lib/node_modules/npm/package.json':b'not needed'}
        if license:members['LICENSE']=b'fixture license'
        with tarfile.open(archive,'w:xz') as bundle:
            for name,data in members.items():
                entry=tarfile.TarInfo(prefix+'/'+name);entry.size=len(data)
                bundle.addfile(entry,io.BytesIO(data))
        (directory/'node').mkdir()
        values={'$cb_temp':str(directory),'$cb_archive':archive.name,'$cb_node_prefix':prefix}
        command=shlex.split(TAR_LINE)
        command[0]=shutil.which('tar')
        for index,arg in enumerate(command[1:],1):
            for variable,value in values.items():arg=arg.replace(variable,value)
            command[index]=arg
        return subprocess.run(command,capture_output=True,text=True)

    @unittest.skipUnless(shutil.which('tar'),'tar is unavailable')
    def test_node_headers_npm_and_docs_are_never_extracted(self):
        with tempfile.TemporaryDirectory(prefix='channelbox-node-runtime-') as temporary:
            directory=Path(temporary);result=self.extract(directory)
            self.assertEqual(result.returncode,0,result.stderr)
            files={file.relative_to(directory/'node').as_posix() for file in (directory/'node').rglob('*') if file.is_file()}
            self.assertEqual(files,{'bin/node','LICENSE'})
            self.assertEqual((directory/'node/bin/node').read_bytes(),b'fixture executable')

    @unittest.skipUnless(shutil.which('tar'),'tar is unavailable')
    def test_a_missing_required_runtime_member_fails_before_installing(self):
        with tempfile.TemporaryDirectory(prefix='channelbox-node-runtime-') as temporary:
            self.assertNotEqual(self.extract(Path(temporary),license=False).returncode,0)

    def test_disk_space_preflight_handles_shared_and_separate_filesystems(self):
        def check(free,devices):
            with patch.object(sys,'argv',['installer','/var/tmp/stage','/opt']),\
                 patch.object(os,'stat',side_effect=lambda folder:SimpleNamespace(st_dev=devices[folder])),\
                 patch.object(shutil,'disk_usage',side_effect=lambda folder:SimpleNamespace(free=free[folder]*1024*1024)):
                exec(compile(SPACE_CHECK,str(INSTALLER),'exec'),{})
        same={'/var/tmp/stage':1,'/opt':1}
        check({'/var/tmp/stage':1024,'/opt':1024},same)
        with self.assertRaisesRegex(SystemExit,'448 MiB'):
            check({'/var/tmp/stage':208,'/opt':208},same)
        separate={'/var/tmp/stage':1,'/opt':2}
        check({'/var/tmp/stage':256,'/opt':192},separate)
        with self.assertRaisesRegex(SystemExit,'192 MiB'):
            check({'/var/tmp/stage':256,'/opt':100},separate)

    def test_channelbox_service_quotes_multi_flag_node_options(self):
        self.assertIn(
            'Environment="NODE_OPTIONS=--max-old-space-size=96 --dns-result-order=ipv4first --no-network-family-autoselection"',
            SOURCE,
        )

    def test_installer_caps_tailscaled_memory_and_disables_apt_daily_timers(self):
        self.assertIn('GOMEMLIMIT=32MiB', SOURCE)
        self.assertIn('GOGC=25', SOURCE)
        self.assertIn('apt-daily.timer', SOURCE)
        self.assertIn('apt-daily-upgrade.timer', SOURCE)
        self.assertIn('cmp -s "$cb_temp/tailscale-memory.conf" "$cb_ts_dropin"', SOURCE)
        self.assertLess(
            SOURCE.index('sudo systemctl stop channelbox-client.service'),
            SOURCE.index('tailscaled.service.d/channelbox-memory.conf'),
        )
        self.assertLess(
            SOURCE.index('sudo systemctl stop channelbox.service'),
            SOURCE.index('sudo systemctl daemon-reload'),
        )

if __name__=='__main__':unittest.main()
