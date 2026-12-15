import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from measure import measure, paired_interval


class MeasurementTests(unittest.TestCase):
    def spec(self, other="print('ok')"):
        return {
            'reference': 'original', 'timing_reference': 'baseline',
            'variants': [
                {'name': 'original', 'command': [sys.executable, '-c', "print('ok')"]},
                {'name': 'baseline', 'command': [sys.executable, '-c', other]},
            ],
            'cases': [{'name': 'sample', 'args': ['eval-seed=7']}],
        }

    def test_paired_interval_retains_direction(self):
        self.assertEqual(paired_interval([2.0] * 10), [2.0, 2.0])
        self.assertEqual(paired_interval([0.5] * 10), [0.5, 0.5])
        for invalid in [[], [0], [-1], [float('nan')], [float('inf')]]:
            with self.assertRaises(ValueError):
                paired_interval(invalid)

    def test_output_mismatch_never_produces_success_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'bad-output'
            with self.assertRaisesRegex(RuntimeError, 'Correctness failure'):
                measure(self.spec("print('wrong')"), out, rounds=5, warmups=1)
            self.assertTrue((out / 'failure.json').is_file())
            self.assertFalse((out / 'summary.json').exists())
            self.assertEqual((out / 'failed-stdout.bin').read_bytes().strip(), b'wrong')

    def test_nonzero_exit_is_rejected_even_with_matching_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'bad-exit'
            with self.assertRaisesRegex(RuntimeError, 'Correctness failure'):
                measure(self.spec("print('ok'); raise SystemExit(3)"), out, rounds=5, warmups=1)
            self.assertFalse((out / 'summary.json').exists())

    def test_balanced_blocks_raw_data_and_correctness_only_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'balanced'
            spec = self.spec()
            spec['cases'].append({'name': 'boundary', 'args': ['tiny'], 'timed': False})
            result = measure(spec, out, rounds=5, warmups=1)
            rows = [json.loads(line) for line in (out / 'samples.jsonl').read_text().splitlines()]
            self.assertEqual(len(rows), 10)
            for block in range(5):
                self.assertEqual({r['variant'] for r in rows if r['block'] == block}, {'original', 'baseline'})
            self.assertEqual(result['results'][1], {'case': 'boundary', 'correctness': 'passed', 'timed': False})
            self.assertEqual(result['results'][0]['variants']['baseline']['speedup_bootstrap_95_ci'], [1, 1])
            with self.assertRaises(FileExistsError):
                measure(spec, out, rounds=5, warmups=1)

    def test_timeout_invalidates_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = self.spec("import time; time.sleep(2); print('ok')")
            spec['timeout_seconds'] = 0.5
            out = Path(tmp) / 'timeout'
            with self.assertRaises(subprocess.TimeoutExpired):
                measure(spec, out, rounds=5, warmups=1)
            self.assertTrue((out / 'failure.json').exists())
            self.assertFalse((out / 'summary.json').exists())


if __name__ == '__main__':
    unittest.main()
