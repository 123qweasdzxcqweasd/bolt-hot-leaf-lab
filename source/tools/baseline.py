"""Linux x86_64 baseline: ELF build -> real profile -> BOLT -> correctness -> measurements."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import time
import uuid

from doctor import probe
from measure import measure
from elf_metrics import inspect_elf
import re

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, help='New results directory; an existing directory is never overwritten')
    parser.add_argument('--bolt', default='llvm-bolt')
    parser.add_argument('--profile', choices=['instrumentation', 'perf'], default='instrumentation')
    parser.add_argument('--cases', type=Path, default=ROOT / 'workloads' / 'cases.json')
    parser.add_argument('--rounds', type=int, default=15)
    parser.add_argument('--warmups', type=int, default=2)
    parser.add_argument('--cpu', type=int)
    parser.add_argument('--patched-bolt', help='Optional modified BOLT for off/on comparison')
    parser.add_argument('--naive-align16', action='store_true', help='Also measure unguarded global 16-byte function alignment')
    parser.add_argument('--new-option', action='append', default=[], help='Use --new-option=--your-option; no option is invented by this scaffold')
    args = parser.parse_args()
    if args.rounds < 5 or args.warmups < 1:
        parser.error('At least five rounds and one warmup are required')
    if bool(args.patched_bolt) != bool(args.new_option):
        parser.error('--patched-bolt and at least one --new-option must be supplied together')
    if platform.system() != 'Linux' or platform.machine().lower() not in ('amd64', 'x86_64'):
        parser.error('Linux x86_64 is required. Use the Docker image or a Linux host; Windows PE files are not baseline ELF inputs.')
    bolt = shutil.which(args.bolt)
    compiler = shutil.which('gcc')
    readelf = shutil.which('readelf')
    patched = shutil.which(args.patched_bolt) if args.patched_bolt else None
    if not all([bolt, compiler, readelf]) or (args.patched_bolt and not patched):
        parser.error('Missing executable: require gcc, readelf, baseline llvm-bolt, and the requested patched BOLT')
    if args.profile == 'perf' and not all(shutil.which(x) for x in ['perf', 'perf2bolt']):
        parser.error('perf mode requires perf and perf2bolt; instrumentation mode does not')
    lock = json.loads((ROOT / 'baseline.lock.json').read_text(encoding='utf-8'))
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:6]
    out = (args.out or ROOT / 'runs' / stamp).resolve()
    out.mkdir(parents=True, exist_ok=False)
    logs = out / 'logs'
    logs.mkdir()
    (out / 'environment.json').write_text(json.dumps(probe(), indent=2) + '\n', encoding='utf-8')
    (out / 'baseline.lock.json').write_text(json.dumps(lock, indent=2) + '\n', encoding='utf-8')
    counter = 0

    def run(command, label):
        nonlocal counter
        counter += 1
        start = time.perf_counter()
        result = subprocess.run([str(x) for x in command], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900)
        base = logs / f'{counter:03d}-{label}'
        base.with_suffix('.stdout').write_bytes(result.stdout)
        base.with_suffix('.stderr').write_bytes(result.stderr)
        base.with_suffix('.json').write_text(json.dumps({'command': [str(x) for x in command], 'returncode': result.returncode, 'seconds': time.perf_counter() - start}, indent=2) + '\n', encoding='utf-8')
        if result.returncode:
            raise RuntimeError(f'{label} failed with exit code {result.returncode}; inspect {base}.stderr')
        return result

    try:
        version_result = run([bolt, '--version'], 'baseline-version')
        version = (version_result.stdout + version_result.stderr).decode(errors='replace')
        if lock['revision'][:12] not in version:
            raise RuntimeError('Baseline BOLT does not report the pinned revision; build the pinned source before collecting formal results')
        if patched:
            patched_version = run([patched, '--version'], 'patched-version')
            if lock['revision'][:12] not in (patched_version.stdout+patched_version.stderr).decode(errors='replace'):
                raise RuntimeError('Patched tool revision mismatch')
            help_result = run([patched, '--help-hidden'], 'patched-options')
            help_text = (help_result.stdout + help_result.stderr).decode(errors='replace')
            for option in args.new_option:
                key = option.split('=', 1)[0].lstrip('-')
                if key not in help_text:
                    raise RuntimeError('Patched BOLT does not advertise requested option: ' + key)
        configs = json.loads(args.cases.read_text(encoding='utf-8'))
        all_summaries = {}
        for name, config in configs.items():
            directory = out / name
            directory.mkdir()
            original = directory / 'original'
            if 'source' in config:
                run([compiler, '-O2', '-g', '-std=c11', '-fno-pie', '-no-pie', '-fno-omit-frame-pointer', '-fno-reorder-blocks-and-partition', '-Wl,--emit-relocs', '-Wl,--build-id=sha1', ROOT / config['source'], '-o', original], name + '-compile')
            else:
                shutil.copy2(Path(config['binary']).resolve(), original)
            with original.open('rb') as input_binary:
                header = input_binary.read(64)
            if header[:6] != b'\x7fELF\x02\x01' or struct.unpack_from('<H', header, 18)[0] != 62:
                raise RuntimeError('Expected an ELF64 little-endian x86_64 input')
            sections = run([readelf, '-W', '-S', original], name + '-sections').stdout
            if b'.symtab' not in sections or b'.rela.text ' not in sections:
                raise RuntimeError('Input must contain .symtab and .rela.text')
            expected_train = run([original, *config['train_args']], name + '-train-reference').stdout
            profile = directory / 'training.fdata'
            if args.profile == 'instrumentation':
                instrumented = directory / 'instrumented'
                run([bolt, original, '-instrument', '-instrumentation-file=' + str(profile), '-instrumentation-binpath=' + str(instrumented), '-instrumentation-file-append-pid=0', '-instrumentation-sleep-time=0', '-o', instrumented], name + '-instrument')
                actual = run([instrumented, *config['train_args']], name + '-train-instrumented').stdout
                if actual != expected_train:
                    raise RuntimeError('Instrumentation changed the program output')
            else:
                perf_data = directory / 'perf.data'
                actual = run(['perf', 'record', '-e', 'cycles:u', '-j', 'any,u', '-o', perf_data, '--', original, *config['train_args']], name + '-perf').stdout
                if actual != expected_train:
                    raise RuntimeError('Profiled run changed the program output')
                run(['perf2bolt', original, '-p', perf_data, '-o', profile], name + '-perf2bolt')
            if not profile.is_file() or profile.stat().st_size == 0:
                raise RuntimeError('Profile collection produced no fdata; no synthetic counts will be substituted')
            flags = ['-data=' + str(profile), '-reorder-blocks=ext-tsp', '-reorder-functions=cdsort', '-split-functions', '-split-all-cold', '-split-eh', '-dyno-stats', '-verify-cfg', '-no-threads']
            variants = [{'name': 'original', 'command': [str(original)]}]
            options = [('baseline', bolt, [])]
            if patched:
                options += [('patched-off', patched, []), ('patched-on', patched, args.new_option)]
                if args.naive_align16: options += [('global-align16', bolt, ['-align-functions=16'])]
            elf_metrics = {'original': inspect_elf(original)}
            policy_log = ''
            for variant, executable, extra in options:
                binary = directory / variant
                rewritten = run([executable, original, '-o', binary, *flags, *extra], name + '-' + variant)
                if variant == 'patched-on': policy_log = (rewritten.stdout+rewritten.stderr).decode(errors='replace')
                run(['size', '-A', binary], name + '-' + variant + '-size')
                elf_metrics[variant] = inspect_elf(binary)
                variants.append({'name': variant, 'command': [str(binary)]})
            if patched:
                if elf_metrics['baseline']['allocated_image'] != elf_metrics['patched-off']['allocated_image']:
                    raise RuntimeError('Default-off changed allocated ELF image')
                match = re.search(r'hot-leaf-pack groups=(\d+) packed=(\d+)', policy_log)
                if not match: raise RuntimeError('New pass audit was not emitted')
                packed_functions = int(match.group(2))
                equal = elf_metrics['patched-off']['allocated_image'] == elf_metrics['patched-on']['allocated_image']
                expected_policy = config.get('expected_policy')
                if expected_policy == 'identical' and (not equal or packed_functions):
                    raise RuntimeError('A guarded negative workload changed its allocated ELF image')
                if expected_policy == 'changed' and (equal or packed_functions <= 0 or elf_metrics['patched-on']['leaf_span_bytes'] >= elf_metrics['patched-off']['leaf_span_bytes']):
                    raise RuntimeError('The expected packing did not produce a real leaf layout reduction')
                (directory/'policy.json').write_text(json.dumps({'expected':expected_policy,'packed_functions':packed_functions,'allocated_images_identical':equal,'audit':match.group(0)},indent=2)+'\n')
            (directory/'elf-metrics.json').write_text(json.dumps(elf_metrics,indent=2)+'\n')
            run(['size', '-A', original], name + '-original-size')
            for case in config['cases']:
                if case['args'] == config['train_args']:
                    raise RuntimeError('Training and evaluation arguments must be distinct')
            spec = {'reference': 'original', 'timing_reference': 'baseline' if patched else 'original', 'variants': variants, 'cases': config['cases'], 'timeout_seconds': 120}
            all_summaries[name] = measure(spec, directory / 'measurement', args.rounds, args.warmups, cpu=args.cpu)
        (out / 'completed.json').write_text(json.dumps({'status': 'passed', 'revision_verified': True, 'profile_mode': args.profile, 'has_new_optimization': bool(patched), 'summaries': all_summaries}, indent=2) + '\n', encoding='utf-8')
        print('Completed:', out)
    except Exception as exc:
        (out / 'failure.json').write_text(json.dumps({'status': 'failed', 'reason': str(exc)}, indent=2) + '\n', encoding='utf-8')
        raise


if __name__ == '__main__':
    main()
