# Model 1 - Compact enclosure / revision F

This is **Model 1**, the compact enclosure with the enlarged, recessed SD-card
opening. [Model 2, the retro cable box](../model-2-cable-box/README.md), is separate.

Revision F raises all four Pi mounting posts **another 3 mm**, from **6.16 mm to
9.16 mm above the inside floor**. The PCB's lower face is now 11.56 mm above the
outside bottom. This gives more clearance below the board and its connectors
when mounted with the component side down, as in the installed-board photo.

**Mounting-hole centres and pilot diameters are unchanged.** The Pi still uses
its 58 x 23 mm mounting pattern and 2.2 mm printed pilots. The HDMI/USB openings,
SD access, controls and lid-screw holes also retain their positions.

Reprint **only the base**. The previous revision C/D/E lids retain the same
geometry and fit revision F. This enclosure change requires no software update.

[Download channelbox-model-1-compact.zip](channelbox-model-1-compact.zip) for the
complete Model 1 files, editable source and common rebuild/check scripts.

## Files to print

| File in exports/ | Purpose |
| --- | --- |
| [base.stl](exports/base.stl) | Normal base with M3 printed lid-screw pilots |
| [base_heatset_optional.stl](exports/base_heatset_optional.stl) | Alternative base for M3 heat-set inserts; print this instead of the normal base if using inserts |
| [lid.stl](exports/lid.stl) | Matching lid; an existing revision C/D/E lid can be reused |
| [enclosure_parts.3mf](exports/enclosure_parts.3mf) | Geometry-only base/lid layout, with no printer-specific settings or G-code |
| switch_fit_coupon.stl, screw_fit_coupon.stl | Optional switch and screw fit tests |
| ir_fit_coupon.stl, insert_fit_coupon_optional.stl | Optional IR receiver and insert fit tests |

STL units are millimetres. Print at **100% scale**. The base is already floor
down, cavity up; the lid is exterior down. The shell is 88 x 68 x 38 mm and
fits on an Ender 3 bed. Suggested starting settings are a 0.4 mm nozzle,
0.2 mm layers, four walls, five top/bottom layers and 15–20% infill. Inspect the
port and finger-well roof bridges in the slicer; use local support if needed.

Hardware: four M2.5 x 6 mm board screws; four M3 x 6 mm countersunk lid screws;
three Twidec PBS-110-X6C momentary buttons with their own nuts. Optional insert
pilots are sized for nominal M3 inserts about 4.6 mm outside diameter x 4 mm
long; check the insert fit coupon against the inserts you own.

## SD-card access retained from revision D

The left side has an 8.1 mm-deep recessed finger well, bringing the frame close
to the card without moving the board sideways. The inner opening is 14.4 mm
wide x 18 mm tall, with a 20 x 21 mm flared outer mouth. The frame has 1 mm
clearance to the PCB edge. The original small opening was 7 mm tall.

![Recessed SD-card opening](docs/sd_access_preview.png)

The left button carries only the power symbol. CH+ and CH- are stacked at the
right with CH+ above CH-. The central TSOP4838 receiver opening is unlabelled.
Native mini-HDMI, USB data and micro-USB power openings are retained.

For the annotated solder-pad photo and separate-ground connections, see the
repository's [soldering guide](https://github.com/pluerick/channelbox/blob/main/docs/wiring.md). All GPIO numbers are BCM;
physical header numbers are identified separately in that guide.

## Editable CAD and rebuilding

`source/dimensions.json` contains the fit dimensions, including
`pcb_standoff_height: 9.16`. `source/build_enclosure.py` generates the actual
solids and exports STL, STEP and the FreeCAD document. The editable document is
`exports/model_1_compact.FCStd`; simplified electronics are reference
objects and should not be printed.

On the original Windows machine, run from this enclosure folder in PowerShell:

```powershell
& 'C:\Program Files\FreeCAD 1.0\bin\python.exe' source/build_enclosure.py
& 'C:\Program Files\FreeCAD 1.0\bin\python.exe' source/export_3mf.py
& 'C:\Program Files\FreeCAD 1.0\bin\python.exe' source/make_drawings.py
& 'C:\Program Files\FreeCAD 1.0\bin\python.exe' source/make_sd_access_preview.py
& 'C:\Program Files\FreeCAD 1.0\bin\python.exe' source/render_sheets.py
& 'C:\Program Files\FreeCAD 1.0\bin\python.exe' source/render_preview.py
```

Use a FreeCAD Python environment with Part/Mesh; preview scripts also need
numpy, Pillow and PySide2. Font discovery supports Windows Segoe UI or Linux
DejaVu. The builder checks valid connected solids, closed connected meshes,
normals, simplified board/connector/heatsink/IR/button clearance, the SD-card
removal path, and base/lid interference. Results are in `docs/validation.json`.

The common `../check_post_revision.py --model . --previous <revision-E-folder>`
compares STEP geometry with the previous model. It verifies that changes are
limited to the four post tops, mounting holes and port cutouts stay fixed, and
the lid is identical. It also checks the connector bodies with the Pi inverted
as in the installed-board photo. Results are in `docs/post_revision_check.json`.
Rerunning the comparison requires the earlier model's source and STEP files.

The older preview's simplified board/heatsink reference faces component side up;
the soldering photo shows component side down. The recorded additional clearance
check covers the inverted bare board. A 10 mm heatsink reference is only for the
component-up orientation; it does not fit under an inverted board on these posts.

Meshes and CAD clearances have been checked. Physical card grip, cable fit,
screw fit and the revised post height still require a print/assembly check.
