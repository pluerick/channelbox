# Model 2 - Retro cable box / revision B

A printable 1990s cable-box enclosure for the Raspberry Pi Zero 2 W. This is **Model 2**; the [compact case with enlarged SD access is Model 1](../model-1-compact/README.md).

Revision B raises the four Pi mounting posts **3 mm**, from **6.16 to 9.16 mm above the inside floor**. Mounting-hole centres, pilot diameters, port openings, lid and all other printed parts retain their geometry. Reprint only the base if you already printed Model 2 revision A. No software update is required.

[Download channelbox-model-2-cable-box.zip](channelbox-model-2-cable-box.zip) for the complete Model 2 files and common rebuild/check scripts.

![Actual CAD preview](docs/retro_preview.png)

The shell is **190 wide × 120 deep × 42 high, in millimetres**. The rectangular keys project 1 mm from the front. Optional feet add 3 mm underneath. Base and lid each fit their own Ender 3 plate; do not try to print both on one plate.

The front has a power-symbol key on the left, a dark red removable display blank, a separate unlabelled IR aperture, and CH+ above CH− on the right. The existing Twidec PBS-110-X6C 7 mm normally-open switches provide the return springs and electrical contacts; there are no printed springs. Recessed top vents, a dark inset fascia and a lower chin give it the cable-box shape.

## Start with the button test

**Print `exports/01_button_test.3mf` before the full enclosure.** It contains the jig, one adjustable carrier and the power key. These use the same dimensions and print orientations as the enclosure.

1. Put the engraved key face through the jig's rectangular opening from the rear; its larger flange stays behind the panel.
2. Fit one existing switch into the carrier's 7.2 mm hole and secure it with its original washer/nut. Put the switch's round actuator toward the printed key.
3. Put the carrier's feet on the jig posts. Start two M2.5 × 6 mm screws in the slots, loosely.
4. Slide the carrier until the switch cap just touches the back of the key with **no preload**, then tighten the screws gently. Travel must stop against the switch's own stop; do not force it.
5. Check that the key presses and springs back freely, including when pressed near its edges. If it binds, clean the opening/elephant foot or lightly sand its sides. Do not enlarge the key-retaining flange away.

The rectangular guide clearance is 0.30 mm per side. The carrier adjusts ±2.5 mm from nominal, accommodating approximately 1.5–6.5 mm of switch-cap projection in front of the carrier panel. The existing switch's actual projection and travel have not been measured, so this test is essential. If it does not fit, change `source/dimensions.json` / the builder or report the measured difference before printing the shell.

## Parts and hardware

| Item | Quantity | Notes |
|---|---:|---|
| Pi Zero 2 W | 1 | Reuse your board, microSD, power and HDMI cables |
| Twidec PBS-110-X6C 7 mm switches | 3 | Reuse switches, wires, washers and nuts |
| Bare TSOP4838 IR receiver | 1 | Reuse your sensor; not a receiver breakout PCB |
| M2.5 × 6 mm pan-head screws | 14 total | 4 Pi, 4 switch carriers, 4 fascia, 2 display retainer |
| M3 × 6 mm countersunk screws | 4 | Lid; reuse from the earlier case if suitable |
| Thin double-sided tape or adhesive | As needed | Optional printed feet; no glue needed on IR sensor |
| Insulated wire / heat-shrink | As needed | The larger case may require extending existing leads |

There is no new electronic component required for this version. A working display, its mount, wiring and software will be a later addition.

| Printed file | Print quantity | Orientation supplied in STL / 3MF |
|---|---:|---|
| `base.stl` | 1 | Floor on bed |
| `lid.stl` | 1 | Outside/top face on bed |
| `fascia.stl` | 1 | Visible/front face on bed |
| `display_blank.stl` | 1 | Wide rear flange on bed; visible face up |
| `display_retainer.stl` | 1 | Broad rear face on bed |
| `carrier_power.stl` | 1 | Switch mounting panel front face on bed |
| `carrier_channels.stl` | 1 | Switch mounting panel front face on bed |
| `key_power.stl`, `key_up.stl`, `key_down.stl` | 1 each | Retaining flange on bed; visible face up |
| `ir_keeper.stl` | 1 | Flat rear face on bed |
| `adhesive_foot.stl` | 4 optional | Flat bottom on bed |
| `button_fit_jig.stl` | 1 test only | Floor on bed; not part of final assembly |

Dark grey or black for the case, black for the fascia, grey for the keys and dark red for the blank are suggested. A printed red blank is opaque; it is not an IR window. Keep the sensor's separate aperture uncovered.

## Slicing on your Ender 3

- 0.4 mm nozzle, 0.20 mm layers, 3 walls, at least 4 top and bottom layers, approximately 15–20% infill. Use your calibrated filament temperatures and printer profile.
- PLA is suitable for checking fit. PETG is an option for a warmer location, but needs its own fit/temperature settings. Keep the vents clear and do not stack hot equipment on top.
- Import the files at **100% / millimetres**. STL and 3MF parts are already rotated for printing; STEP and FreeCAD files are in assembly coordinates.
- The four 3MF files are **geometry only**, with no printer profile or G-code. Use the Ender 3 profile in your slicer and preview every layer.
- Plate 01 is the button test. Plate 02 is the base, centred on a 220 × 220 bed. Plate 03 is the lid. Plate 04 is the fascia and final small parts, including four optional feet.
- A 5 mm brim still fits around the base/lid on a nominal 220 × 220 mm bed. Check the positions of your bed clips and purge line; reposition objects if needed.
- Most small parts are designed to print without supports. Keys and the blank print with their wide flanges down, avoiding unsupported flanges. The IR shelf has a 45-degree support ramp. The base's rear ports and key reliefs have short bridges. Inspect the slicer preview; use local supports under the rear port roofs if your printer struggles with bridging. Keep supports out of pilots and narrow key guides.
- The display opening is open at the top of the base and closed by a small lid skirt. There is no 77 mm unsupported bridge across that opening.
- Clean stringing and elephant foot from sliding surfaces. Clear undersized screw pilots with a hand-held drill if necessary, then start screws by hand. These are direct plastic pilots, not threaded inserts. Do not use an impact driver or overtighten.

## Assembly

![Inside the case](docs/inside_preview.png)

1. **Disconnect power and remove the microSD card before moving/soldering the electronics.** Keep the same GPIO functions and grounds. Check insulation before closing the case.
2. Insert the three rectangular keys into the fascia from behind. The power symbol faces outward on the left; up and down arrows go at the top and bottom on the right. The wide flanges remain inside.
3. Put the display blank into its opening from the rear. Its small front plug sits slightly recessed, with its wide flange behind the fascia. Fit the retaining strap across its back; the raised pad faces the blank. Use two M2.5 × 6 screws into the fascia's two rear bosses.
4. Seat the fascia in the base's front recess and fasten its four corner holes to the base with four M2.5 × 6 screws. Route the button wires inward without trapping them under the fascia.
5. Fit the existing switches into their carriers. Mount the power carrier on the two left front floor posts; the two-switch carrier goes on the right. Secure with four M2.5 × 6 screws through the adjustment slots, initially loose. Adjust each carrier as in the test jig, checking both channel keys release, then tighten.
6. The IR receiver installs **eye toward the front, legs down**. Feed its leads downward/rearward through the open cradle. Rest the front bottom of its body on the small shelf and centre its eye behind the unlabelled aperture. Slide the keeper downward into the two vertical guide slots behind it; its top lip sits above the sensor. The lid's underside stop traps the keeper when closed. Do not pull on the legs to seat it. If your Amazon part's moulding differs from the nominal TSOP4838 package, test/adjust the cradle before forcing it in.
7. Mount the Pi **component/USB/HDMI side UP**, with its sockets toward the rear openings and its microSD edge toward the left-hand recessed slot. This is a deliberate orientation for this new case; do not copy the underside-up orientation from the old enclosure photo. The 58 × 23 mm mounting pattern and 9.16 mm standoff height are retained. Use four M2.5 × 6 screws. Existing wires soldered to the underside can stay there; route them through the space under/around the board without crushing them.
8. Connect and test power, HDMI, IR, and all keys with the lid off. Secure loose wire using the floor tie saddles. Keep wires out of the lid rim, IR-keeper stop and Pi/vent areas.
9. Check the microSD inserts, seats and can be withdrawn through the left finger well. Fit the lid's locating rim and fasten with four M3 × 6 countersunk screws. Do not force the rim.
10. Optionally attach the four feet underneath using tape/adhesive, away from vents. Suggested foot centres are X14/176 and Y25/108 mm, measured from the front-left corner.

## Existing wiring, unchanged electrically

Use **physical pin numbers** below, not counts from an ambiguous photograph. Because the board faces a different way in this case, identify pin 1 on the board before connecting anything.

| Part / wire | Pi physical pin | BCM GPIO / function |
|---|---:|---|
| Power switch signal | 5 | GPIO3 (wake + shutdown; legacy pin 11 / GPIO17 still supported) |
| Power switch ground | 9 | GND |
| Channel-up switch signal | 13 | GPIO27 |
| Channel-up switch ground | 14 | GND |
| Channel-down switch signal | 15 | GPIO22 |
| Channel-down switch ground | 20 | GND |
| TSOP4838 **right leg**, eye facing you, legs down | 1 | 3.3 V supply |
| TSOP4838 middle leg | 6 | GND |
| TSOP4838 left leg | 16 | GPIO23 / IR signal |

Button contacts have no polarity. Do not connect a button to a supply rail. This table is for the bare **TSOP4838**, whose OUT/GND/VS pin order is confirmed in the [Vishay datasheet](https://www.vishay.com/docs/82459/tsop48.pdf); other receiver models or modules may differ. No capacitor footprint is required in the printed cradle; existing wiring can be reused.

## Display later

The current blank is **not a working display** and has no fake illuminated digits. The fascia opening is 58 × 18 mm. The plug has 0.25 mm clearance per side and is held by a screwed rear strap. Removing the strap and blank leaves room for a module-specific replacement. A nominal 70 × 14 × 27.5 mm rectangular bay is reserved behind the face; actual module PCB, screw-head and wiring clearances must be checked once selected. This does not promise compatibility with every display of a given digit count.

No production software update is needed for this enclosure. Power, channel keys and IR continue using their existing configuration. A future live display will require software changes.

## Files and reproducibility

- `exports/`: oriented STLs, individual assembly-coordinate STEP files, assembly STEP and editable FreeCAD document.
- `docs/`: CAD previews, dimension/print sheets and JSON validation reports.
- `source/dimensions.json`: principal dimensions. `source/build_retro.py` contains the detailed editable geometry; some mechanical constants remain in the builder.
- `source/export_plates.py`: creates and validates bed layouts.
- `source/make_previews.py` and `source/cad_render.py`: render actual triangulated CAD.
- `../check_post_revision.py`: compares STEP geometry against the preceding model; recorded results are in `docs/post_revision_check.json`. Only the post tops changed; the report also checks the inverted bare Pi connector envelopes.

On this PC, rebuild from the project folder in PowerShell:

```powershell
& 'C:\Program Files\FreeCAD 1.0\bin\python.exe' .\source\build_retro.py
& 'C:\Program Files\FreeCAD 1.0\bin\python.exe' .\source\export_plates.py
& 'C:\Program Files\FreeCAD 1.0\bin\python.exe' .\source\make_previews.py
& 'C:\Program Files\FreeCAD 1.0\bin\python.exe' .\source\make_build_sheet.py
```

Every STL is checked for a valid single solid, closed manifold mesh, consistent normals and one connected component. Assembly checks cover plastic intersections, simplified hardware envelopes, four key-travel positions, three carrier-adjustment positions, nominal nuts/wiring, the SD withdrawal path, and the reserved display bay. Plates are checked against a 220 × 220 bed and for overlapping part bounds.

**This is CAD-validated, not physically print-tested.** Switch dimensions outside the known 7 mm mounting size are approximate; run the fit jig first. Physical connector/cable fit, actual IR-package moulding, button feel and temperature still need testing on your assembled unit.
