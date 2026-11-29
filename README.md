# TubeFab

A Fusion add-in for round-tube work like roll cages, chassis and frames. You design the tubes on your real dies, it copes every joint, writes bend sheets and cut lengths, and exports a shop packet, 1:1 wrap templates, DXF, rotary G-code and STEP/IGES.

All the engineering math is plain Python with no dependencies (`TubeFab/tubefab_core`). The same engine runs inside Fusion and from the command line (`tools/tubefab_cli.py`). Every drawing and table shows **inches and millimetres**.

> **Status 0.1.0: first build.** The core engine is tested against independent hand calculations (32 tests, see *Verification*). The Fusion UI layer is checked against the Autodesk API docs and a mocked API, but it **has not been run inside Fusion yet**. Do the first-run checklist below before you trust it on a real job.

---

## Install (Windows)

1. Copy the `TubeFab` folder (the one containing `TubeFab.py` and `TubeFab.manifest`) to
   `%APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\TubeFab`
2. In Fusion: **Utilities > Add-Ins > Scripts and Add-Ins > Add-Ins tab > TubeFab > Run**. Tick *Run on Startup* if you want it loaded every time.
3. A **TubeFab** panel appears on the **Solid** tab with four commands.

The die library is saved to `%APPDATA%\TubeFab\dies.json`. It starts with **generic** dies flagged *not verified*. Replace them with your own tooling.

## Workflow

| Step | Command | What it does |
|---|---|---|
| 1 | **Die Library** | Add your dies: OD, nominal CLR, clamp (grip) length, min tail, max angle. Then run the guided calibration (one test bend). It solves the released CLR, the stock-consumption factor *k* and a springback point. Mandrel elbows from suppliers (JMD, Stainless Bros, Vibrant…) are a die type too. |
| 2 | **Tube from Lines / Points** | Pick sketch lines (a whole wireframe works: chains split at junctions, and corners become bends on the die radius) or pick points in order (END A → END B). Each tube becomes its own component with a centreline sketch and a hollow Pipe body. Its definition is stored on the component, so it can be re-solved later. |
| 3 | **Cope, Check & Order** | Set the assembly order (base first). Later tubes are coped to the earlier tubes they land on. Two-tube corners are mitred. The cuts go into the model as re-runnable Combine features, and the design check is shown. |
| 4 | **Export Shop Files** | Pick a folder. Writes the shop packet PDF, 1:1 wrap PDF, wrap and developed-blank DXFs (in + mm), G-code per stick (optional), STEP + IGES per tube, the project file and the design check. |

## Outputs

* **Shop packet PDF**
  * Job overview with counts, cut list, stock, design check and a "how to read" key.
  * One card per tube: saw length, ends (cope depth, OD weld gap, hole-saw notcher settings), the bend table, marks with stations and theta, a developed-blank schematic, and steps.
  * Bender tables (LRA/YBC), centreline XYZ apex table, and the stock layout.
* **1:1 wrap templates PDF**
  * Cope, miter and plate bands, one OD circumference wide, with T0 scribe edges, theta ticks, the long-point line, KEEP/WASTE labels and notcher settings.
  * Landing (saddle) templates for host tubes, with slot cut-outs when tabs are on.
  * Every sheet has a 4 in and a 100 mm check bar. Bands wider than the sheet tile with 12.7 mm overlaps and alignment crosses.
  * **Print at 100 % / Actual size.**
* **DXF (R12)**: the same templates and the developed blanks, at true size, in inches and mm. Use them to laser-cut templates from card, or as CAM input.
* **Rotary G-code**: one program per stock stick. X runs along the tube, and the rotary axis is either A in degrees or Y as wrapped distance. Includes kerf compensation toward the waste side, lead-in, pierce delay, optional Z moves and optional G93. **This is a generic post.** Check axis directions, zero, codes and feeds with your controller, and dry-run on scrap.
* **Project file** (`.tubefab.json`): tubes, dies, settings and order. `python tools/tubefab_cli.py job.tubefab.json -o out` regenerates everything without Fusion.

## Conventions (also printed in every packet)

* **END A / END B**: the first and last apex point of the tube.
* **Theta (T)**: T0 is the **outside of bend 1**, carried along the tube without twist. On straight tubes, T0 is the side facing +Z. Scribe a T0 line the full length of every blank before bending.
* **Stations**: measured along the straight blank from the END A sawn end (the long point).
* **Feed**: for bend 1, from the leading sawn end to the bend-start mark. After that, the straight between the end of one bend and the start of the next. `A>B` means END A goes into the die first. The add-in picks the direction that needs the least extra grip stock. If the first straight is too short for the clamp, it adds grip stock to the blank and tells you to bend first, then cut that end.
* **Rotate**: + means turn the tube **clockwise** as seen from the trailing end looking toward the die. Bend 1 is the 0 datum. The die's rotation offset is added.
* **Set to**: the finished angle corrected for springback from calibration (linear fit through your test bends).
* **Copes**: computed exactly against each host cylinder (any angle, offset, or cluster of hosts). The "fit" profile is a radial cut with **no interference at the bore**. The resulting OD gap is reported as weld prep.

## Guided calibration (Die Library)

1. Saw a straight test blank and write down its length.
2. Bend it once (e.g. 90°) and note the dial angle.
3. Measure the finished angle and the released CLR.
4. Measure each leg from the sawn end to the apex. For a 90° bend on a flat table, that is the end to the far outside of the other leg, minus OD/2.
5. Enter the numbers and tick *Apply calibration*. TubeFab solves *k* (stock consumed by the bend ÷ geometric arc), stores the released CLR, and adds the (dial, measured) springback point. Two or more test bends at different angles give a linear springback fit.

## Feature coverage

Done in 0.1:

* Tubes from points and from sketch-line wireframes (junctions split members)
* Die library: nominal and calibrated CLR, springback, k, rotation offset, mandrel elbows
* Guided calibration
* Design check: bend fit, grip and tail, max angle, die OD match, copes reaching into bends, landings on bends, stock fit
* Copes: single, multi-host clusters, offset joints, fit-up gap, radial "fit" profile
* Assembly-order coping and miter corners
* Hole-saw notcher settings
* Tab-and-slot (in the outputs; not modelled in Fusion yet)
* Saddle and landing marks
* Bend and clamp references
* LRA/YBC tables and XYZ apex table
* Shop packet, 1:1 wraps and landing templates
* DXF (wraps and developed blanks)
* Nesting on stock
* Rotary G-code (generic post)
* STEP/IGES as modelled
* Project file and standalone CLI

Planned next:

* Linked mirrored tubes
* Editing points and "update assembly from points" with the gizmo
* Hosted brace ends that slide along a host
* Tube anchors
* Extract centrelines from imported tube bodies
* Scan references (ball targets, tube sections)
* Live viewport marks (custom graphics)
* Tube ID and bend-info etching
* Wall-feature routing
* Tube-to-plate UI
* Gussets
* Developed STEP
* HTML shop guide
* 3D torch preview

## Verification (run `python -m pytest tests`)

* A published sample (1.5 × .120 tube on a 6.24" CLR die, single 90°) reproduces exactly: start 7.198", arc 9.802", tail 9.000", blank 26.000", and clamp faces at 2.823" (A>B) and 4.625" (B>A).
* **Bender re-simulation**: the bend schedule is fed back through a simulated bender (feed, rotate, bend), in both feed directions. The tube's apex points come back to within 1e-6 mm, which proves the feed lengths, the rotation sign and the angles.
* Copes: the perpendicular equal-OD profile matches the closed form. For 30–75° joints with offset, every contact point lies on the host OD and is the first contact. The fit profile leaves the whole wall clear of the host. Multi-host copes take the first contact. Excessive offset is flagged.
* Calibration solver round-trip, springback fit, nesting kerf, G-code kerf and lead-in, and DXF band width = π·OD.
* The 1:1 PDF, measured on a 100 dpi render: the 4 in bar is 400 px, and a 1.5" OD band is 471.5 px wide (π·1.5" = 471.2 px).
* The Fusion layer is checked against a mocked `adsk` API: commands register and unregister, and the sketch path build_tube draws is continuous with every arc on the die radius. API names were checked against the Autodesk Fusion API reference (PipeFeatures with `sectionSize`/`sectionThickness`, `Features.createPath`, `TemporaryBRepManager.createCylinderOrCone`/`createBox`, `BRepBodies.add` with a base feature).

### First run in Fusion: checklist

1. Run the add-in and confirm the TubeFab panel shows on the Solid tab.
2. Draw a 3-line U in a sketch. Use **Tube from Lines** with a 1.75" die. Check that the body OD and wall are right and that the bends sit on the die CLR. Inspect → Measure: `sectionSize` is assumed to be the diameter.
3. Add a brace line that ends on the U's centreline. Build it, then run **Cope, Check & Order**. The brace should be cut to the U, and re-running should replace the cut, not stack another one.
4. Export, print the wrap PDF at 100 %, measure both bars, then wrap a band on a scrap tube.
5. Before any G-code touches a machine, dry-run it in air, then cut scrap.

## Notes

* This is a manufacturing check only. It is not a structural, sanctioning-body or regulatory certification.
* The CLR, clamp length and wall values in the default dies are generic starting points (`verified: false`). Measure your tooling.
