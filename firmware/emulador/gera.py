#!/usr/bin/env python3
"""Uso: gera.py desmontagem.asm saida.h : passa a listagem do objdump para a tabela que o emulador executa."""
import re
import sys

REGS = {f'$r{i}': i for i in range(32)} | {'$p0': 26, '$p1': 27, '$fp': 28, '$gp': 29, '$lp': 30, '$sp': 31}
REGS |= {f'$fs{i}': i for i in range(32)} | {f'$fd{i}': i for i in range(16)}
SYSTEM = {}
LINE = re.compile(r'^\s*([0-9a-f]+):\t(\S+)\s*(.*)$')
TARGET = re.compile(r'(?:^|,)\s*([0-9a-f]+) <')
IMMEDIATE = re.compile(r'#(-?(?:0x)?[0-9a-f]+)')

# Os nomes que o emulador usa entram sempre, mesmo que a imagem não os tenha.
rows, names = [], {}
source = open(sys.argv[0].replace('gera.py', 'emu.c')).read()
used = {re.sub('[^a-z0-9]', '_', line) for line in re.findall(r'OP\((\w+)\)', source)} - {'name'}
SYSTEM = {name: i for i, name in enumerate(sorted(set(re.findall(r'\bSR_(\w+)', source))))}
for line in open(sys.argv[1]):
    match = LINE.match(line)
    if not match:
        continue
    address, name, rest = int(match[1], 16), match[2], match[3].split('!')[0].strip()
    registers, value, extra = [], 0, 0
    if not re.fullmatch(r'[a-z][a-z0-9_]*(\.[a-z]+)?', name):
        name = 'bad'
    else:
        for token in re.findall(r'\$[a-z_0-9]+', rest):
            if token in REGS:
                registers.append(REGS[token])
            else:
                value = SYSTEM.setdefault(token[1:], len(SYSTEM))
        numbers = [int(n, 0) for n in IMMEDIATE.findall(rest)]
        target = TARGET.search(rest)
        if target:
            value = int(target[1], 16)
            extra = numbers[0] if numbers else 0
        elif numbers:
            value = numbers[0]
            extra = numbers[1] if len(numbers) > 1 else 0
    names.setdefault(name, len(names))
    registers += [0] * (4 - len(registers))
    rows.append((address, names[name], registers[:4], value & 0xffffffff, extra & 0xffffffff))

known = {re.sub('[^a-z0-9]', '_', name) for name in names}
for name in sorted(used - known):
    names[name] = len(names)
with open(sys.argv[2], 'w') as out:
    for name, number in names.items():
        out.write(f'#define I_{re.sub("[^a-z0-9]", "_", name)} {number}\n')
    for name, number in SYSTEM.items():
        out.write(f'#define SR_{name} {number}\n')
    out.write(f'static const char *const names[] = {{{",".join(chr(34) + n + chr(34) for n in names)}}};\n')
    out.write('static const struct row {uint32_t at; uint16_t op; uint8_t r[4]; uint32_t v, x;} rows[] = {\n')
    out.writelines(f'{{0x{a:x},{o},{{{r[0]},{r[1]},{r[2]},{r[3]}}},0x{v:x}u,0x{x:x}u}},\n' for a, o, r, v, x in rows)
    out.write('};\n')
