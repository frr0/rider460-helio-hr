@ helio: direct BLE heart rate from one strap at a fixed address.
@ State lives in padding bytes of the live HR record at 0x20036618.
.syntax unified
.cpu cortex-m4
.fpu fpv4-sp-d16
.thumb
.equ REC,  0x20036618
.equ INIT, 0x20006a34         @ record that the heart rate init copies over REC
.equ ON,   0x18              @ stock: 1 = a heart rate sensor is in use
.equ STATE, 0x28             @ stock: ANT state, 4 or more = connected
.equ LINK, 0x29              @ 0 idle, 0xfe connecting, else conn_handle + 1
.equ BPM,  0x2a              @ 0 = none
.equ TWO,  0x2b              @ 1 = two-link configuration active
.equ HRM_VALUE, 0x5f         @ attribute handles read from the strap
.equ HRM_CCCD,  0x60
.text
peer: .byte 0, 0, 0, 0, 0, 0, 0      @ type << 1, then address LSB first; filled in by rider460.py
.balign 4                    @ first, so that its address never moves

@ ---- replaces the call at 0xa7588; r0 = &ram_base
.global ble_enable
.thumb_func
ble_enable:
    push {r4-r7, lr}
    sub  sp, #4
    mov  r4, r0
    ldr  r5, [r0]
    ldr  r7, =REC
    movs r0, #0
    strb.w r0, [r7, #LINK]
    strb.w r0, [r7, #BPM]
    strb.w r0, [r7, #TWO]
    movs r0, #2
    movs r1, #1
    bl   set_cfg
    cbnz r0, 1f
    mov  r0, r4
    bl   ENABLE
    cbnz r0, 1f
    movs r1, #1
    strb.w r1, [r7, #TWO]
    ldr  r0, =INIT           @ the heart rate init may still have to run
    strb.w r1, [r0, #TWO]
    b    2f
1:  str  r5, [r4]            @ fall back to the stock configuration
    movs r0, #1
    movs r1, #0
    bl   set_cfg
    mov  r0, r4
    bl   ENABLE
2:  add  sp, #4
    pop  {r4-r7, pc}

set_cfg:                     @ r0 = links, r1 = central links, r5 = ram_base
    push {r1, lr}
    sub  sp, #16
    movs r2, #0
    strd r2, r2, [sp]
    str  r2, [sp, #8]
    movs r2, #1
    strb.w r2, [sp]
    strb.w r0, [sp, #2]
    movs r2, #6
    strh.w r2, [sp, #4]
    movs r0, #0x20
    mov  r1, sp
    mov  r2, r5
    svc  #105
    cbnz r0, 9f
    strd r0, r0, [sp]
    movs r2, #1
    strb.w r2, [sp, #1]
    ldr  r2, [sp, #16]
    strb.w r2, [sp, #2]
    movs r0, #0x40
    mov  r1, sp
    mov  r2, r5
    svc  #105
9:  add  sp, #20
    pop  {pc}

@ ---- replaces nop/adr at 0xc5aba; event buffer at caller's sp+16
.global on_event
.thumb_func
on_event:
    push {r4-r6, lr}
    add  r4, sp, #32         @ event
    ldr  r5, =REC
    ldrh r0, [r4]            @ evt_id
    ldrh r6, [r4, #4]        @ conn_handle
    cmp  r0, #0x10           @ CONNECTED
    bne  1f
    ldrb r1, [r4, #15]
    cmp  r1, #2              @ as central
    bne  deliver
    adds r1, r6, #1
    strb.w r1, [r5, #LINK]
    sub  sp, #16             @ enable notifications
    ldr  r1, =1 | HRM_CCCD << 16
    str  r1, [sp]
    mov.w r1, #2 << 16
    str  r1, [sp, #4]
    add  r1, sp, #12
    str  r1, [sp, #8]
    movs r1, #1
    str  r1, [sp, #12]
    mov  r0, r6
    mov  r1, sp
    svc  #0xa3
    add  sp, #16
    cmp  r0, #0
    beq  swallow
    mov  r0, r6              @ could not subscribe: drop the link, retry later
    movs r1, #0x13
    svc  #0x76
    b    swallow
1:  ldrb.w r1, [r5, #LINK]
    cmp  r1, #0
    beq  deliver
    cmp  r1, #0xfe
    beq  deliver
    adds r2, r6, #1
    cmp  r1, r2
    bne  deliver
    cmp  r0, #0x39           @ notification
    bne  2f
    ldrh r1, [r4, #10]
    cmp  r1, #HRM_VALUE
    bne  swallow
    ldrh r1, [r4, #14]
    cmp  r1, #2
    blo  swallow
    ldrb r1, [r4, #17]
    strb.w r1, [r5, #BPM]
    b    swallow
2:  cmp  r0, #0x11           @ DISCONNECTED
    bne  3f
    movs r1, #0
    strb.w r1, [r5, #BPM]
    strb.w r1, [r5, #LINK]
    b    swallow
3:  cmp  r0, #0x1f           @ CONN_PARAM_UPDATE_REQUEST: accept
    bne  4f
    mov  r0, r6
    add.w r1, r4, #8         @ GAP event parameters are 4-byte aligned
    svc  #0x75
    b    swallow
4:  cmp  r0, #0x21           @ PHY_UPDATE_REQUEST: auto
    bne  5f
    movs r1, #0
    push {r1, r2}
    mov  r0, r6
    mov  r1, sp
    svc  #0x8f
    add  sp, #8
    b    swallow
5:  cmp  r0, #0x23           @ DATA_LENGTH_UPDATE_REQUEST: defaults
    bne  6f
    mov  r0, r6
    movs r1, #0
    movs r2, #0
    svc  #0x90
    b    swallow
6:  cmp  r0, #0x52           @ SYS_ATTR_MISSING
    bne  7f
    mov  r0, r6
    movs r1, #0
    movs r2, #0
    movs r3, #0
    svc  #0xb1
    b    swallow
7:  cmp  r0, #0x55           @ EXCHANGE_MTU_REQUEST: keep 23
    bne  swallow
    mov  r0, r6
    movs r1, #23
    svc  #0xb5
swallow:
    pop  {r4-r6, lr}
    ldr  r1, =0xc5aa9        @ fetch the next event, skip the stock observers
    bx   r1
deliver:
    pop  {r4-r6, lr}
    ldr  r1, =0xc5ad0        @ what the replaced adr computed
    bx   lr

@ ---- replaces the call at 0xe7830, run by the sensor task on every cycle; returns "sensor enabled"
@ Reads only happen once a source is connected, so the link has to be started from here.
.global hr_poll
.thumb_func
hr_poll:
    push {r4, lr}
    ldr  r4, =REC
    ldrb.w r0, [r4, #TWO]
    cbz  r0, 1f
    ldrb.w r0, [r4, #LINK]
    cbnz r0, 1f
    movs r0, #0xfe
    strb.w r0, [r4, #LINK]
    adr.w r0, peer
    adr  r1, scan
    adr  r2, conn
    movs r3, #1
    svc  #0x8c               @ sd_ble_gap_connect
    cbz  r0, 1f
    movs r0, #0
    strb.w r0, [r4, #LINK]
1:  bl   value
    cbz  r0, 2f
    movs r0, #1              @ no ANT sensor needs to be paired
    strb.w r0, [r4, #ON]
2:  bl   ENABLED
    pop  {r4, pc}

@ returns the value to show, 0 = none; r4 = REC
value:
    ldrb.w r0, [r4, #BPM]
.ifdef DIAG                  @ no heart rate: show how far the connection got
    cbnz r0, 1f
    movs r0, #150            @ two-link configuration not active
    ldrb.w r1, [r4, #TWO]
    cbz  r1, 1f
    movs r0, #165            @ connect refused, or not started
    ldrb.w r1, [r4, #LINK]
    cbz  r1, 1f
    movs r0, #180            @ looking for the strap
    cmp  r1, #0xfe
    beq  1f
    movs r0, #195            @ connected, no heart rate received
1:
.endif
    bx   lr

@ ---- replaces ldrb at 0xe7954; r5 = REC; the stock code asks "connected?" before using a source
.global hr_state
.thumb_func
hr_state:
    push {r1, r4, r5, lr}
    mov  r4, r5
    bl   value
    cbz  r0, 1f
    movs r0, #5
    pop  {r1, r4, r5, pc}
1:  ldrb.w r0, [r4, #STATE]
    pop  {r1, r4, r5, pc}

@ ---- replaces cbnz/ldr at 0xe784e; r0 = stock "sensor enabled", r4 = REC; returns value to store
.global hr_read
.thumb_func
hr_read:
    push {r5, lr}
    mov  r5, r0
    bl   value
    cbz  r0, 2f
    vmov s0, r0
    vcvt.f32.u32 s0, s0
    vmov r0, s0
    pop  {r5, pc}
2:  ldr  r0, [r4]
    cbnz r5, 3f
    ldr  r0, =0x477fff00     @ 65535.0 = no value (stock)
3:  pop  {r5, pc}

@ ---- replaces vldr at 0xe77f4; s0 = integer, converted by the caller
.global hr_update
.thumb_func
hr_update:
    push {r1, lr}
    bl   value
    cbnz r0, 1f
    movw r0, #65535
1:  vmov s0, r0
    pop  {r1, pc}

@ ---- replaces the call at 0x9d04e, run when a ride starts: "is there a heart rate sensor to record?"
@ Asked once per ride, so the answer must not depend on the strap being connected at that moment.
.global hr_record
.thumb_func
hr_record:
    push {r4, lr}
    bl   SENSOR_CTL
    cbnz r0, 1f
    ldr  r4, =REC
    ldrb.w r0, [r4, #TWO]
1:  pop  {r4, pc}

@ ---- stock GATT module (MTU and data length), written for connection handle 0 only
@ The phone gets another handle when the strap link, or the search for it, holds 0. The module keeps one link record,
@ so it is shown handle 0, and the real one is put back wherever it leaves the module. r6 = module context there.
.equ GATT_HANDLE, 14         @ padding in the context, before its callback pointer

@ replaces the handle check at 0xc5c18; r0 = event, r1 = context
.global gatt_event
.thumb_func
gatt_event:
    ldrh r2, [r0, #4]
    movw r3, #0xffff         @ event without a connection
    cmp  r2, r3
    beq  1f
    push {r0, r2, r4, lr}
    strh r2, [r1, #GATT_HANDLE]
    movs r3, #0
    strh r3, [r0, #4]
    mov  r2, r0
    bl   GATT_STOCK
    pop  {r0, r2, r4, lr}
    strh r2, [r0, #4]        @ other observers get the same event
1:  bx   lr

@ replaces movs r0, #0 / svc at 0xc5c6c and 0xc5d74; r1 = MTU
.global gatt_mtu_request
.thumb_func
gatt_mtu_request:
    ldrh r0, [r6, #GATT_HANDLE]
    svc  #0xa5
    bx   lr

@ replaces strb r0, [r7, #4] / svc at 0xc5cf2; r0 = 0, r1 = MTU
.global gatt_mtu_reply
.thumb_func
gatt_mtu_reply:
    strb r0, [r7, #4]
    ldrh r0, [r6, #GATT_HANDLE]
    svc  #0xb5
    bx   lr

@ replaces the call at 0xc5d6a; r1 = data length
.global gatt_data_length
.thumb_func
gatt_data_length:
    ldrh r0, [r6, #GATT_HANDLE]
    b.w  DATA_LENGTH

@ replaces the callback calls at 0xc5cd0 and 0xc5d54; r1 = module event, handle at +2
.global gatt_callback
.thumb_func
gatt_callback:
    ldrh r0, [r6, #GATT_HANDLE]
    strh r0, [r1, #2]
    mov  r0, r6
    ldr  r2, [r6, #16]
    bx   r2

.balign 4
scan: .byte 0, 1
      .hword 320, 40, 0       @ 200 ms interval, 25 ms window, no timeout
      .byte 0, 0, 0, 0, 0
.balign 4
conn: .hword 40, 80, 0, 400   @ 50-100 ms, latency 0, 4 s supervision
.ltorg
