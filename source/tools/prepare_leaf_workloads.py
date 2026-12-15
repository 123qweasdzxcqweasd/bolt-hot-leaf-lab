"""Generate controlled, generic x86-64 integer leaf workloads and check an oracle."""
import hashlib
import json
from pathlib import Path
import subprocess

ROOT=Path('/project')
OUT=ROOT/'build/leaf'
MASK=(1<<64)-1

def constants(i):
    return (0x9e3779b97f4a7c15*(i+1))&MASK, (0xd1b54a32d192ed03*(i+3))&MASK

def oracle(rounds,seed,n,mix):
    value=seed
    for r in range(rounds):
        value ^= (0x9e3779b97f4a7c15*(r+1))&MASK
        for i in range(n):
            a,b=constants(i)
            for _ in range(mix):
                other=(value+b)&MASK
                value ^= a
                value=((value<<13)|(value>>51))&MASK
                value ^= other
    return f'{value:016x}\n'.encode()

def prepare(name,n,mix):
    asm=['.text']
    for i in range(n):
        a,b=constants(i);symbol=f'leaf_{i:04d}'
        asm += ['.p2align 6',f'.globl {symbol}',f'.hidden {symbol}',f'.type {symbol},@function',symbol+':','.cfi_startproc','movq %rdi,%rax']
        for _ in range(mix):
            asm += ['movq %rax,%rdx',f'movabsq $0x{a:016x},%r10',f'movabsq $0x{b:016x},%r11','xorq %r10,%rax','addq %r11,%rdx','rolq $13,%rax','xorq %rdx,%rax']
        asm += ['retq','.cfi_endproc',f'.size {symbol},.-{symbol}']
    asm += ['.p2align 6','.globl run_chain','.hidden run_chain','.type run_chain,@function','run_chain:','.cfi_startproc','subq $8,%rsp','.cfi_def_cfa_offset 16','movq %rdi,%rax']
    for i in range(n):asm += ['movq %rax,%rdi',f'call leaf_{i:04d}']
    asm += ['addq $8,%rsp','.cfi_def_cfa_offset 8','retq','.cfi_endproc','.size run_chain,.-run_chain','.section .note.GNU-stack,"",@progbits']
    assembly=OUT/(name+'.S');assembly.write_text('\n'.join(asm)+'\n')
    program=OUT/name
    command=['gcc','-O2','-g','-std=c11','-march=x86-64','-mtune=generic','-fno-pie','-no-pie','-fno-reorder-blocks-and-partition','-Wl,--emit-relocs','-Wl,--build-id=sha1',str(OUT/'driver.c'),str(assembly),'-o',str(program)]
    subprocess.run(command,check=True)
    checks=[]
    for rounds,seed in [(0,7),(1,29),(2,31)]:
        got=subprocess.check_output([str(program),str(rounds),str(seed)])
        if got!=oracle(rounds,seed,n,mix):raise RuntimeError('Original workload disagrees with independent Python oracle')
        checks.append({'rounds':rounds,'seed':seed,'stdout_sha256':hashlib.sha256(got).hexdigest()})
    return {'name':name,'leaves':n,'mixes':mix,'leaf_bytes':3+36*mix+1,'sha256':hashlib.sha256(program.read_bytes()).hexdigest(),'oracle_checks':checks,'compile_command':command}

def main():
    OUT.mkdir(parents=True,exist_ok=False)
    (OUT/'driver.c').write_text(r'''
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
extern uint64_t run_chain(uint64_t);
int main(int argc,char **argv) {
  if(argc!=3) return 2;
  uint64_t rounds=strtoull(argv[1],0,10), value=strtoull(argv[2],0,10);
  if(rounds>100000000) return 3;
  for(uint64_t r=0;r<rounds;++r)
    value=run_chain(value^(UINT64_C(0x9e3779b97f4a7c15)*(r+1)));
  printf("%016" PRIx64 "\n",value);
  return 0;
}
''')
    manifests=[prepare('leaf560',560,1),prepare('leaf128',128,1),prepare('wide80',80,4)]
    cases={}
    for name,binary,train,rounds,policy,role in [
        ('leaf560','leaf560',3000,400000,'changed','constructed-capacity-pressure'),
        ('leaf128','leaf128',3000,1500000,'identical','small-working-set'),
        ('wide80','wide80',3000,500000,'identical','outside-size-guard'),
        ('low-profile','leaf560',100,400000,'identical','insufficient-training-count')]:
        cases[name]={'binary':str(OUT/binary),'train_args':[str(train),'17'],'expected_policy':policy,'cases':[{'name':name+'-eval','args':[str(rounds),'29'],'role':role},{'name':name+'-tiny','args':['2','31'],'timed':False,'role':'correctness-only'}]}
    (OUT/'cases.json').write_text(json.dumps(cases,indent=2)+'\n')
    (OUT/'manifest.json').write_text(json.dumps(manifests,indent=2)+'\n')
    print('Leaf workloads prepared and oracle checked.',flush=True)

if __name__=='__main__':main()
