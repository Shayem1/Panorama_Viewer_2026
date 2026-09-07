import ctypes, sys

path = sys.argv[1] if len(sys.argv) > 1 else 'turbojpeg.dll'   # pass any libturbojpeg .dll path as arg 1
data = open(path, 'rb').read()

pe_off = int.from_bytes(data[0x3c:0x40], 'little')
nsec = int.from_bytes(data[pe_off + 0x6: pe_off + 0x8], 'little')
magic = int.from_bytes(data[pe_off + 0x18: pe_off + 0x1a], 'little')
assert magic == 0x20b, hex(magic)
dd_base = pe_off + 0x18 + (0x70 if magic == 0x20b else 0x60)
export_rva = int.from_bytes(data[dd_base: dd_base + 4], 'little')

def rva_to_off(rva):
    for i in range(nsec):
        o = pe_off + 0x20 + i * 40
        vsz = int.from_bytes(data[o:o+4], 'little')
        vaddr = int.from_bytes(data[o+4:o+8], 'little')
        rawsz = int.from_bytes(data[o+8:o+12], 'little')
        rawptr = int.from_bytes(data[o+0x1c:o+0x20], 'little')
        if vaddr <= rva < vaddr + max(vsz, rawsz):
            return rawptr + (rva - vaddr)
    raise ValueError('bad RVA %x' % rva)

eoff = rva_to_off(export_rva)
nfuncs = int.from_bytes(data[eoff+0x14:eoff+0x18], 'little')
nrc = int.from_bytes(data[eoff+0x18:eoff+0x1c], 'little')
addr_offs = eoff + 0x20
names_rva_off = eoff + 0x24
ords_rva_off = eoff + 0x28
addrs_arr = [int.from_bytes(data[addr_offs+4*i: addr_offs+4*(i+1)], 'little') for i in range(nfuncs)]
names_arr = []
nna = rva_to_off(int.from_bytes(data[names_rva_off:names_rva_off+4], 'little'))
for i in range(nrc):
    off = int.from_bytes(data[nna+4*i: nna+4*(i+1)], 'little')
    e2 = data.find(b'\x00', rva_to_off(off))
    names_arr.append(data[rva_to_off(off):e2].decode('ascii'))

print('named exports:', len(names_arr))
for f in sorted(set(names_arr)):
    print(f)
