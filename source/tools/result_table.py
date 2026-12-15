"""Print a compact table from genuine measurement summaries; no invented results."""
import csv
import json
from pathlib import Path
import sys


def collect(root):
    rows = []
    for summary_path in sorted(root.glob('*/**/measurement/summary.json')):
        summary = json.loads(summary_path.read_text(encoding='utf-8'))
        if summary.get('status') != 'passed':
            continue
        for case in summary['results']:
            if not case.get('timed'):
                continue
            for name, variant in case['variants'].items():
                lo, hi = variant['speedup_bootstrap_95_ci']
                rows.append({'suite': summary_path.relative_to(root).parts[0], 'case': case['case'], 'variant': name, 'reference': variant['timing_reference'], 'median_seconds': variant['median_seconds'], 'speedup': variant['speedup_median_paired_ratio'], 'ci_low': lo, 'ci_high': hi, 'short_run_warning': variant['short_run_warning']})
    if not rows:
        raise RuntimeError('No successful timed measurement summaries were found')
    return rows


def main():
    root = Path(sys.argv[1]).resolve()
    rows = collect(root)
    with (root / 'results.csv').open('w', newline='', encoding='utf-8-sig') as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print('case | variant | reference | median(s) | speedup | 95% CI | short')
    for row in rows:
        print(f'{row["case"]} | {row["variant"]} | {row["reference"]} | {row["median_seconds"]:.6f} | {row["speedup"]:.4f} | [{row["ci_low"]:.4f}, {row["ci_high"]:.4f}] | {row["short_run_warning"]}')


if __name__ == '__main__':
    main()
