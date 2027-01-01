#!/bin/sh
# Assemble helio.s and print the patch as JSON: [[flash address, hex bytes], ...]
set -eu
cd "$(dirname "$0")"
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
arm-none-eabi-as helio.s -o "$t/r.o"
arm-none-eabi-as helio_hooks.s -o "$t/h.o"
arm-none-eabi-ld --defsym=ENABLE=0xc5a6d -T helio.ld "$t/r.o" "$t/h.o" -o "$t/helio.elf" 2>"$t/log" || { cat "$t/log" >&2; exit 1; }
sep='['
for s in .h1:0xa7588 .h4:0xc5aba .h2:0xe784e .h3:0xe77f4 .text:0xf0900; do
    arm-none-eabi-objcopy -O binary -j "${s%%:*}" "$t/helio.elf" "$t/s.bin"
    printf '%s["%s", "%s"]' "$sep" "${s##*:}" "$(od -An -v -tx1 "$t/s.bin" | tr -d ' \n')"
    sep=', '
done
echo ']'
