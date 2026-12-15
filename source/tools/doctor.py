"""Read-only environment probe. Does not install software or alter Windows features."""
import argparse
import json
from pathlib import Path
import platform
import shutil
import subprocess


def capture(argv):
    try:
        result = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
        encoding = 'utf-16-le' if result.stdout.count(b'\0') > len(result.stdout) // 8 else 'utf-8'
        return {'returncode': result.returncode, 'output': result.stdout.decode(encoding, errors='replace').strip()[:6000]}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {'error': str(exc)}


def probe():
    tools = {name: shutil.which(name) for name in ['git', 'cmake', 'ninja', 'cc', 'gcc', 'clang', 'docker', 'wsl', 'perf', 'llvm-bolt', 'perf2bolt', 'readelf']}
    data = {'system': platform.system(), 'machine': platform.machine(), 'platform': platform.platform(), 'tools': tools}
    data['linux_x86_64'] = platform.system() == 'Linux' and platform.machine().lower() in ('x86_64', 'amd64')
    if platform.system() == 'Windows' and tools['wsl']:
        data['wsl_status'] = capture([tools['wsl'], '--status'])
    if tools['docker']:
        data['docker_server'] = capture([tools['docker'], 'version', '--format', '{{.Server.Version}}'])
    if tools['llvm-bolt']:
        data['bolt_version'] = capture([tools['llvm-bolt'], '--version'])
    if platform.system() == 'Linux':
        for name in ['cpuinfo', 'meminfo']:
            path = Path('/proc') / name
            if path.exists():
                data[name] = path.read_text()[:12000]
        if hasattr(__import__('os'), 'sched_getaffinity'):
            data['allowed_cpus'] = sorted(__import__('os').sched_getaffinity(0))
    data['blocking_conditions'] = []
    if not data['linux_x86_64']:
        data['blocking_conditions'].append('The baseline pipeline requires Linux x86_64; Windows GCC creates PE, not ELF.')
    for name in ['llvm-bolt', 'gcc', 'readelf']:
        if not tools[name]:
            data['blocking_conditions'].append('Missing tool: ' + name)
    data['ready_for_baseline'] = not data['blocking_conditions']
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    data = probe()
    text = json.dumps(data, indent=2, ensure_ascii=False) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding='utf-8')
    print(text)
