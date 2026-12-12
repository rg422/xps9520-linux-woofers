#!/usr/bin/env python3
"""Scan a binary for HDA verb tables that write Realtek coefficients (NID 0x20).

A coefficient write is two verbs:  0x0205_00II (SET_COEF_INDEX II)  then  0x0204_VVVV
(SET_PROC_COEF VVVV), for codec address 0. Realtek drivers store setup sequences as
arrays of little-endian u32 verbs, so we look for runs of such pairs.

    verbscan.py FILE [min_pairs]
"""
import struct, sys, collections


def main():
    data = open(sys.argv[1], "rb").read()
    min_pairs = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    n = len(data) // 4
    runs = []
    for align in range(4):
        words = struct.unpack_from("<%dI" % ((len(data) - align) // 4), data, align)
        i = 0
        while i < len(words) - 1:
            j = i
            pairs = []
            while j + 1 < len(words) and (words[j] & 0xFFFFFF00) == 0x02050000 and (words[j + 1] & 0xFFFF0000) == 0x02040000:
                pairs.append((words[j] & 0xFF, words[j + 1] & 0xFFFF))
                j += 2
            if len(pairs) >= min_pairs:
                runs.append((align + 4 * i, pairs))
                i = j
            else:
                i += 1
    idx_count = collections.Counter(ix for _, p in runs for ix, _ in p)
    print("runs:", len(runs), " coef index usage:", ", ".join("0x%02x:%d" % kv for kv in idx_count.most_common(40)))
    for off, pairs in runs:
        print("@0x%08x  " % off + " ".join("%02x=%04x" % p for p in pairs))


if __name__ == "__main__":
    main()
