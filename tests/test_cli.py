from pathlib import Path
from tempfile import TemporaryDirectory
import unittest,subprocess,sys
from appointment_desk.store import Store
class CliTests(unittest.TestCase):
    def test_demo_cli(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"sample.db"
            command=[sys.executable,"-m","appointment_desk","--db",str(path),"demo"]
            self.assertEqual(subprocess.run(command,capture_output=True).returncode,0)
            self.assertEqual(len(Store(path).appointments()),5)
            self.assertEqual(len(Store(path).services()),3)
            self.assertEqual(subprocess.run(command,capture_output=True).returncode,2)
