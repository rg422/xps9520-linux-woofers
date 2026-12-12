#!/usr/bin/env python3
"""Find a string in a PE driver and the instructions that reference it.

    xref.py DRIVER.sys ASM.txt "string" [context_lines]

ASM.txt is `objdump -d -M intel --no-show-raw-insn DRIVER.sys` output. Looks for the
string as ASCII and UTF-16LE, maps file offsets to VAs from the section table, then
prints each referencing instruction with some context.
"""
import re, subprocess, sys


def sections(path):
    out = subprocess.run(["objdump", "-h", path], capture_output=True, text=True).stdout
    secs = []
    for m in re.finditer(r"^\s*\d+\s+(\S+)\s+([0-9a-f]+)\s+([0-9a-f]+)\s+[0-9a-f]+\s+([0-9a-f]+)", out, re.M):
        name, size, vma, off = m.group(1), int(m.group(2), 16), int(m.group(3), 16), int(m.group(4), 16)
        secs.append((name, vma, off, size))
    return secs


def main():
    drv, asm, needle = sys.argv[1], sys.argv[2], sys.argv[3]
    ctx = int(sys.argv[4]) if len(sys.argv) > 4 else 6
    data = open(drv, "rb").read()
    secs = sections(drv)
    vas = []
    for enc, pat in (("ascii", needle.encode()), ("utf16", needle.encode("utf-16le"))):
        i = data.find(pat)
        while i != -1:
            j = i  # walk back to the string start (previous NUL char)
            if enc == "ascii":
                while j > 0 and data[j - 1] != 0:
                    j -= 1
            else:
                while j > 1 and data[j - 2:j] != b"\0\0":
                    j -= 2
            if j != i:
                print(f"   (match is inside the string starting {i - j} bytes earlier: "
                      f"{data[j:i + len(pat)].decode('utf-16le' if enc == 'utf16' else 'latin1', 'replace')!r})")
            i, start = data.find(pat, i + 1), j
            for n, vma, off, size in secs:
                if off <= start < off + size:
                    vas.append((enc, vma + start - off, n))
            continue
            for n, vma, off, size in secs:
                if off <= i < off + size:
                    vas.append((enc, vma + i - off, n))
            i = data.find(pat, i + 1)
    lines = open(asm).read().splitlines()
    for enc, va, sec in vas:
        print(f"== {needle!r} {enc} in {sec} at 0x{va:x}")
        tag = "# 0x%x" % va
        for k, l in enumerate(lines):
            if l.rstrip().endswith(tag):
                print("\n".join(lines[max(0, k - ctx):k + ctx + 1]))
                print("   ...")


if __name__ == "__main__":
    main()
