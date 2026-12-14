"""Exercise the actual installer's boot edit against temporary config files."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

INSTALLER=Path(__file__).resolve().parents[1]/'pi/install-ir.sh'
BOOT_EDIT=INSTALLER.read_text().split("<<'PY'\n",1)[1].split('\nPY\n',1)[0]

class BootConfigTests(unittest.TestCase):
    def run_edit(self,path):
        with patch.object(sys,'argv',['configure-ir',str(path)]):exec(compile(BOOT_EDIT,str(INSTALLER),'exec'),{})
    def test_new_overlay_is_global_and_repeating_the_install_does_not_duplicate_it(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'config.txt';path.write_text('[pi4]\narm_boost=1\n')
            self.run_edit(path);first=path.read_text();self.assertIn('[all]\n# ChannelBox',first)
            self.assertEqual(first.count('dtoverlay=gpio-ir,gpio_pin=23'),1)
            self.run_edit(path);self.assertEqual(path.read_text(),first)
    def test_an_existing_global_overlay_is_reused_and_conflicting_pin_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'config.txt';original='[all]\ndtoverlay=gpio-ir,gpio_pin=23\n'
            path.write_text(original);self.run_edit(path);self.assertEqual(path.read_text(),original)
            original='[all]\ndtoverlay=gpio-ir,gpio_pin=18\n';path.write_text(original)
            with self.assertRaises(SystemExit):self.run_edit(path)
            self.assertEqual(path.read_text(),original)

if __name__=='__main__':unittest.main()
