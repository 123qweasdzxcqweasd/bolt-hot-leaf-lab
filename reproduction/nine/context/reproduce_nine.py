"""Manual add-on, v1. The original BOLT binaries and six-case driver stay intact."""
import argparse, csv, hashlib, itertools, json, math, os, platform, random
import re, shutil, statistics, subprocess, sys, tempfile, traceback
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path('/project')
sys.path.insert(0, str(ROOT/'tools'))
from prepare_leaf_workloads import OUT, prepare
from elf_metrics import inspect_elf
from measure import invoke, paired_interval
UP = Path('/opt/bolt-upstream/bin/llvm-bolt')
MOD = Path('/opt/bolt/bin/llvm-bolt')
PATCH = ROOT/'patches/hot-leaf-packing.patch'
LOCK = {UP:'9419ba04e41840f557c6da9f89e0667689200745bea69cac3896b13afa07ef46', MOD:'9e3322059dd1b70855bafd2f0289a648cedf3dde9452c987ec500dcfa93d9fcd', PATCH:'eb8f87aefe167f2099765b81c6720c97e9fbf829513dfae5fe9d5a4ad8c01a84'}
SIZES = (2048, 2304, 4096)
TAGS = ('baseline', 'off', 'on')
PAIRS = ('on/baseline','on/off','off/baseline')
FLAGS = ["-reorder-blocks=ext-tsp","-reorder-functions=cdsort","-split-functions","-split-all-cold","-split-eh","-dyno-stats","-verify-cfg","-no-threads"]
SCHEDULE = [[2048,4096,2304],[2304,4096,2048],[2048,2304,4096]]
OLD = {'leaf':{'leaf128-eval','leaf560-eval','low-profile-eval','wide80-eval'},
       'stream':{'stream-64mb'}, 'zstd':{'zstd-generated-corpus'}}
# Only historical code-section fingerprints. No historical timing data is an input.
REF = {2048:("3521afcf546be9b565a3ac7ffbcb7d54e6a9e14907722e7b8356cfb6921a13e4","83b6969d7be635ffd920e6d743c89587fef3dd79966b87c563d2acdcbaf34d7d"),
       2304:("3ddb7121020972140eac979cf66166773b39d88ee91ad9dc6d4b3e4b877d35e6","5b68e619cd60a3cab5b4e88b5bcb381e17b9554033162fb001660ff81549499c"),
       4096:("8bedb93a4f565a6beb1813f91d209eee2401ec351e6cc0ac727a86278366d552","d456a18db1a478331e0b772b5f9e8af3c1f457f00d125a94c44bce631a85a8dc")}

def check(ok, why):
    if not ok:
        raise RuntimeError(why)

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def write(p, obj):
    p.write_text(json.dumps(obj,indent=2,allow_nan=False)+'\n')

def csvout(p, rows):
    with p.open('w', newline='', encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

def verify():
    check(platform.machine()=='x86_64','Linux amd64 required')
    for p,h in LOCK.items():
        check(sha(p)==h,'hash mismatch: '+str(p))

def prebuild():
    verify()
    manifest={}
    for n in SIZES:
        name='scale_'+str(n)
        prepare(name,n,1)
        manifest[str(n)]=sha(OUT/name)
    write(ROOT/'nine-inputs.json',manifest)
    print('INPUTS_READY',*SIZES,flush=True)

def original_suite(args, out, cpu):
    selected=list(OLD) if args.suite in ('all','legacy') else [args.suite]
    suite='all' if args.suite=='legacy' else args.suite
    dest=out/'legacy'
    cmd=['python3',str(ROOT/'reproduce_full.py'),'--suite',suite,'--out',str(dest),
         '--rounds',str(args.rounds),'--warmups',str(args.warmups),'--cpu',str(cpu)]
    write(out/'legacy-command.json',cmd)
    subprocess.run(cmd,cwd=ROOT,check=True)
    marks=list(dest.glob('*/REPRODUCE_OK'))
    check(len(marks)==1,'missing original suite completion')
    run=marks[0].parent
    state=json.loads((run/'run-status.json').read_text())
    check(state['status']=='experiments-completed' and state['suite']==suite,'legacy status')
    with (run/'results.csv').open(encoding='utf-8-sig') as f:
        rec=list(csv.DictReader(f))
    names=set().union(*(OLD[k] for k in selected))
    variants={'baseline','original','patched-on','patched-off','global-align16'}
    expected=set(itertools.product(names,variants))
    check(len(rec)==len(expected) and {(r['case'],r['variant']) for r in rec}==expected,
          'old case or variant missing')
    shutil.copyfile(run/'results.csv',out/'legacy-results.csv')
    return sorted(names)

def build_case(n, area, out, inputs):
    sub=out/str(n)
    sub.mkdir()
    wd=area/str(n)
    wd.mkdir()
    def call(args):
        cmd=list(map(str,args))
        proc=subprocess.run(cmd,capture_output=True,timeout=600,cwd=ROOT)
        txt=(proc.stdout+proc.stderr).decode(errors='replace')
        with (sub/'commands.log').open('a') as f:
            f.write(json.dumps(cmd)+'\n'+txt+'\n')
        check(proc.returncode==0,'command failed, see '+str(sub/'commands.log'))
        return proc.stdout,txt
    orig=OUT/('scale_'+str(n))
    check(sha(orig)==inputs[str(n)],'prebuilt workload mismatch')
    prof=wd/'training.fdata'
    inst=wd/'profile-bin'
    train=call([orig,3000,17])[0]
    call([UP,orig,'-instrument','-instrumentation-file='+str(prof),
          '-instrumentation-binpath='+str(inst),'-instrumentation-file-append-pid=0',
          '-instrumentation-sleep-time=0','-o',inst])
    check(call([inst,3000,17])[0]==train and prof.stat().st_size>0,'bad training')
    shutil.copyfile(prof,sub/'training.fdata')
    loops=224000000//n
    tiny=call([orig,2,31])[0]
    answer=call([orig,loops,73])[0]
    info=dict(loops=loops,original=sha(orig),profile=sha(prof),
              output=hashlib.sha256(answer).hexdigest())
    alloc={}
    for tag,tool,extra in [('baseline',UP,[]),('off',MOD,[]),('on',MOD,['-pack-hot-leaf-functions'])]:
        p=wd/tag
        _,log=call([tool,orig,'-o',p,'-data='+str(prof),*FLAGS,*extra])
        check(call([p,2,31])[0]==tiny and call([p,loops,73])[0]==answer,'wrong output '+tag)
        m=inspect_elf(p)
        vals=list(m['leaves'].values())
        check(len(vals)==n and all(v['bytes']==40 for v in vals),'unexpected leaf shape')
        alloc[tag]=m['allocated_image']
        info[tag]=dict(sha256=sha(p),span=m['leaf_span_bytes'],file_bytes=p.stat().st_size,
                       text_sha=alloc[tag]['allocated_sections']['.text']['sha256'],
                       cross=sum(v['address']%64+40>64 for v in vals))
        if tag=='on':
            info['audit']=next((l for l in log.splitlines() if 'hot-leaf-pack groups=' in l),'')
    check(alloc['off']==alloc['baseline'],'baseline and off allocation mismatch')
    found=re.search(r'\bpacked=(\d+)',info['audit'])
    check(found and int(found.group(1))>0 and alloc['on']!=alloc['off'],'packing did not take effect')
    info['packed']=int(found.group(1))
    info['same_prior_text']=(info['baseline']['text_sha'],info['on']['text_sha'])==REF[n]
    print(n,info['audit'],'same .text',info['same_prior_text'],flush=True)
    write(sub/'layout.json',info)
    return info

def paired(rows, count, seed):
    index={(r['block'],r['variant']):r['seconds'] for r in rows}
    check(len(rows)==len(index)==count*3,'incomplete measurements')
    ret={}
    for key in PAIRS:
        a,b=key.split('/')
        v=[index[i,a]/index[i,b] for i in range(count)]
        ret[key]=dict(pct=100*(statistics.median(v)-1),faster=sum(x<1 for x in v),
                      ci95=[100*(x-1) for x in paired_interval(v,seed)])
    return ret

def trial(n, area, info, batch, warmups, rounds):
    wd=area/str(n)
    slot=wd/('trial'+str(batch))
    slot.mkdir()
    seed=4400000+batch*10000+n
    paths={TAGS[(i+batch)%3]:slot/('v'+str(i)) for i in range(3)}
    for tag,p in paths.items():
        shutil.copyfile(wd/tag,p)
        p.chmod(0o755)
        check(sha(p)==info[tag]['sha256'],'binary copy')
    def timed(tag):
        proc,sec=invoke([str(paths[tag]),str(info['loops']),'73'],None,120)
        check(proc.returncode==0 and hashlib.sha256(proc.stdout).hexdigest()==info['output'],
              'timed output mismatch '+tag)
        check(math.isfinite(sec) and sec>0,'invalid elapsed time')
        return sec
    for _ in range(warmups):
        for tag in TAGS:
            timed(tag)
    orders=list(itertools.permutations(TAGS))*(rounds//6)
    random.Random(seed).shuffle(orders)
    rows=[]
    for j,order in enumerate(orders):
        for tag in order:
            rows.append(dict(block=j,variant=tag,seconds=timed(tag),alias=paths[tag].name))
    check(all(sha(p)==info[k]['sha256'] for k,p in paths.items()),'changed program')
    return dict(batch=batch+1,n=n,seed=seed,rows=rows,pairs=paired(rows,rounds,seed))

def scales(args, out, cpu, model):
    stage=out/'scales'
    stage.mkdir()
    inputs=json.loads((ROOT/'nine-inputs.json').read_text())
    schedule=SCHEDULE[:1] if args.quick else SCHEDULE
    rounds=6 if args.quick else 12
    warmups=1 if args.quick else 2
    data=dict(status='running',cpu=model,logical_cpu=cpu,quick=args.quick,tool=sha(MOD),
              upstream=sha(UP),train=[3000,17],eval_seed=73,rounds=rounds,warmups=warmups,
              flags=FLAGS,schedule=schedule,layouts={},tests={})
    flat=[]
    summaries=[]
    with tempfile.TemporaryDirectory(prefix='nine-') as folder:
        area=Path(folder)
        for n in schedule[0]:
            data['layouts'][n]=build_case(n,area,stage,inputs)
        os.sched_setaffinity(0,{cpu})
        for batch,order in enumerate(schedule):
            for n in order:
                print('Measuring batch',batch+1,'size',n,flush=True)
                t=trial(n,area,data['layouts'][n],batch,warmups,rounds)
                data['tests'][f'{batch+1}-{n}']=t
                write(stage/'scale-results.json',data)
    blocks=len(schedule)*rounds
    for n in SIZES:
        rows=[]
        for b in range(len(schedule)):
            t=data['tests'][f'{b+1}-{n}']
            for r in t['rows']:
                flat.append(dict(n=n,batch=b+1,seed=t['seed'],**r))
                rows.append({**r,'block':r['block']+b*rounds})
        vals=paired(rows,blocks,44123)
        info=data['layouts'][n]
        q=dict(n=n,blocks=blocks,packed=info['packed'],same_prior_text=info['same_prior_text'],
               off_span=info['off']['span'],on_span=info['on']['span'],cross64=info['on']['cross'])
        for key,v in vals.items():
            prefix=key.replace('/','_vs_')
            for field,x in zip(('pct','wins','lo','hi'),[v['pct'],v['faster'],*v['ci95']]):
                q[prefix+'_'+field]=x
        summaries.append(q)
        print(n,' '.join(k+' %+.2f%%'%v['pct'] for k,v in vals.items()),flush=True)
    check(len(flat)==len(SIZES)*blocks*3,'missing trials')
    csvout(out/'scale-summary.csv',summaries)
    csvout(out/'scale-raw.csv',flat)
    data['status']='passed'
    write(stage/'scale-results.json',data)
    return len(flat)

def main():
    p=argparse.ArgumentParser(description='Six original workloads and three layout tests')
    p.add_argument('--suite',choices=['all','legacy','scales',*OLD],default='all')
    p.add_argument('--quick',action='store_true',help='pipeline check only')
    p.add_argument('--cpu',type=int)
    p.add_argument('--rounds',type=int,default=15,help='legacy suite only')
    p.add_argument('--warmups',type=int,default=2,help='legacy suite only')
    p.add_argument('--out',type=Path,default=Path('/results'))
    args=p.parse_args()
    if args.quick:
        args.rounds,args.warmups=5,1
    if args.rounds<5 or args.warmups<1:
        p.error('legacy requires rounds >= 5 and warmups >= 1')
    root=args.out.resolve()
    root.mkdir(parents=True,exist_ok=True)
    if any(root.iterdir()):
        p.error('use an empty output directory or a fresh container')
    status=dict(status='running',suite=args.suite,quick=args.quick,legacy_rounds=args.rounds,
                legacy_warmups=args.warmups,source='a1bea3d306e80973f68a934d369bd18504a45841',
                start=datetime.now(timezone.utc).isoformat())
    write(root/'nine-status.json',status)
    try:
        verify()
        allowed=sorted(os.sched_getaffinity(0))
        cpu=allowed[0] if args.cpu is None else args.cpu
        check(cpu in allowed,'requested CPU not allowed')
        model=next((s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines()
                    if s.startswith('model name') and ':' in s),platform.machine())
        print('CPU',model,'logical CPU',cpu,flush=True)
        status.update(cpu=model,logical_cpu=cpu,allowed=allowed,runner=sha(Path(__file__)),
                      hashes={str(k):v for k,v in LOCK.items()})
        old=[] if args.suite=='scales' else original_suite(args,root,cpu)
        added=args.suite in ('all','scales')
        count=scales(args,root,cpu,model) if added else 0
        if args.suite=='all':
            check(len(old)==6 and count==(54 if args.quick else 324),'incomplete nine cases')
        marker='PARTIAL_OK' if args.suite!='all' else ('QUICK_OK' if args.quick else 'NINE_OK')
        status.update(status='passed',marker=marker,legacy_cases=old,scale_cases=list(SIZES) if added else [],
                      scale_timed_rows=count,end=datetime.now(timezone.utc).isoformat())
        write(root/'nine-status.json',status)
        (root/marker).write_text('passed\n')
        print(marker,flush=True)
    except Exception as exc:
        status.update(status='failed',error=str(exc))
        write(root/'nine-status.json',status)
        (root/'nine-error.log').write_text(traceback.format_exc())
        raise

if __name__=='__main__':
    main()
