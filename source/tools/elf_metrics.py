"""ELF64 measurements for genuine layout changes and guarded no-op checks."""
import hashlib
from pathlib import Path
import re
import struct

def inspect_elf(path):
    data=Path(path).read_bytes()
    if data[:6]!=b'\x7fELF\x02\x01':raise ValueError('ELF64 little-endian required')
    shoff=struct.unpack_from('<Q',data,40)[0]
    shsize,shnum,strings_index=struct.unpack_from('<HHH',data,58)
    if shsize!=64 or not shnum or strings_index>=shnum:raise ValueError('Unsupported section header table')
    sections=[struct.unpack_from('<IIQQQQIIQQ',data,shoff+i*shsize) for i in range(shnum)]
    strings=sections[strings_index]
    names=data[strings[4]:strings[4]+strings[5]]
    def string(table,offset):return table[offset:table.index(b'\0',offset)].decode(errors='replace')
    allocated={};executable_bytes=0;leaves={}
    for s in sections:
        name=string(names,s[0])
        if s[2]&2:
            payload=b'' if s[1]==8 else data[s[4]:s[4]+s[5]]
            allocated[name]={'address':s[3],'bytes':s[5],'flags':s[2],'alignment':s[8],'type':s[1],'sha256':hashlib.sha256(payload).hexdigest()}
        if s[2]&4:executable_bytes+=s[5]
        if s[1]==2 and s[9]==24:
            table=sections[s[6]];strings_data=data[table[4]:table[4]+table[5]]
            for offset in range(s[4],s[4]+s[5],24):
                no,info,other,index,value,size=struct.unpack_from('<IBBHQQ',data,offset)
                symbol=string(strings_data,no)
                if re.fullmatch(r'leaf_\d+',symbol) and info&15==2 and value and size:
                    section=string(names,sections[index][0]) if index<shnum else 'absolute'
                    leaves[symbol]={'address':value,'bytes':size,'section':section}
    phoff=struct.unpack_from('<Q',data,32)[0]
    phsize,phnum=struct.unpack_from('<HH',data,54)
    loads=[]
    for i in range(phnum):
        p=struct.unpack_from('<IIQQQQQQ',data,phoff+i*phsize)
        if p[0]==1:loads.append(list(p))
    identity={'entry':struct.unpack_from('<Q',data,24)[0],'allocated_sections':allocated,'load_segments':loads}
    span=0
    for section in {x['section'] for x in leaves.values()}:
        group=[x for x in leaves.values() if x['section']==section]
        span+=max(x['address']+x['bytes'] for x in group)-min(x['address'] for x in group)
    return {'allocated_image':identity,'executable_section_bytes':executable_bytes,'leaf_count':len(leaves),'leaf_span_bytes':span,'leaves':leaves}
