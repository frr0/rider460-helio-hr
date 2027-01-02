.syntax unified
.cpu cortex-m4
.thumb
.section .h1,"ax"
bl ble_enable
.section .h2,"ax"
bl hr_read
.section .h3,"ax"
bl hr_update
.section .h4,"ax"
bl on_event
.section .h5,"ax"
bl hr_poll
.section .h6,"ax"
bl hr_state
.section .h7,"ax"
bl hr_record
