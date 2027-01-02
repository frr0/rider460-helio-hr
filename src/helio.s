@ helio: direct BLE heart rate from one strap at a fixed address. Optional: one BLE smart trainer (FTMS), and rides
@ that name a Garmin Edge 1050 as their recorder.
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
.equ TWO,  0x2b              @ central links available: 0 stock, 1 strap, 2 strap and trainer
.equ HRM_VALUE, 0x5f         @ attribute handles read from the strap
.equ HRM_CCCD,  0x60
.text
@ Settings, filled in by rider460.py. They come first, so that their addresses never move.
peer: .byte 0, 0, 0, 0, 0, 0, 0      @ strap: type << 1, then address LSB first
fit_garmin: .byte 0                  @ 1 = rides name a Garmin Edge 1050
trainer: .byte 0xff, 0, 0, 0, 0, 0, 0, 0     @ same format as the strap, type 0xff = no trainer
t_data: .hword 0             @ attribute handles: Indoor Bike Data value and CCCD, Control Point value and CCCD
t_data_cccd: .hword 0
t_ctrl: .hword 0             @ 0 = the trainer cannot be controlled
t_ctrl_cccd: .hword 0
t_resistance: .hword 0       @ highest resistance level, in units of 0.1
.balign 4

@ Trainer state: the last 16 bytes below the application's RAM. They belong to the SoftDevice in the stock layout, and
@ are only used after it accepted a RAM limit 16 bytes lower (TWO = 2).
.equ TR, 0x20004710
.equ T_LINK, 0               @ like LINK
.equ T_BUSY, 1               @ cycles left to wait for the answer to the last write
.equ T_STEP, 2               @ next write of the setup sequence, 4 = done
.equ T_TURN, 3               @ whose turn it is to be searched: 1 = trainer
.equ T_CAD,  4               @ rpm, 0xff = none
.equ T_COUNT, 5
.equ T_POWER, 6              @ W
.equ T_OP,   8               @ waiting control command, always read and written as one word:
                             @ operation, rolling resistance, value (16 bits); 0 = none
.equ T_SPEED, 12             @ mm/s, 0xffff = none
.equ T_NEW,  14              @ 1 = values not yet handed to the stock driver
.equ FEC,     0x2003646c     @ stock ANT+ FE-C receiver: state, 4 or more = connected
.equ FEC_RX,  0x20008fcd     @ stock: 1 = data has been received on this connection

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
    movs r6, #2              @ links: phone and strap
    adr.w r0, trainer
    ldrb r0, [r0]
    cmp  r0, #0xff
    beq  1f
    movs r6, #3              @ and trainer, which also needs room for its state
    subs r5, #16
1:  str  r5, [r4]
    mov  r0, r6
    subs r1, r6, #1
    bl   set_cfg
    cbnz r0, 2f
    mov  r0, r4
    bl   ENABLE
    cbz  r0, 3f
2:  cmp  r6, #3              @ refused: one link less, down to the stock configuration
    it   eq
    addeq r5, #16
    subs r6, #1
    cmp  r6, #1
    bne  1b
    str  r5, [r4]
    movs r0, #1
    movs r1, #0
    bl   set_cfg
    mov  r0, r4
    bl   ENABLE
    b    5f
3:  cmp  r6, #3
    bne  4f
    ldr  r1, =TR
    strd r0, r0, [r1]
    strd r0, r0, [r1, #8]
4:  subs r1, r6, #1
    ldr  r2, =INIT           @ the heart rate init may still have to run
    strb.w r1, [r2, #TWO]
    strb.w r1, [r7, #TWO]
5:  add  sp, #4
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
    ldrb.w r1, [r5, #TWO]
    cmp  r1, #2
    bne  0f
    ldr  r2, =TR
    ldrb r1, [r2, #T_LINK]
    cmp  r1, #0xfe           @ only one connection attempt runs at a time
    bne  0f
    adds r1, r6, #1
    movs r0, #0
    strd r0, r0, [r2]
    strd r0, r0, [r2, #8]
    movs r0, #0xff
    strb r0, [r2, #T_CAD]
    strb r1, [r2, #T_LINK]
    b    swallow
0:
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
1:  ldrb.w r1, [r5, #TWO]
    cmp  r1, #2
    bne  0f
    ldr  r2, =TR
    cmp  r0, #0x1b           @ TIMEOUT of a connection attempt: let the other device have a turn
    bne  8f
    ldrb r1, [r4, #8]
    cmp  r1, #2
    bne  deliver
    movs r0, #0
    ldrb r1, [r2, #T_LINK]
    cmp  r1, #0xfe
    ite  eq
    strbeq r0, [r2, #T_LINK]
    strbne.w r0, [r5, #LINK]
    ldrb r1, [r2, #T_TURN]
    eor  r1, r1, #1
    strb r1, [r2, #T_TURN]
    b    swallow
8:  ldrb r1, [r2, #T_LINK]
    adds r3, r6, #1
    cmp  r1, r3
    beq  trainer_event
0:  ldrb.w r1, [r5, #LINK]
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
request:                     @ r0 = evt_id, r6 = connection; the same answers for strap and trainer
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
    b    swallow

@ r0 = evt_id, r2 = TR
trainer_event:
    cmp  r0, #0x38           @ WRITE_RSP
    bne  1f
    ldrh r1, [r4, #6]        @ an accepted command is answered by an indication, so keep waiting for that
    cbnz r1, 0f
    ldrb r1, [r2, #T_STEP]
    cmp  r1, #2
    bhi  swallow
0:  movs r1, #0
    strb r1, [r2, #T_BUSY]
    b    swallow
1:  cmp  r0, #0x11           @ DISCONNECTED
    bne  2f
    movs r1, #0
    strb r1, [r2, #T_LINK]
    bl   fec_lost
    b    swallow
2:  cmp  r0, #0x39           @ notification or indication
    bne  request
    ldrh r1, [r4, #10]
    ldrb r0, [r4, #12]
    cmp  r0, #2
    bne  3f
    movs r0, #0
    strb r0, [r2, #T_BUSY]
    ldrb r0, [r4, #18]       @ result of a command: 5 = control not permitted, so ask for control again
    cmp  r0, #5
    bne  4f
    ldrb r0, [r2, #T_STEP]
    cmp  r0, #4
    bne  4f
    movs r0, #2
    strb r0, [r2, #T_STEP]
4:  mov  r0, r6
    svc  #0xa4               @ confirm the indication
    b    swallow
3:  ldr.w r0, t_data
    uxth r0, r0
    cmp  r0, r1
    it   eq
    bleq bike_data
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
    cmp  r0, #2
    bne  0f
    bl   trainer_poll
    cbnz r0, 1f
0:  ldrb.w r0, [r4, #LINK]
    cbnz r0, 1f
    movs r0, #0xfe
    strb.w r0, [r4, #LINK]
    adr.w r0, peer
    bl   search
    cbz  r0, 1f
    movs r0, #0
    strb.w r0, [r4, #LINK]
1:  bl   value
    cbz  r0, 2f
    movs r0, #1              @ no ANT sensor needs to be paired
    strb.w r0, [r4, #ON]
2:  bl   ENABLED
    pop  {r4, pc}

search:                      @ r0 = peer, r4 = REC
    adr  r1, scan
    ldrb.w r2, [r4, #TWO]
    cmp  r2, #2
    it   eq
    addeq r1, #scan_turn - scan
    adr  r2, conn
    movs r3, #1
    svc  #0x8c               @ sd_ble_gap_connect
    bx   lr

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
    cbz  r0, 1f
    movs r0, #1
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

@ ---- BLE smart trainer. The stock driver only knows ANT+ FE-C and exchanges 8-byte pages with the radio, so FTMS is
@ translated to and from those pages. Pairing, menus, display and recording stay stock.

@ Indoor Bike Data notification; r2 = TR, r4 = event. Values are only stored: the event task may be short of stack.
bike_data:
    push {r4-r7, lr}
    ldrh r5, [r4, #14]       @ length
    add.w r1, r4, #16
    add  r5, r1              @ end of the data
    ldrh r3, [r1], #2        @ flags
    movw r4, #0xffff
    lsls r0, r3, #31         @ bit 0 clear: speed, 0.01 km/h
    bmi  1f
    ldrh r4, [r1], #2
    movs r0, #25
    muls r4, r0
    movs r0, #9
    udiv r4, r4, r0
    usat r4, #16, r4
1:  lsls r0, r3, #30         @ average speed
    it   mi
    addmi r1, #2
    ldrb r6, [r2, #T_CAD]
    lsls r0, r3, #29         @ cadence, 0.5 rpm
    bpl  2f
    ldrh r6, [r1], #2
    lsrs r6, r6, #1
    cmp  r6, #254
    it   hi
    movhi r6, #254
2:  lsls r0, r3, #28         @ average cadence
    it   mi
    addmi r1, #2
    lsls r0, r3, #27         @ total distance
    it   mi
    addmi r1, #3
    lsls r0, r3, #26         @ resistance level
    it   mi
    addmi r1, #2
    ldrh r7, [r2, #T_POWER]
    lsls r0, r3, #25         @ power
    bpl  3f
    ldrsh r7, [r1], #2
    usat r7, #12, r7
3:  cmp  r1, r5
    bhi  4f                  @ truncated
    lsls r0, r3, #31         @ continued in another notification, which carries the speed
    it   pl
    strhpl r4, [r2, #T_SPEED]
    strb r6, [r2, #T_CAD]
    strh r7, [r2, #T_POWER]
    movs r0, #1
    strb r0, [r2, #T_NEW]
4:  pop  {r4-r7, pc}

@ The link is gone: a connected receiver goes back to searching. State 0 is left to the stock code: there it means that
@ the ANT channel is closed, and a wrong 0 or a wrong 4 makes it open or close a channel twice, which blocks its queue.
fec_lost:
    ldr  r1, =FEC
    ldrb r0, [r1]
    cmp  r0, #4
    blo  1f
    movs r0, #3
    strb r0, [r1]
1:  bx   lr

@ Sensor task cycle; r4 = REC. Returns 1 if the strap must not be searched now.
trainer_poll:
    push {r4-r7, lr}
    sub  sp, #20             @ +0 write parameters or frame, +12 value or decoder event
    ldr  r5, =TR
    bl   TRAINER_ON
    mov  r6, r0
    ldrb r7, [r5, #T_LINK]
    cmp  r7, #0xfe
    beq  poll_busy
    cbnz r7, connected
    cbz  r6, poll_done
    ldrb.w r0, [r4, #LINK]
    cmp  r0, #0xfe
    beq  poll_done
    cbnz r0, 1f              @ strap connected: no turns needed
    ldrb r0, [r5, #T_TURN]
    cbz  r0, poll_done
1:  movs r0, #0xfe
    strb r0, [r5, #T_LINK]
    adr.w r0, trainer
    bl   search
    cbz  r0, poll_busy
    movs r0, #0
    strb r0, [r5, #T_LINK]
poll_done:
    movs r0, #0
    b    poll_exit
poll_busy:
    movs r0, #1
poll_exit:
    add  sp, #20
    pop  {r4-r7, pc}

connected:
    subs r7, #1              @ connection handle
    cbnz r6, 1f
    mov  r0, r7              @ trainer switched off in the menu
    movs r1, #0x13
    svc  #0x76
    b    poll_done
1:  ldrb r0, [r5, #T_NEW]
    cbz  r0, 2f
    ldr  r0, =FEC
    ldrb r0, [r0]
    cbz  r0, 2f              @ the stock code has not opened its channel yet
    bl   deliver_pages
    ldrb r0, [r5, #T_LINK]
    cbnz r0, 2f
    bl   fec_lost            @ disconnected meanwhile
    b    poll_done
2:  ldrb r0, [r5, #T_BUSY]
    cbz  r0, 3f
    subs r0, #1
    strb r0, [r5, #T_BUSY]
    b    poll_done
3:  adr.w r6, t_data
    ldrb r4, [r5, #T_STEP]
    movs r3, #1              @ length
    ldrh r1, [r6, #4]        @ control point
    ldrh r0, [r6, #2]
    mov  ip, r0
    ldrh r0, [r6, #6]
    movs r6, #0              @ command being sent
    cbz  r4, 4f
    cmp  r1, #0
    beq  poll_done
4:  cmp  r4, #1
    bhi  6f
    ite  eq                  @ CCCDs: notifications for the data, indications for the control point
    moveq r1, r0
    movne r1, ip
    adds r2, r4, #1
    movs r3, #2
    b    write
6:  movs r2, #0              @ request control
    cmp  r4, #2
    beq  write
    movs r2, #7              @ start or resume
    cmp  r4, #3
    beq  write
    ldr  r6, [r5, #T_OP]
    cmp  r6, #0
    beq  poll_done
    uxtb r2, r6
    lsrs r0, r6, #16
    cmp  r2, #0x11
    beq  7f
    orr  r2, r2, r0, lsl #8  @ resistance: 1 byte, power: 2 bytes
    subs r3, r2, #0
    uxtb r3, r3
    subs r3, #2              @ 4 -> 2, 5 -> 3
    b    write
7:  lsls r0, r0, #8          @ simulation: wind 0, grade, rolling resistance, wind coefficient 0.51 kg/m
    ubfx r3, r6, #8, #8
    orr  r0, r0, r3, lsl #24
    lsrs r3, r0, #8          @ bytes: 11 00 00 gradeL | gradeH crr cw
    uxtb r3, r3
    orr  r2, r2, r3, lsl #24
    lsrs r0, r0, #16
    orr  r0, r0, #51 << 16
    str  r0, [sp, #16]
    movs r3, #7
write:                       @ r1 = attribute, r2 = first bytes, r3 = length
    str  r2, [sp, #12]
    lsls r1, r1, #16
    adds r1, #1              @ write request
    lsls r3, r3, #16
    add  r2, sp, #12
    stm.w sp, {r1, r3}
    str  r2, [sp, #8]
    mov  r0, r7
    mov  r1, sp
    svc  #0xa3
    cmp  r0, #0
    bne  poll_done           @ not accepted: repeated in the next cycle
    cbz  r6, 1f
    add.w r1, r5, #T_OP      @ sent, unless a newer command has arrived
    ldrex r2, [r1]
    cmp  r2, r6
    it   eq
    strexeq r3, r0, [r1]
1:
    movs r0, #50
    strb r0, [r5, #T_BUSY]
    cmp  r4, #4
    it   lo
    addlo r4, #1
    strb r4, [r5, #T_STEP]
    b    poll_done

@ Hands the values to the stock receiver as FE-C pages; r5 = TR
deliver_pages:
    push {r4, r6, r7, lr}
    sub  sp, #24             @ frame: +1 message, +2 channel, +3 page; decoder event (6 bytes) at +12
    ldr  r6, =FEC
    movs r0, #0
    strb r0, [r5, #T_NEW]
    ldrb r1, [r6]
    cmp  r1, #4
    bhs  1f
    ldr  r1, =FEC_RX         @ makes the receiver report a new connection
    strb r0, [r1]
1:  movs r0, #0x10           @ general data: trainer, no distance, in use
    movs r1, #25
    ldrh r2, [r5, #T_SPEED]
    orr  r2, r2, #0xff << 16
    bl   page
    movs r0, #0x19           @ trainer data: count, cadence, power
    ldrb r1, [r5, #T_COUNT]
    adds r1, #1
    strb r1, [r5, #T_COUNT]
    ldrb r2, [r5, #T_CAD]
    uxtb r1, r1
    orr  r1, r1, r2, lsl #8
    ldrh r2, [r5, #T_POWER]
    lsls r2, r2, #8
    bl   page
    ldrb r0, [r6]
    cmp  r0, #4
    bne  2f
    ldr  r0, =0x00085100     @ channel ID message: device number from the address, device type 17
    str  r0, [sp]
    adr.w r0, trainer
    ldrh.w r0, [r0, #1]
    orr  r0, r0, #1          @ 0 would mean "none"
    orr  r0, r0, #17 << 16
    orr  r0, r0, #5 << 24
    str.w r0, [sp, #3]
    mov  r0, sp
    add  r1, sp, #12
    bl   FEC_DECODE
2:  add  sp, #24
    pop  {r4, r6, r7, pc}
page:                        @ r0 = page number, r1 = bytes 1-2, r2 = bytes 4-6; byte 3 = 0, byte 7 = in use
    push {r4, lr}
    ldr  r3, =0x00084e00
    str  r3, [sp, #8]
    orr  r0, r0, r1, lsl #8
    str.w r0, [sp, #11]
    orr  r2, r2, #0x30 << 24
    str.w r2, [sp, #15]
    add  r0, sp, #8
    add  r1, sp, #20
    bl   FEC_DECODE
    add  r0, sp, #20
    bl   FEC_STORE
    pop  {r4, pc}

@ ---- replaces the jump at 0xb9534, which sends an FE-C page to an ANT+ trainer; r0 = page, r1 = length
.global trainer_send
.thumb_func
trainer_send:
    ldr  r2, =REC
    ldrb.w r2, [r2, #TWO]
    cmp  r2, #2
    bne  9f
    ldr  r2, =TR
    ldrb r3, [r2, #T_LINK]
    subs r3, #1
    cmp  r3, #0xfd
    bhs  9f
    mov.w ip, #0             @ rolling resistance
    ldrb r3, [r0]
    cmp  r3, #0x30           @ basic resistance, 0.5 %
    bne  1f
    ldrb r1, [r0, #7]
    ldr.w r3, t_resistance
    uxth r3, r3
    muls r1, r3
    movs r3, #200
    udiv r1, r1, r3
    usat r1, #8, r1
    movs r3, #4
    b    3f
1:  cmp  r3, #0x31           @ target power, 0.25 W
    bne  2f
    ldrh r1, [r0, #6]
    lsrs r1, r1, #2
    movs r3, #5
    b    3f
2:  cmp  r3, #0x33           @ track resistance: grade 0.01 % from -200 %, rolling resistance 0.00005
    bne  4f
    ldrb r1, [r0, #7]
    lsrs r1, r1, #1
    it   eq
    moveq r1, #40            @ the Rider sends 0
    mov  ip, r1
    ldrh.w r1, [r0, #5]
    subw r1, r1, #4000
    sub.w r1, r1, #16000
    movs r3, #0x11
3:  orr  r3, r3, ip, lsl #8
    orr  r3, r3, r1, lsl #16
    str  r3, [r2, #T_OP]
4:  movs r0, #0
    bx   lr
9:  b.w  ANT_SEND

@ ---- replaces strh r1, [sp, #10] (product) at 0x9c39e; [sp, #8] = manufacturer, r0 = 1 for the ride itself
.global fit_id
.thumb_func
fit_id:
    strh.w r1, [sp, #10]
    cmp  r0, #1
    bne  1f
    adr.w r2, fit_garmin
    ldrb r2, [r2]
    cbz  r2, 1f
    movs r2, #1              @ Garmin
    strh.w r2, [sp, #8]
    movw r2, #4440           @ Edge 1050
    strh.w r2, [sp, #10]
1:  bx   lr

.balign 4
scan: .byte 0, 1
      .hword 320, 40, 0       @ 200 ms interval, 25 ms window, no timeout
      .byte 0, 0, 0, 0, 0
.balign 4
scan_turn: .byte 0, 1        @ with a trainer: 5 s each
      .hword 320, 40, 500
      .byte 0, 0, 0, 0, 0
.balign 4
conn: .hword 40, 80, 0, 400   @ 50-100 ms, latency 0, 4 s supervision
.ltorg
