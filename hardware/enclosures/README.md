# ChannelBox enclosures

Choose one model. Both fit the Raspberry Pi Zero 2 W and print on an Ender 3.
Their **four Pi mounting posts are 9.16 mm above the inside floor**, 3 mm taller
than the previous versions. Mounting-hole centres, pilots and port openings have
not moved. GPIO wiring and application software are unchanged.

| Model | Shape and size | Files and instructions | Complete download |
|---|---|---|---|
| **Model 1** | Compact case, **88 × 68 × 38 mm**, enlarged recessed SD-card opening | [Compact model](model-1-compact/README.md) | [channelbox-model-1-compact.zip](model-1-compact/channelbox-model-1-compact.zip) |
| **Model 2** | 1990s cable box, **190 × 120 × 42 mm**, rectangular keys and removable display blank | [Cable-box model](model-2-cable-box/README.md) | [channelbox-model-2-cable-box.zip](model-2-cable-box/channelbox-model-2-cable-box.zip) |

The model numbers describe the case designs, not software versions. Model 1 is
mechanical revision F; Model 2 is mechanical revision B. Each folder has its own
STLs, 3MF print layouts, STEP/FreeCAD files, source and validation reports. The
ZIP downloads contain the model folder and the common rebuild/check scripts.

**For an already printed case, only the base needs replacing.** Each model's
previous lid and other printed parts retain the same geometry. Model 2 builders
should run the small button fit test before printing a complete new enclosure.
The 3MF files contain geometry, not printer settings or G-code. Use millimetres,
100% scale and your own Ender profile.

![Model 1 compact enclosure](model-1-compact/docs/enclosure_preview.png)

![Model 2 retro cable box](model-2-cable-box/docs/retro_preview.png)

For the installed-board photograph and physical GPIO numbering, see the
[soldering guide](../../docs/wiring.md). Follow each model's assembly orientation;
the photographed compact board is underside up, while Model 2's assembly guide
uses the component side up. Do not copy left/right pad counts between views.

CAD checks cover solid/mesh validity and assembly clearances. STEP comparisons
confirm only the four post tops changed, and an additional check verifies the
bare Pi's connector bodies clear the fixed port openings with components facing
down as in the compact-case photo. Actual cable mouldings and print fit still
need testing. No production software update is needed.

## Rebuild both download bundles

After rebuilding each model using its README, run from this directory:

```powershell
& 'C:\Program Files\FreeCAD 1.0\bin\python.exe' .\package_models.py
```

`check_post_revision.py` compares an updated model against a previous model
folder. Each released model includes its recorded report in
`docs/post_revision_check.json`; rerunning the comparison needs the old folder.
