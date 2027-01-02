#!/bin/sh
# Assemble helio.s and print the patch as JSON: [[flash address, hex bytes], ...]
# Options go to the assembler: "build.sh --defsym DIAG=1" shows the connection stage while there is no heart rate.
set -eu
cd "$(dirname "$0")"
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
arm-none-eabi-as "$@" helio.s -o "$t/r.o"
arm-none-eabi-as helio_hooks.s -o "$t/h.o"
arm-none-eabi-ld --defsym=ENABLE=0xc5a6d --defsym=ENABLED=0xe7761 --defsym=SENSOR_CTL=0x6f733 --defsym=GATT_STOCK=0xc5c23 --defsym=DATA_LENGTH=0xc5b79 --defsym=TRAINER_ON=0xbd765 --defsym=FEC_DECODE=0xa651b --defsym=FEC_STORE=0xa65c1 --defsym=ANT_SEND=0x96499 -T helio.ld "$t/r.o" "$t/h.o" -o "$t/helio.elf" 2>"$t/log" || { cat "$t/log" >&2; exit 1; }
sep='['
for s in .h1:0xa7588 .h4:0xc5aba .h2:0xe784e .h3:0xe77f4 .h5:0xe7830 .h6:0xe7954 .h7:0x9d04e .h8:0xc5c18 .h9:0xc5c6c .h10:0xc5cd0 .h11:0xc5cf2 .h12:0xc5d54 .h13:0xc5d6a .h14:0xc5d74 .h15:0x9c39e .h16:0xb9534 .text:0xf0900; do
    arm-none-eabi-objcopy -O binary -j "${s%%:*}" "$t/helio.elf" "$t/s.bin"
    printf '%s["%s", "%s"]' "$sep" "${s##*:}" "$(od -An -v -tx1 "$t/s.bin" | tr -d ' \n')"
    sep=', '
done
echo ']'
