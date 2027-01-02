# Direct BLE heart rate on the Bryton Rider 460

An unofficial patch for the **Bryton Rider 460, firmware R045**, that makes the head unit connect directly to a
Bluetooth-only heart rate strap. It was written for the **Amazfit Helio Strap**. No phone relay and no replacement
firmware: a few hundred bytes are added to the original application.

> [!WARNING]
> This writes to the internal flash of your device. It can brick it and will probably void the warranty. It has been
> used on **one** Rider 460. Use it at your own risk. Not affiliated with Bryton, Amazfit/Zepp or Nordic.

## Status

| | |
|---|---|
| Shows the strap's heart rate (bpm and % fields) | works on the device with every ANT+ source off |
| Boots with a patched application | works on the device |
| Write, read back and restore one page through Engineer Mode | works on the device |
| `rider460.py` | `backup`, `diag` and `apply` used on the device; `restore` not yet |
| Reconnect after going out of range | emulator only |
| Heart rate in recorded rides | works on the device: heart rate curve, average and maximum were present in a short test ride |
| Downloading rides with the Bryton phone app | works on the device: the test ride was downloaded. The first version of the patch broke this; if you installed it, run `apply` again |
| Battery use | not measured yet |
| `--garmin-fit`: rides name a Garmin Edge 1050 | emulator only. Not known: whether the Bryton app and its uploads accept such a ride |
| `--trainer`: one BLE smart trainer (FTMS) | emulator only, with no real trainer. Not known: whether the RAM suffices for a third link; if not, the patch falls back to the strap alone |

## Requirements

- Rider 460 with firmware **R045**. Anything else is refused.
- Linux, Python 3.9+, `sg_raw` (package `sg3_utils` or `sg3-utils`), root.
- The stock firmware, which is Bryton's and is not included here:

  ```sh
  mkdir -p firmware
  curl -o firmware/img.bin https://corp.brytonsport.com/device/rider460/img.bin
  curl -o firmware/iap.bin https://corp.brytonsport.com/device/rider460/iap.bin
  ```

  The script checks their SHA-256. If Bryton publishes a newer version, they will no longer match.

## Check your strap first

`strap_probe.py` connects from a Linux PC without encryption and prints the heart rate notifications:

```sh
python3 strap_probe.py AA:BB:CC:DD:EE:FF public   # or: random
```

`bluetoothctl info AA:BB:CC:DD:EE:FF` shows the address type. The patch needs:

- notifications to arrive at security level 1 (no pairing);
- characteristic `0x2a37` at value handle `0x5f` and its CCCD at `0x60`. If yours differ, change `HRM_VALUE` and
  `HRM_CCCD` in `src/helio.s` and rebuild both JSON files (see Development; needs `arm-none-eabi` binutils).

Other straps may work this way, but only the Helio Strap has been tried.

## Install

1. Enter **Engineer Mode**: with USB connected, press all five buttons, then keep only **Back** held.
2. Make a backup, then apply the patch:

   ```sh
   sudo python3 rider460.py backup my-rider460.bin
   sudo python3 rider460.py apply AA:BB:CC:DD:EE:FF public
   ```

3. Reboot **only** if the last line says `VERIFIED`. Otherwise leave the device on and run `restore`.
4. Keep other devices from holding the strap's connection, and open a page with a heart rate field. Turn off any ANT+
   heart rate source while testing, or you may be looking at its value.

If no heart rate appears, install the diagnostic variant with `diag` instead of `apply`. Until a heart rate arrives it
shows a fixed number (a percentage field shows it relative to your maximum heart rate):

| Shown | Meaning |
|---|---|
| 150 | the BLE setup with two links was refused |
| 165 | the connection request was refused |
| 180 | searching for the strap |
| 195 | connected, but no heart rate received |

`sudo python3 rider460.py status` shows what is installed, and `restore` puts the stock pages back. A Bryton firmware
update is expected to remove the patch.

## Options

Both are off unless given, and both can be added to `apply` and `diag`. To change them, run the command again.

**`--garmin-fit`** writes manufacturer Garmin and product Edge 1050 (4440) into the `file_id` of each ride. The data and the
serial number are not changed. Rides recorded earlier keep their name. Garmin Connect is
reported to need the Unit ID of a real device for Training Status, challenges and badges; this option does not provide one.

**`--trainer SETTINGS`** connects to one Bluetooth-only smart trainer that speaks FTMS. Get the settings on a Linux PC, while
pedalling and with no app connected to the trainer:

```sh
bluetoothctl --timeout 15 scan le                       # shows the address
python3 trainer_probe.py 11:22:33:44:55:66 random       # or: public; prints the --trainer line
```

After installing, add the trainer on the Rider as if it were an ANT+ one. It appears with a number derived from its
address. Speed, cadence and power come from the trainer; target power, grade and resistance are sent to it. While the trainer
is switched on in the sensor menu the Rider searches for it, so switch it off for outdoor rides. An ANT+ trainer cannot be
controlled while the BLE one is connected. Run the probe again after a trainer firmware update, because the attribute
handles may move.

## How it works

The application runs on a Nordic nRF52840-class chip with a SoftDevice whose BLE API matches the public S140 headers.
Stock firmware configures one peripheral link (the phone) and no central links. The patch hooks these places:

| Address | Hook |
|---|---|
| `0xa7588` | enables BLE with one extra central link; and one more with `--trainer`; falls back step by step to the stock configuration if RAM is short |
| `0xc5aba` | takes the strap's events out of the queue before the stock observers see them |
| `0xe7830` | sensor task cycle: starts or retries the connection |
| `0xe7954` | "is this source connected?": yes while the strap delivers values, otherwise the stock ANT answer |
| `0xe784e` | heart rate read: returns the strap's value |
| `0xe77f4` | heart rate update: uses the strap's value when no ANT sensor is connected |
| `0x9d04e` | start of a ride: "record heart rate?" is yes even without a paired ANT sensor |
| `0xc5c18`, `0xc5c6c`, `0xc5cd0`, `0xc5cf2`, `0xc5d54`, `0xc5d6a`, `0xc5d74` | stock GATT module (MTU and data length): works for the phone on any connection handle, not only 0 |
| `0x9c39e` | writes the ride's `file_id`: product and manufacturer, if `--garmin-fit` was given |
| `0xb9534` | sends a page to an ANT+ FE-C trainer: goes to the BLE trainer as an FTMS command if one is connected |

The stock trainer code only knows ANT+ FE-C. The patch turns FTMS Indoor Bike Data into FE-C pages and hands them to the
stock decoder, so pairing, menus and recording are stock. With a trainer set, the SoftDevice gets 16 bytes less RAM, which
hold the trainer state.

The new code sits in zero padding at `0xf0900`. Without the strap, the stock heart rate path is kept, including ANT
sensors. The strap takes priority when both are present. The device looks for the strap whenever it is on, not only
while a heart rate field is visible.

### Engineer Mode protocol

Vendor commands travel in SCSI READ(10)/WRITE(10). CDB bytes 4-5 are the 2 KB chunk and byte 6 is the sub-command.

| Sub-command | Effect |
|---|---|
| `0x04` | byte sum of the bootloader |
| `0x0d` | read a chunk; chunks map 1:1 to `img.bin` |
| `0x0c` | write a chunk; an even chunk erases its 4 KB page first |
| `0x0f`, `0x18` | also write flash |
| `0x0e` | **erases the external flash** |

**The bootloader ignores the SCSI opcode**, so a "read" with the wrong sub-command writes or erases. The script only
sends the first three, and only writes seven application pages. It never writes the bootloader.

## Development

```sh
src/build.sh > src/helio.json
src/build.sh --defsym DIAG=1 > src/helio-diag.json
python3 -m unittest discover tests                              # no firmware needed
uv run --no-project --with unicorn python tests/emulate.py      # real firmware code, fake SoftDevice
```

## Related work

- [taladjidi/bryton-S510-mods](https://github.com/taladjidi/bryton-S510-mods)
- [lassehein/bryton-s810-ble](https://github.com/lassehein/bryton-s810-ble)

## License

MIT, for the code in this repository only.
