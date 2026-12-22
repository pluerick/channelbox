# Pi Zero 2 W soldering diagram

## IR quick reference — EYE FACES YOU

Hold the **bare TSOP4838 with its rounded eye facing you and all three legs pointing DOWN**.

![IR receiver front view: left signal to physical 16, middle ground to physical 6, right 3.3 V to physical 1; enlarged underside Pi pad map](images/ir-eye-facing-you.png)

[Open the large IR illustration](images/ir-eye-facing-you.png) · [Scalable SVG](images/ir-eye-facing-you.svg)

| Leg, viewed from the eye/front | Wire to the Pi | In the original upside-down enclosure photo |
| --- | --- | --- |
| **LEFT** — receiver pin 1 / OUT | **GPIO23, physical pin 16** | **LOWER row, 8th hole from LEFT** |
| **MIDDLE** — receiver pin 2 / GND | **Ground, physical pin 6** | **LOWER row, 3rd hole from LEFT** |
| **RIGHT** — receiver pin 3 / VS | **3.3 V, physical pin 1** | **UPPER row, 1st hole from LEFT** |

**GPIO23 is not physical pin 23.** The supply goes to **3.3 V**, not a 5 V pad.
Disconnect power before soldering. The row counts apply only to the original
underside-up photo orientation described below; if you turn the board over or
rotate it, use the physical pin numbers instead. This mapping is for the **bare
TSOP4838**, not an arbitrary IR breakout module.

## Installed-board photo and all controls

This is the annotated photo of the installed ChannelBox board, with a separate
ground pad for each button and the IR receiver. Numbers marked on the photo
are **physical header pin numbers**. They are different from BCM GPIO numbers.

![ChannelBox Pi Zero 2 W horizontal soldering diagram with separate grounds](images/pi-zero2-soldering.png)

[Open the full-resolution diagram](images/pi-zero2-soldering.png).

## Match the photo orientation

Look into the open enclosure with the **HDMI/USB openings at the top**, the
**GPIO solder holes along the bottom**, and the **gold pad cluster at the left**.
The PCB underside faces you. The upper row of holes is closer to the Pi logo.
Count holes from the left separately in each row.

Disconnect the power supply before soldering. Each normally-open button has
two interchangeable wires: one goes to its GPIO pad, the other to its ground.
The software enables internal pull-ups.

| Connection | Physical pin | BCM / function | Hole in this photo |
| --- | ---: | --- | --- |
| Power button signal | 5 | GPIO3 | Upper row, 3rd from left |
| Power button ground | 9 | GND | Upper row, 5th from left |
| CH+ button signal | 13 | GPIO27 | Upper row, 7th from left |
| CH+ button ground | 14 | GND | Lower row, 7th from left |
| CH- button signal | 15 | GPIO22 | Upper row, 8th from left |
| CH- button ground | 20 | GND | Lower row, 10th from left |
| IR receiver signal | 16 | GPIO23 | Lower row, 8th from left |
| IR receiver ground | 6 | GND | Lower row, 3rd from left |
| IR receiver supply | 1 | 3.3 V | Upper row, 1st from left |

All Pi ground pads are electrically common. This layout gives each part its
own solder hole so multiple wires do not crowd one pad.

## Bare TSOP4838 receiver legs

With the **rounded sensor face pointing toward you and the three legs pointing
down**, wire the legs as follows:

| Receiver leg as you face it | Function | Pi solder hole in the photo |
| --- | --- | --- |
| Right (receiver pin 3) | VS / 3.3 V | Upper row, 1st from left (physical 1) |
| Middle (receiver pin 2) | GND | Lower row, 3rd from left (physical 6) |
| Left (receiver pin 1) | OUT / GPIO23 | Lower row, 8th from left (physical 16) |

Use the receiver's part number to verify its pinout; other IR parts and module
boards can differ. Power this receiver from **3.3 V**. Pi physical pins 2 and 4
are 5 V and are left unused in this layout. Insulate exposed legs and leave
wire slack so the joints are not pulled when the lid or board is moved.

The installed receiver currently works without a bypass capacitor. A small
100 nF capacitor across VS and GND, close to the receiver, can be fitted if
supply noise causes unreliable reception. Keep its lens clear when securing
it in the enclosure.

Short-pressing the power button toggles ChannelBox standby while keeping the Pi available over Wi-Fi. Holding the physical power button for 4 seconds initiates a safe OS shutdown so the SD card stays protected before unplugging; pressing the button again on **GPIO3 (physical pin 5)** wakes the Pi back up automatically. Older hardware wired to **GPIO17 (physical pin 11)** remains supported in software (except wake-from-halt requires pin 5 / GPIO3). Configure remote learning in the web interface; see [IR setup](../IR-SETUP.md).

## Printable enclosure

The [enclosure catalogue](../hardware/enclosures/README.md) has two separate designs:

- [Model 1 - compact case with enlarged SD access](../hardware/enclosures/model-1-compact/README.md)
- [Model 2 - retro cable box with a removable display blank](../hardware/enclosures/model-2-cable-box/README.md)

Both now have **9.16 mm Pi posts**, raised another 3 mm, with mounting-hole
centres and diameters retained. This page's photograph shows Model 1's inverted
board. Model 2's assembly guide uses the component side up; use physical pin
numbers rather than transferring left/right pad counts between orientations.

References: [Vishay TSOP48.. pinout](https://www.vishay.com/docs/82459/tsop48.pdf)
and [Raspberry Pi GPIO documentation](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#gpio).
