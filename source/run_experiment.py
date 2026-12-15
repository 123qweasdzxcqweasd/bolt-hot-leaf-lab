"""Portable Docker entry point. Run --help for commands; Python 3.11+ required."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import uuid
import zipfile

ROOT = Path(__file__).resolve().parent


def probe_docker():
    if not shutil.which('docker'):
        raise RuntimeError('docker was not found. Install/start Docker and reopen this terminal.')
    result = subprocess.run(['docker', 'info', '--format', '{{.OSType}}/{{.Architecture}}'], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError('Docker engine is unavailable. Check docker info and permissions.\n' + result.stderr[-2000:])
    value = result.stdout.strip()
    if value not in ('linux/x86_64', 'linux/amd64'):
        raise RuntimeError('This package requires a Linux amd64 Docker engine; reported: ' + value)
    return {'engine_platform': value, 'host_system': platform.system(), 'host_python': platform.python_version()}


def run_logged(command, directory, label):
    print('\n[' + label + '] ' + subprocess.list2cmdline(command), flush=True)
    (directory / (label + '.command.json')).write_text(json.dumps(command, indent=2) + '\n', encoding='utf-8')
    with (directory / (label + '.log')).open('wb') as log:
        process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            for line in iter(process.stdout.readline, b''):
                log.write(line)
                log.flush()
                print(line.decode('utf-8', errors='replace'), end='', flush=True)
            code = process.wait()
        except BaseException:
            process.terminate()
            process.wait()
            raise
    if code:
        raise RuntimeError(f'{label} failed with exit code {code}; see {directory / (label + ".log")}')


def container_command(tag, result_dir, cache_dir, command, cpu=None):
    for path in (result_dir, cache_dir):
        if ',' in str(path):
            raise RuntimeError('Docker bind mount paths must not contain commas. Move the package/cache to a different directory.')
    args = ['docker', 'run', '--rm', '--init']
    if platform.system() == 'Linux':
        args += ['--user', f'{os.getuid()}:{os.getgid()}', '--env', 'HOME=/tmp']
    args += ['--mount', f'type=bind,source={result_dir},target=/project/runs', '--mount', f'type=bind,source={cache_dir},target=/project/build']
    if cpu is not None:
        args += ['--cpuset-cpus', str(cpu)]
    return args + [tag] + command


def archive_results(directory):
    archive = directory.with_suffix('.zip')
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as packed:
        for path in sorted(directory.rglob('*')):
            if path.is_file():
                packed.write(path, Path(directory.name) / path.relative_to(directory))
    return archive


def verify_completion(directory):
    path = directory / 'completed.json'
    if not path.is_file():
        raise RuntimeError('Experiment returned without completed.json: ' + str(directory))
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('status') != 'passed' or data.get('revision_verified') is not True or not data.get('summaries'):
        raise RuntimeError('Experiment completion record is incomplete or failed: ' + str(path))


def execute(args):
    info = probe_docker()
    if args.action == 'check':
        print(json.dumps(info, indent=2))
        print('Docker platform check passed; image/BOLT validation happens during build and run.')
        return 0
    out_root = args.out_root.resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:6]
    directory = out_root / (args.action + '-' + stamp)
    directory.mkdir()
    cache = args.cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    record = {'status': 'running', 'action': args.action, 'suite': args.suite, 'environment': info, 'tag': args.tag, 'baseline': json.loads((ROOT / 'baseline.lock.json').read_text(encoding='utf-8')), 'new_optimization_implemented': False}
    (directory / 'run-status.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    try:
        if args.action in ('build', 'all'):
            run_logged(['docker', 'build', '--progress=plain', '--build-arg', f'BUILD_JOBS={args.jobs}', '--build-arg', 'RUN_TESTS=1', '-t', args.tag, str(ROOT)], directory, 'image-build')
        if args.action in ('run', 'all'):
            run_logged(['docker', 'image', 'inspect', args.tag, '--format', '{{.Id}}'], directory, 'image-id')
            run_logged(container_command(args.tag, directory, cache, ['llvm-bolt', '--version']), directory, 'bolt-version')
            run_logged(container_command(args.tag, directory, cache, ['python3', '-m', 'unittest', 'discover', '-s', 'tests', '-v']), directory, 'framework-tests')

            def baseline(label, extra):
                command = ['python3', 'tools/baseline.py', '--out', '/project/runs/' + label, '--rounds', str(args.rounds), '--warmups', str(args.warmups)] + extra
                if args.cpu is not None:
                    command += ['--cpu', str(args.cpu)]
                run_logged(container_command(args.tag, directory, cache, command, args.cpu), directory, label)
                verify_completion(directory / label)

            if args.suite in ('micro', 'all'):
                baseline('micro', [])
            if args.suite in ('zstd', 'all'):
                if not (cache / 'zstd' / 'cases.json').is_file():
                    run_logged(container_command(args.tag, directory, cache, ['python3', 'tools/prepare_zstd.py', '--jobs', str(args.jobs)]), directory, 'zstd-prepare')
                manifest = cache / 'zstd' / 'manifest.json'
                if not manifest.is_file():
                    raise RuntimeError('Incomplete zstd cache. Choose a new --cache directory; existing files were retained.')
                shutil.copy2(manifest, directory / 'zstd-input-manifest.json')
                baseline('zstd', ['--cases', '/project/build/zstd/cases.json'])
            run_logged(container_command(args.tag, directory, cache, ['python3', 'tools/result_table.py', '/project/runs']), directory, 'result-table')
        record['status'] = 'build-completed' if args.action == 'build' else 'experiments-completed'
    except Exception as exc:
        record['status'] = 'failed'
        record['reason'] = str(exc)
        print(str(exc), file=sys.stderr)
    finally:
        (directory / 'run-status.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
        archive = archive_results(directory)
        print('\nResults directory:', directory)
        print('Results archive:', archive)
    return 1 if record['status'] == 'failed' else 0


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['check', 'build', 'run', 'all'])
    p.add_argument('--suite', choices=['micro', 'zstd', 'all'], default='all')
    p.add_argument('--jobs', type=int, default=2)
    p.add_argument('--rounds', type=int, default=15)
    p.add_argument('--warmups', type=int, default=2)
    p.add_argument('--cpu', type=int)
    p.add_argument('--tag', default='bolt-experiment:baseline')
    p.add_argument('--out-root', type=Path, default=ROOT / 'runs')
    p.add_argument('--cache', type=Path, default=ROOT / 'build')
    return p


if __name__ == '__main__':
    p = parser()
    args = p.parse_args()
    if sys.version_info < (3, 11):
        p.error('Python 3.11 or later is required')
    if args.jobs < 1 or args.rounds < 5 or args.warmups < 1 or (args.cpu is not None and args.cpu < 0):
        p.error('jobs >= 1, rounds >= 5, warmups >= 1, cpu >= 0 are required')
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='replace')
    try:
        raise SystemExit(execute(args))
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
