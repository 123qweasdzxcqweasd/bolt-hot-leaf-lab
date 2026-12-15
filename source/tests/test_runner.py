import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_experiment as runner


class RunnerFailureTests(unittest.TestCase):
    def options(self, root, action):
        return runner.parser().parse_args([action, '--suite', 'micro', '--out-root', str(root / 'runs'), '--cache', str(root / 'cache')])

    def test_failed_build_stops_before_running_and_preserves_failure_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = self.options(root, 'all')
            with patch.object(runner, 'probe_docker', return_value={'engine_platform': 'linux/amd64'}), patch.object(runner, 'run_logged', side_effect=RuntimeError('controlled build failure')) as commands:
                self.assertEqual(runner.execute(args), 1)
            self.assertEqual(commands.call_count, 1)
            records = list((root / 'runs').glob('*/run-status.json'))
            self.assertEqual(len(records), 1)
            self.assertEqual(json.loads(records[0].read_text())['status'], 'failed')
            self.assertEqual(len(list((root / 'runs').glob('*.zip'))), 1)

    def test_zero_exit_without_real_completion_cannot_claim_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = self.options(root, 'run')
            with patch.object(runner, 'probe_docker', return_value={'engine_platform': 'linux/amd64'}), patch.object(runner, 'run_logged', return_value=None):
                self.assertEqual(runner.execute(args), 1)
            record = json.loads(next((root / 'runs').glob('*/run-status.json')).read_text())
            self.assertEqual(record['status'], 'failed')
            self.assertIn('without completed.json', record['reason'])

    def test_unsupported_architecture_rejected_before_any_experiment(self):
        fake = subprocess.CompletedProcess(['docker'], 0, stdout='linux/aarch64\n', stderr='')
        with patch.object(runner.shutil, 'which', return_value='docker'), patch.object(runner.subprocess, 'run', return_value=fake):
            with self.assertRaisesRegex(RuntimeError, 'Linux amd64'):
                runner.probe_docker()


if __name__ == '__main__':
    unittest.main()
