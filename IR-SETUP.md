# ChannelBox infrared remote setup

This adds an optional IR receiver to the Pi Zero 2 W. The phone's **Remote** page
can enable/disable IR, learn Power, Channel up, Channel down, and digits 0-9, clear or replace
assignments, cancel learning, and show the last received signal. Assignments are
saved on the Pi and survive restarts. Physical buttons remain optional.

## Parts selected

| Part | Selection | Amazon listing |
| --- | --- | --- |
| IR receiver | **Vishay TSOP4838**, bare three-pin, 38 kHz; one needed from the five-pack | https://www.amazon.com/dp/B0DR8CRK3Y |
| Universal remote | **GE 33709**, four-device universal IR remote, silver | https://www.amazon.com/dp/B01HSSAZX8 |
| Small extras | Three flexible wires, heat-shrink, and a 100 nF ceramic bypass capacitor | Use existing supplies if available |

Amazon's live pages were blocked during selection, so current checkout price and
stock could not be verified. These are identified Amazon listings, not a claim
of a particular delivery date. A retailer tracker listed the GE remote at $9.88
when consulted; treat that as indicative, not a current Amazon quote. The
receiver is also sold singly by Adafruit as product 157 if the Amazon pack is
poor value. The CAD is sized for the bare TSOP4838, not a larger module PCB.

You can also try an existing IR TV remote before buying the GE. Bluetooth-only
or RF-only controls cannot be learned by this IR receiver.

## Wiring

For the annotated solder-pad photo in the enclosure's horizontal orientation,
including the separate button grounds, use the [photo wiring guide](docs/wiring.md).

Disconnect Pi power before soldering. No GPIO header is required; soldering to
the correct unpopulated pads works. Verify the receiver's own pin numbering
against the Vishay drawing; other 38 kHz receivers can have different pinouts.

| TSOP4838 pin | Function | Pi connection |
| --- | --- | --- |
| 1 | OUT | **BCM GPIO23, physical pad 16** |
| 2 | GND | **Physical pad 6, GND**; pad 9/common button ground is also suitable |
| 3 | VS | **Physical pad 1, 3.3 V** |

An optional 100 nF bypass capacitor goes across receiver pins 3 and 2, close to
the receiver. The current build is being tested without one.
Keep the wires short, insulate the leads and provide strain relief. Power the
receiver from **3.3 V** so its output is compatible with the Pi GPIO; do not feed
a 5 V signal to GPIO23. Existing switches use GPIO3 (physical pin 5; legacy GPIO17 supported), GPIO22 and GPIO27.

## Install or update standalone software

Follow UPGRADE.md for the full 0.5.0 migration. Existing IR assignments and the
GPIO23 overlay are preserved; no rewiring is needed.

For a new receiver overlay, after installing the standalone app, use PuTTY:

```bash
sudo bash ~/channelbox-standalone/pi/install-ir.sh
sudo reboot
```

This installs ir-keytable, GPIO23 decoding and startup permissions. It clears
kernel keyboard mappings so an IR Power signal cannot become a Linux shutdown
key. A conflicting overlay on another pin is reported rather than overwritten.

## Learn the remote buttons

1. Open **http://channelbox-&lt;xxxx&gt;.local:8778** (or your Pi IP on port `8778`) on your phone and reload the page.
2. Open **Remote** and find **Infrared remote** below the main controls.
3. Select **Enable IR**. Wait for **Receiver ready**. Click the matching button
   on the drawn remote, then briefly press that button on the physical remote.
4. Click **Power / standby** on the drawn remote. Point the remote at the
   receiver and briefly tap the desired button within 30 seconds.
5. Repeat for **Channel up** and **Channel down**. Each needs its own signal;
   assigning a button already used by another control is rejected.
6. Try the buttons. Learning itself does not operate playback. Hold Power once:
   it should toggle standby only once. Channel holds start repeating after a
   short delay and are rate limited.

For the GE universal remote, choose a spare device mode and program a TV code
from its included code list for a brand you do not own. Samsung and LG codes
are useful starting points for the common NEC family of signals. Follow the
remote's manual when assigning its device mode, then keep that mode selected
while learning and using ChannelBox. This avoids
also changing your actual TV's power/channel state. If a code does not emit all
three buttons, try another code from that list, then learn again. You do not
need a ChannelBox manufacturer code: the application learns the decoded signal
the remote transmits. It supports the kernel's standard decoded protocols,
including NEC, Sony, RC5 and RC6; it is not a raw-pulse recorder for every
proprietary IR format. Avoid master-power macros that transmit several commands.

**Clear** removes one assignment; **Learn again** replaces it. **Cancel** and a
learning timeout keep an existing assignment. Turning IR off keeps assignments
for later. Power is ChannelBox standby, not a Pi shutdown or a TV power command.

## Enclosure

The separate **revision B / IR** enclosure package adds a **6.4 x 8.2 mm front
opening**, centered **X32, Z16.5 mm**, between Power and Channel down. The internal
adhesive cradle holds the bare 5 x 6.95 x 4.8 mm TSOP4838 with its lens facing
out and leads downward. The shell remains **88 x 68 x 30 mm** with the three
7.2 mm switch holes and native mini-HDMI/micro-USB openings.

Print `ir_fit_coupon.stl` first to check the receiver/cradle with your printer.
Then print the new base; the original revision A lid also fits because the lid
interface is unchanged. Secure the receiver to the rear cradle stop using a small
dab of neutral-cure electronics-safe silicone or suitable hot glue. Keep the
lens/window clear; printed opaque plastic must not cover the opening. Physical
fit and IR range need testing on your actual print.

## Diagnostics

In PuTTY:

```bash
sudo journalctl -u channelbox-client -n 80 --no-pager
ls -l /dev/lirc* /sys/class/rc/
sudo ir-keytable
```

If the phone reports hardware not configured, confirm the GPIO23 overlay was
installed and reboot once. If it says receiver ready but no signals appear,
check power/pin orientation and try another remote device code close to the
sensor. Do not run an `ir-keytable -t` test concurrently with learning if it
changes protocols/keymaps. No physical IR hardware was accessible during this
software/CAD change; automated tests cover frames, permissions, learning,
repeat behavior, API authorization and persistence.

## References

- Vishay pinout, supply range and dimensions: https://www.vishay.com/docs/82491/tsop382.pdf
- Linux decoded LIRC scancode interface: https://docs.kernel.org/userspace-api/media/rc/lirc-dev-intro.html
- Jasco device-mode programming and code lists: https://byjasco.com/pages/universal-remote-codes
- GE remote Amazon listing identifier/indicative offer: https://brickseek.com/products/ge-4-device-universal-tv-remote/396791
- Receiver Amazon listing identifier: https://bahamas.desertcart.com/products/30022830-tsop38238-ir-receiver-45m-through-hole-5-pieces

Version 0.4 adds digit learning to the same handset. Teach 0-9 and press three
digits in succession for direct tuning; 042 opens TV Guide. See UPGRADE.md to
update the server and Pi without reinstalling or resetting IR assignments.
