"""Offline controlled experiment for the AI-assisted hot leaf packing prototype."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import uuid

ROOT=Path('/project')
UPSTREAM='/opt/bolt-upstream/bin/llvm-bolt'
PATCHED='/opt/bolt/bin/llvm-bolt'

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=Path('/results'))
    parser.add_argument('--suite',choices=['all','leaf','stream','zstd'],default='all')
    parser.add_argument('--rounds',type=int,default=15)
    parser.add_argument('--warmups',type=int,default=2)
    parser.add_argument('--cpu',type=int)
    args=parser.parse_args()
    if platform.machine()!='x86_64':parser.error('Native Linux amd64 required; ARM emulation is outside this experiment')
    if args.rounds<5 or args.warmups<1:parser.error('rounds >= 5; warmups >= 1 required')
    allowed=sorted(os.sched_getaffinity(0));cpu=allowed[0] if args.cpu is None else args.cpu
    if cpu not in allowed:parser.error('Requested CPU not allowed: '+str(allowed))
    destination=args.out/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:6])
    destination.mkdir(parents=True,exist_ok=False)
    status={'status':'running','scope':'hot-leaf-packing-prototype','optimization_implemented':True,'ai_assisted':True,'academic_originality_certified':False,'suite':args.suite,'cpu':cpu,'allowed_cpus':allowed,'rounds':args.rounds,'warmups':args.warmups,'source':json.loads((ROOT/'baseline.lock.json').read_text())}
    def run(command,label,expected_success=True):
        (destination/(label+'.command.json')).write_text(json.dumps(command,indent=2)+'\n')
        print('Running',label,flush=True)
        result=subprocess.run(command,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        (destination/(label+'.log')).write_bytes(result.stdout)
        if expected_success and result.returncode:raise RuntimeError(label+' failed; inspect its log')
        if not expected_success and result.returncode==0:raise RuntimeError(label+' should have rejected invalid thresholds')
        return result
    try:
        patch_info=json.loads((ROOT/'patches/patch-info.json').read_text())
        if patch_info['base_revision']!=status['source']['revision'] or hashlib.sha256((ROOT/'patches/hot-leaf-packing.patch').read_bytes()).hexdigest()!=patch_info['patch_sha256']:raise RuntimeError('Patch/source manifest mismatch')
        status['patch']=patch_info
        run([UPSTREAM,'--version'],'upstream-version')
        run([PATCHED,'--version'],'patched-version')
        run(['python3','-m','unittest','discover','-s','tests','-v'],'framework-tests')
        baseline_help=run([UPSTREAM,'--help-hidden'],'upstream-help').stdout
        modified_help=run([PATCHED,'--help-hidden'],'patched-help').stdout
        if b'pack-hot-leaf-functions' in baseline_help or b'pack-hot-leaf-functions' not in modified_help:raise RuntimeError('Baseline/new-option separation failed')
        for suite,file in [('leaf','/project/build/leaf/cases.json'),('stream','/project/workloads/prebuilt-cases.json'),('zstd','/project/build/zstd/cases.json')]:
            if args.suite not in ('all',suite):continue
            cases=json.loads(Path(file).read_text())
            if suite=='stream':cases={'stream':cases['stream']}
            if suite in ('stream','zstd'):
                for item in cases.values():item['expected_policy']='identical'
            config=destination/(suite+'-cases.json');config.write_text(json.dumps(cases,indent=2)+'\n')
            run(['python3','tools/baseline.py','--bolt',UPSTREAM,'--patched-bolt',PATCHED,'--new-option=--pack-hot-leaf-functions','--naive-align16','--cases',str(config),'--out',str(destination/suite),'--rounds',str(args.rounds),'--warmups',str(args.warmups),'--cpu',str(cpu)],suite)
            record=json.loads((destination/suite/'completed.json').read_text())
            if record.get('status')!='passed' or record.get('revision_verified') is not True or record.get('has_new_optimization') is not True:raise RuntimeError('Missing genuine suite completion')
        if args.suite in ('all','leaf'):
            sys.path.insert(0,str(ROOT/'tools'))
            from elf_metrics import inspect_elf
            probe_dir=destination/'guards';probe_dir.mkdir()
            original='/project/build/leaf/leaf560'
            for mode,extra in [('no-profile',[]),('custom-alignment',['-align-functions=32'])]:
                flags=['-no-threads',*extra]
                if mode=='custom-alignment':flags += ['-data='+str(destination/'leaf/leaf560/training.fdata')]
                off=probe_dir/(mode+'-off');on=probe_dir/(mode+'-on')
                run([PATCHED,original,'-o',str(off),*flags],mode+'-off')
                run([PATCHED,original,'-o',str(on),*flags,'-pack-hot-leaf-functions'],mode+'-on')
                if inspect_elf(off)['allocated_image']!=inspect_elf(on)['allocated_image']:raise RuntimeError(mode+' changed the allocated image despite its guard')
                (probe_dir/(mode+'.json')).write_text(json.dumps({'allocated_images_identical':True})+'\n')
            rejection=run([PATCHED,original,'-o',str(probe_dir/'invalid'),'-pack-hot-leaf-functions','-pack-hot-leaf-min-run=1'],'invalid-options',False)
            if b'invalid hot leaf packing thresholds' not in rejection.stdout:raise RuntimeError('Unexpected reason for invalid-options failure')
        run(['python3','tools/result_table.py',str(destination)],'result-table')
        status['status']='experiments-completed'
        status['tool_sha256']={name:hashlib.sha256(Path(path).read_bytes()).hexdigest() for name,path in [('upstream',UPSTREAM),('patched',PATCHED)]}
        (destination/'REPRODUCE_OK').write_text('passed\n')
    except Exception as error:
        status.update(status='failed',reason=str(error));print(str(error),file=sys.stderr,flush=True)
    finally:
        (destination/'run-status.json').write_text(json.dumps(status,indent=2)+'\n')
        print('Results:',destination,flush=True)
    return 0 if status['status']=='experiments-completed' else 1

if __name__=='__main__':raise SystemExit(main())
