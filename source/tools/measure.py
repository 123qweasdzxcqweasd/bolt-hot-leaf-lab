"""Correctness-gated, randomized block measurements; Python standard library only."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import statistics
import subprocess
import time


def digest(data):
    return hashlib.sha256(data).hexdigest()


def invoke(command, cwd, timeout):
    start = time.perf_counter_ns()
    result = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    elapsed = (time.perf_counter_ns() - start) / 1e9
    return result, elapsed


def paired_interval(ratios, seed=20261117, draws=2000):
    if not ratios or any(not math.isfinite(x) or x <= 0 for x in ratios):
        raise ValueError('Ratios must be finite positive samples')
    rng = random.Random(seed)
    estimates = sorted(statistics.median(rng.choices(ratios, k=len(ratios))) for _ in range(draws))
    return [estimates[int(0.025 * draws)], estimates[min(draws - 1, int(0.975 * draws))]]


def validate_spec(spec):
    names = [item['name'] for item in spec['variants']]
    if len(names) < 2 or len(set(names)) != len(names):
        raise ValueError('At least two uniquely named variants are required')
    if spec.get('reference', 'original') not in names:
        raise ValueError('The correctness reference must be a variant')
    if spec.get('timing_reference', 'baseline') not in names:
        raise ValueError('The timing reference must be a variant')
    cases = spec['cases']
    if not cases or len({c['name'] for c in cases}) != len(cases):
        raise ValueError('Cases must be nonempty and uniquely named')
    for variant in spec['variants']:
        if not variant['command'] or not all(isinstance(x, str) for x in variant['command']):
            raise ValueError('Each command must be an argument list')


def measure(spec, output, rounds=15, warmups=2, seed=20261117, cpu=None):
    validate_spec(spec)
    if rounds < 5 or warmups < 1:
        raise ValueError('Use at least five measured rounds and one warmup')
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    (output / 'spec.json').write_text(json.dumps(spec, indent=2) + '\n', encoding='utf-8')
    variants = {v['name']: v for v in spec['variants']}
    reference = spec.get('reference', 'original')
    timing_reference = spec.get('timing_reference', 'baseline')
    timeout = spec.get('timeout_seconds', 120)
    rng = random.Random(seed)
    saved_affinity = None
    if cpu is not None:
        if not hasattr(os, 'sched_setaffinity'):
            raise ValueError('CPU affinity requires Linux')
        saved_affinity = os.sched_getaffinity(0)
        os.sched_setaffinity(0, {cpu})
    metadata = {'rounds': rounds, 'warmups': warmups, 'random_seed': seed, 'cpu': cpu, 'binary_files': {}}
    for name, variant in variants.items():
        path = Path(variant['command'][0])
        if path.is_file():
            metadata['binary_files'][name] = {'path': str(path), 'sha256': digest(path.read_bytes()), 'file_bytes': path.stat().st_size}
    results = []
    try:
        with (output / 'samples.jsonl').open('w', encoding='utf-8') as samples, (output / 'correctness.jsonl').open('w', encoding='utf-8') as correctness:
            for case in spec['cases']:
                case_name = case['name']
                cwd = case.get('cwd')
                args = case.get('args', [])
                ref, _ = invoke(variants[reference]['command'] + args, cwd, timeout)
                if ref.returncode:
                    raise RuntimeError(f'Original program failed for {case_name}: {ref.returncode}, {ref.stderr[:200]!r}')
                expected = digest(ref.stdout)
                measured = {name: [] for name in variants}

                def check(name, phase, block):
                    command = variants[name]['command'] + args
                    result, seconds = invoke(command, cwd, timeout)
                    row = {'case': case_name, 'variant': name, 'phase': phase, 'block': block, 'seconds': seconds, 'command': command, 'returncode': result.returncode, 'stdout_sha256': digest(result.stdout), 'stderr_sha256': digest(result.stderr)}
                    target = samples if phase == 'measurement' else correctness
                    target.write(json.dumps(row) + '\n')
                    target.flush()
                    if result.returncode != 0 or row['stdout_sha256'] != expected:
                        (output / 'failed-stdout.bin').write_bytes(result.stdout)
                        (output / 'failed-stderr.bin').write_bytes(result.stderr)
                        raise RuntimeError(f'Correctness failure: {case_name}/{name}; performance results are invalid')
                    return seconds

                for name in variants:
                    for block in range(warmups):
                        check(name, 'warmup', block)
                if case.get('timed', True) is False:
                    results.append({'case': case_name, 'correctness': 'passed', 'timed': False})
                    continue
                for block in range(rounds):
                    order = list(variants)
                    rng.shuffle(order)
                    for name in order:
                        measured[name].append(check(name, 'measurement', block))
                case_result = {'case': case_name, 'role': case.get('role', 'unspecified'), 'correctness': 'passed', 'timed': True, 'variants': {}}
                for name, values in measured.items():
                    ratios = [a / b for a, b in zip(measured[timing_reference], values)]
                    case_result['variants'][name] = {
                        'median_seconds': statistics.median(values),
                        'min_seconds': min(values), 'max_seconds': max(values),
                        'coefficient_of_variation': statistics.stdev(values) / statistics.mean(values),
                        'speedup_median_paired_ratio': statistics.median(ratios),
                        'speedup_bootstrap_95_ci': paired_interval(ratios, seed),
                        'timing_reference': timing_reference,
                        'short_run_warning': min(values) < 0.1,
                    }
                results.append(case_result)
        for name, info in metadata['binary_files'].items():
            if digest(Path(info['path']).read_bytes()) != info['sha256']:
                raise RuntimeError(f'Binary changed during measurement: {name}')
        summary = {'status': 'passed', 'metadata': metadata, 'results': results, 'interpretation': 'Speedup > 1 means faster than timing_reference. This is not proof of universal non-regression. PMU counters are not measured by this script.'}
        (output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
        return summary
    except Exception as exc:
        (output / 'failure.json').write_text(json.dumps({'status': 'failed', 'reason': str(exc), 'metadata': metadata}, indent=2) + '\n', encoding='utf-8')
        raise
    finally:
        if saved_affinity is not None:
            os.sched_setaffinity(0, saved_affinity)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('spec', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--rounds', type=int, default=15)
    parser.add_argument('--warmups', type=int, default=2)
    parser.add_argument('--cpu', type=int)
    args = parser.parse_args()
    result = measure(json.loads(args.spec.read_text(encoding='utf-8')), args.out, args.rounds, args.warmups, cpu=args.cpu)
    print(json.dumps(result, indent=2))
