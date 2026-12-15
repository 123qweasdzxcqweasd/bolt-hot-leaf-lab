"""Build a pinned real application and generate distinct training/evaluation inputs on Linux."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import random
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT / 'build' / 'zstd')
    parser.add_argument('--jobs', type=int, default=2)
    args = parser.parse_args()
    if platform.system() != 'Linux' or platform.machine().lower() not in ('x86_64', 'amd64'):
        parser.error('Use a Linux x86_64 host or the project Docker image')
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = out / 'source'
    lock = json.loads((ROOT / 'workloads' / 'zstd.lock.json').read_text(encoding='utf-8'))
    commands = []

    def run(command):
        commands.append(command)
        with (out / 'build.log').open('ab') as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=1200)

    run(['git', 'init', str(source)])
    run(['git', '-C', str(source), 'remote', 'add', 'origin', lock['repository']])
    run(['git', '-C', str(source), 'fetch', '--depth=1', 'origin', lock['revision']])
    run(['git', '-C', str(source), 'checkout', '--detach', 'FETCH_HEAD'])
    revision = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if revision != lock['revision']:
        raise RuntimeError('zstd source revision mismatch')
    run(['make', '-C', str(source / 'programs'), '-j' + str(args.jobs), 'zstd', 'CC=gcc', 'CFLAGS=-O3 -g -fno-pie -fno-reorder-blocks-and-partition', 'LDFLAGS=-no-pie -Wl,--emit-relocs -Wl,--build-id=sha1', 'HAVE_ZLIB=0', 'HAVE_LZMA=0', 'HAVE_LZ4=0', 'ZSTD_LEGACY_SUPPORT=0'])
    binary = out / 'zstd'
    shutil.copy2(source / 'programs' / 'zstd', binary)
    manifests = []
    for name, megabytes, seed in [('training', 8, 11), ('evaluation', 64, 29)]:
        path = out / (name + '.bin')
        rng = random.Random(seed)
        with path.open('wb') as data:
            for i in range(megabytes * 16):
                if i % 2:
                    data.write(rng.randbytes(65536))
                else:
                    line = json.dumps({'record': i, 'seed': seed, 'value': rng.randrange(1 << 30), 'message': 'BOLT course reproducibility dataset, generated input.'}).encode() + b'\n'
                    data.write((line * (65536 // len(line) + 1))[:65536])
        raw = path.read_bytes()
        packed = subprocess.run([str(binary), '-q', '-5', '-c', str(path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=120).stdout
        restored = subprocess.run([str(binary), '-q', '-d', '-c'], input=packed, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=120).stdout
        if restored != raw:
            raise RuntimeError('zstd roundtrip check failed')
        manifests.append({'name': name, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest(), 'seed': seed, 'roundtrip': 'passed'})
    config = {'zstd': {'binary': str(binary), 'train_args': ['-q', '-5', '-c', str(out / 'training.bin')], 'cases': [{'name': 'zstd-generated-corpus', 'args': ['-q', '-5', '-c', str(out / 'evaluation.bin')], 'role': 'real-application-generated-input'}]}}
    (out / 'cases.json').write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')
    (out / 'manifest.json').write_text(json.dumps({'source': lock, 'inputs': manifests, 'commands': commands}, indent=2) + '\n', encoding='utf-8')
    print('Prepared:', out / 'cases.json')


if __name__ == '__main__':
    main()
