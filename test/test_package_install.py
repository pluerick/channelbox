"""Exercise device configuration from the actual deliverable, not the source tree."""
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]

class PackageInstallTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'),'Node is unavailable')
    def test_extracted_bundle_imports_and_configures_a_standalone_device(self):
        with tempfile.TemporaryDirectory(prefix='channelbox-package-') as temporary:
            stage=Path(temporary)/'bundle';stage.mkdir()
            with tarfile.open(ROOT/'channelbox-standalone.tar.gz') as bundle:
                for entry in bundle:
                    self.assertTrue(entry.isfile())
                    destination=(stage/entry.name).resolve()
                    self.assertTrue(destination.is_relative_to(stage.resolve()))
                    destination.parent.mkdir(parents=True,exist_ok=True)
                    destination.write_bytes(bundle.extractfile(entry).read())
            installer=(stage/'pi/install-standalone.sh').read_text()
            probe=installer.split('"$cb_node" --input-type=module - "$cb_root" <<\'JS\'\n',1)[1].split('\nJS\n',1)[0]
            result=subprocess.run([shutil.which('node'),'--input-type=module','-',str(stage)],input=probe,capture_output=True,text=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            data=Path(temporary)/'data';config=Path(temporary)/'config.json'
            config.write_text(json.dumps({'buttons':True,'server':'http://old-pc:8779'}))
            result=subprocess.run([shutil.which('node'),str(stage/'app/scripts/configure-device.mjs'),str(data),str(config)],capture_output=True,text=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            installed=json.loads(config.read_text());state=json.loads((data/'state.json').read_text())
            self.assertTrue(installed['buttons']);self.assertEqual(installed['server'],'http://127.0.0.1:8779')
            self.assertEqual(installed['token'],state['deviceToken'])

if __name__=='__main__':unittest.main()
