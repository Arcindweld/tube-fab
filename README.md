# TubeFab

A Fusion add-in for round-tube work like roll cages, chassis and frames. You design the tubes on your real dies, it copes every joint, writes bend sheets and cut lengths, and exports a shop packet, 1:1 wrap templates, DXF, rotary G-code and STEP/IGES.

All the engineering math is plain Python with no dependencies (`TubeFab/tubefab_core`). The same engine runs inside Fusion and from the command line (`tools/tubefab_cli.py`). Every drawing and table shows **inches and millimetres**.

> **Status 0.6.0.** The core engine is tested against independent hand calculations (135 tests, see *Verification*). Version 0.5 was run live in Fusion (build 2706.1.17): tubes, copes, tabs/slots, gussets, edits, mirrors, point connections, extraction, wall features, scan fits, import and every export. Cut fits measured 0.000 mm gap with no interference. Import Bend Data and Weld Estimate (0.6) are tested outside Fusion only so far.

---

## Download and install

Get the latest files from the **Releases** page of this repository. `installer/RELEASE_NOTES.md` has the full table.

* **Windows:** double-click `TubeFab-<version>-Setup.exe` and press OK. It installs the Fusion add-in and the standalone app for your user, with no admin rights needed. The app brings its own Python (python.org's embeddable package), so nothing else needs installing. `…-Windows.zip` holds the same files with an **Install TubeFab.cmd**.
* **Fusion add-in, Windows or Mac:** unzip `TubeFab-<version>-Fusion-AddIn.zip` and double-click **Install TubeFab for Fusion**. Restart Fusion and the TUBEFAB panel appears on the **Design > Solid** tab.
* **Standalone app, no Fusion needed:**
  * Windows: the Setup above, or `…-Standalone-Windows.zip`.
  * Mac: `…-Standalone-macOS.zip`. On first start, right-click > Open.
  * Linux: `…-Standalone-Linux.zip`.
  * Any computer with Python 3.9+: `…-Standalone-Python.zip`.

Manual add-in install: copy the `TubeFab` folder (the one containing `TubeFab.py` and `TubeFab.manifest`) to
`%APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\TubeFab` on Windows, or
`~/Library/Application Support/Autodesk/Autodesk Fusion 360/API/AddIns/TubeFab` on Mac.

The die library is shared by the add-in and the standalone app: `%APPDATA%\TubeFab\dies.json` on Windows, `~/TubeFab/dies.json` elsewhere. It starts with **generic** dies flagged *not verified*. Replace them with your own tooling.

## Standalone app (no Fusion)

`standalone/tubefab_app.py` runs the same engine as the add-in in its own app window. On Windows it uses the Microsoft Edge engine built into Windows in private app mode, so there are no tabs and no address bar, and your browser and accounts are not used. On Mac or Linux it uses Chrome or Edge if installed, otherwise the default browser. The window talks to a local server on 127.0.0.1 with a per-run token, and nothing is uploaded. Closing the window stops TubeFab.

1. Open a scan: STL, OBJ, PLY, XYZ, PTS or CSV. The units are guessed from the size, and you can override them.
2. **Orient the scan.** TubeFab levels the scan to the floor and guesses the front automatically, so the floor should sit flat on the grid and the green FRONT arrow should point at the windscreen. If it doesn't:
   * **Flip front/back** or **Upside down** fixes a reversed guess in one click.
   * **Turn / Tip / Roll** rotate the scan by 90° or 1°.
   * **Pick floor**, then click a flat part of the floor, levels the scan exactly to it.
   * The **Front / Side / Top** views make it easy to check.

   The panel shows the oriented length × width × height. A car cabin is about 120 × 55 × 45 in; if yours is very different, check the units or the orientation. A scan that does not read as an upright cabin is refused with an explanation, rather than given a wrong cage.
3. Choose what the car is for (the rulebook), the structure level and the vehicle weight.
4. Slide the green plane to the B-pillar (the main hoop station).
5. Press **Preview** for a quick fit, or **Generate cage** to fit, size with the FIA load-case pushover and check against the rulebook.
6. **Export shop files** writes these to `Documents/TubeFab/<job>_<date>`:
   * the shop packet PDF, 1:1 wraps, DXF and G-code
   * the rulebook report and the auto-cage report
   * a tube STL
   * a `.tubefab.json` file. Open it in Fusion with **TubeFab > Import Project** for solid tubes, copes and STEP.

Command line, with no browser:
`python tools/tubefab_cli.py autocage scan.stl --purpose fd-pro-2026 --weight 2800 --up auto --station 1260 -o out`
(`--up auto` levels and orients the scan automatically).
(`--list` shows the rulebook ids).

## Building a release (maintainers)

1. Set the version in `TubeFab/tubefab_core/version.py` and `TubeFab/TubeFab.manifest`. They must match; the build checks this.
2. Commit, then `git tag v<version> && git push --tags`.
3. GitHub Actions (`.github/workflows/release.yml`) runs the tests and builds:
   * the add-in zip
   * the Python zip
   * the Windows `Setup.exe` (`installer/windows/build_setup.ps1`, compiled with the C# compiler built into Windows) and the Windows zip
   * the macOS `.app` and the Linux app (PyInstaller)
   * `SHA256SUMS.txt`

   It then creates a **draft** release. Review it and press *Publish*.
4. Local build: `python tools/build_release.py`. Add `pyinstaller standalone/tubefab_app.spec` for the app.

The Windows installer and the Mac app are not code-signed yet, so Windows SmartScreen and macOS Gatekeeper show a warning on first start. Signing needs a code-signing certificate on Windows, and an Apple Developer ID plus notarization on Mac.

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

## Feature coverage (0.2)

All of these are in the add-in. Each was run live in Fusion, except where marked †.

**Design and revision**
* Guided workflow palette, with a live status line.
* 3D Tube Sketch. Enter points as typed, relative (`@dx,dy,dz`) or 2D in a working plane (press W to cycle the plane), or pick them on the model. Also does axis locks, closed hoops, mirrored twins and live preview.
* Place Points: by X/Y/Z offsets from a reference (optionally mirrored), or along a tube a set distance from either end, through bends.
* Tubes from sketch lines: a whole wireframe becomes tubes, and junctions split the members.
* Tube through points (closed hoops supported).
* Extract centrelines from tube bodies. Reconcile imported tubes into TubeFab tubes using a matching die, or a draft die it creates for you.
* Edit Points / Update from points, with the drag handle (triad) or typed coordinates. Joints that share the point move too, in one Undo.
* Point connections: a brace end is tied to its host and slides along it, around bends too, or to a typed distance. It can re-host itself or stay fixed if the host is deleted. Connections are captured automatically.
* Linked mirrored tubes (about the XZ, YZ or XY origin plane), plus Update Assembly.
* Tube anchors: snap points at the ends, bend tangents, bend midpoints and apexes.
* Driving points shown in the viewport.
* Scan references: ball-target sphere fit on scan meshes, and round or square section centres.
* 32 OD × wall presets. Materials include E235/E355, 25CrMo4, T45, DOM, 4130, 304/316/321 stainless, 6061/6063 aluminium and titanium.

* **Import Bend Data**: tubes from pasted or file XYZ corner points or LRA / YBC rows (inches, fractions or mm; several tubes per file). Nothing is built if any row is wrong.

**Tooling and checks**
* Die library with calibration: nominal and released CLR, springback (linear fit), stock-consumption k, a signed rotation offset, start-mark offset and mandrel elbows.
* Guided one-bend calibration.
* Linked die dimensions: saving a die rebuilds the tubes that use it.
* Change tube die, per bend or for the whole tube.
* Design check: bend fit, grip/tail, max angle, die OD, copes reaching into bends, landings on bends, stock fit, order conflicts and crossings.
* Diagnose Body: what TubeFab recognises in a body, and whether the model matches its definition.

**Coping and joints**
* Cope against single tubes or clusters (multi-cope), including offset joints.
* Radial no-interference "fit" profile, fit-up gap, tip relief.
* Assembly-order coping, with step groups (`A, B+C, D`). Re-running replaces the previous cuts.
* Miters at two-tube corners.
* Crossing members split into pieces.
* Joint override: choose "fit against" and "tubes to cut" per joint.
* Tab-and-slot: tabs are kept on the branch and slots are cut in the host. Auto reach and clearance.
* Tube-to-plate trim, or an opening cut in the plate.
* Gussets: taco (lipped), flat (optionally scalloped) and pillar. Preview geometry plus flat-pattern DXF with the bend line.

**Marks**
* Live viewport marks, with layers for saddle outlines, clamp references, bend start/end, IDs and bend info, the T0 datum, wall features and cut paths.
* Per-tube mark layout: feed direction, part-number position (from END A, END B or centre), rotation and text scale (25–400 %).
* Single-line or stencil (cut-through) etching.
* Wall features: holes and slots modelled in the tube wall are recognised, and each is set to cut, mark or skip in the outputs.

**Outputs**
* Shop packet PDF: cut list, tube cards, LRA/YBC tables, XYZ apex table, stock layout, and developed toolpath previews with cycle times.
* **Weld Estimate** (CSV + PDF): weld length per joint measured on the model's joint lines, plus filler, gas, time and cost from editable shop settings. A quoting aid, not a weld procedure.
* Bend data CSVs: LRA and XYZ per tube, in inches and mm. They read back in with Import Bend Data.
* 1:1 wrap PDF (tiled when too big for a sheet), with landing strips and slots.
* DXF in inches and mm for wraps, developed blanks and gussets.
* STEP per tube as modelled. IGES is blocked on Fusion Personal; STL is used if no CAD format is allowed.
* Developed (straight) blanks as STEP, with the real end cuts.
* Offline HTML shop guide: drawings, steps, assembly order, a progress checklist and notes saved in the browser, phone layout.
* Stock nesting with kerf, end trim and spacing.
* Rotary G-code from post presets (A axis, G93 inverse time, wrapped Y, no-Z). Includes marking operations, stencil IDs, wall features, slots, kerf compensation, lead-ins and a cycle-time estimate.
* Project export and import (`.tubefab.json`), and a standalone CLI.

**Not replicated**
* TubePro `.zx` export: proprietary format with no public spec. Send me a sample `.zx` and the TubePro version to build it.
* Licence and automatic-update service: not needed, since you own the code and update it from Git.
* † Fusion's script channel can't hold an interactive dialog open, so these were checked by clicking through your Fusion UI rather than scripted: every dialog opens, the 3D tube sketch built a tube, Edit Points moved a point with the handle and rebuilt it, Anchors made 26 points, and Show Marks drew the marks.

## Auto Cage from Scan (0.4)

**One dialog** (TubeFab panel → *Auto Cage from Scan*, also first in the palette):

1. Pick the scan (mesh or solid bodies of the car interior).
2. *Built for*: drift (Formula DRIFT), time attack / track day (SCCA), road racing (NASA),
   rally / circuit (FIA 253-8), rally raid (FIA 283-8), stage rally USA (ARA), desert (AORC),
   drag (NHRA), Australia, UK.
3. *Structure*: roll bar, cage, or full cage.  Enter the vehicle weight.
4. Click a point on the B-pillar (or behind the seat).  Optional: helmet centre, shoulder point,
   seats, axes, material, inch / metric stock, gap to the car (default 0.5 in / 12.7 mm).
5. Tick **Preview** to see the tubes (red = passes through trim), then **OK**: the tubes are
   built, coped, ordered, rule-checked and structurally checked, and a report opens.

How it fits the car (all measured from the scan): the cabin cross-section at the main hoop
station gives the floor (not the tunnel), the headliner and the innermost side wall at every
height; the main hoop legs follow the wall with a knee where it tumbles in, the top bar sits under
the lowest roof point across its width, and every free bend point is pushed off the scan until
the gap holds.  The front structure finds the windscreen header and the dash face / kick panel by
marching forward through the scan, follows the A-pillar to just above the dash and drops
vertically to the floor; if the bends would not fit the die it lowers the knee or goes straight.
Formula DRIFT gets continuous side tubes (roof rail + A-pillar) and a windscreen bar instead of a
3D front hoop (its 180 +/- 10 deg front-hoop rule).

Where the bracing goes (load paths, not decoration): backstays and the diagonal meet the main
hoop at its top corners, where the FIA main-hoop test loads it; door bars as an X (two level bars
where a pack limits the angle), harness bar at shoulder height, a dash bar between the front legs,
roof diagonal, backstay diagonal, windscreen pillars and anti-intrusion bars when the pack asks.
Sizes are the lightest stock with a die that meets the pack for each member, on a die radius
>= the pack minimum.

## Structural check

`tubefab_core/structure.py` runs the three FIA safety-cage homologation static load cases
(Homologation Regulations for Safety Cages, Art. 2.2) on a 3D beam model of the cage:

| Case | Load | Limit |
|---|---|---|
| Main hoop, vertical, flat rigid pad on top | 7.5 x m daN | 50 mm |
| Front hoop, driver side, pad tilted 5 deg forward / 25 deg outward | 3.5 x m daN | 100 mm |
| Main hoop side, horizontal, 550 mm above the foot | 3.5 x m daN | 50 mm |

m = test mass (vehicle + crew; default vehicle weight + 80 kg).  The analysis is a plastic-hinge
pushover: the load rises in steps, a hinge forms wherever a tube reaches its plastic moment
(reduced for axial force), the flat pad picks up new contact points as it comes down, and the
result is the total deflection along the load axis, or the load at which the cage becomes a
mechanism.  Compression members are also checked against Euler buckling between braced points.
Auto Cage then steps up the tubes that yield in the failing cases (hoops keep their OD while a
thicker wall exists, so the fit holds) and repeats, up to 10 passes.

Assumptions: rigid full-strength welded joints, feet fixed, design yield after welding from
`structure.DESIGN_YIELD` (DOM / seamless mild 355 MPa, 4130 435 MPa - conservative, edit for your
certs), small deflections, no tube-wall crushing under the pad.  It is a design and sizing tool:
not a homologation calculation (Art. 2.2.4 requires an FIA / ASN approved company), not a crash
simulation, and not a substitute for an engineer's sign-off on a car that will race.

## Runs on its own

Everything above - scan fitting, rule checks, the structural analysis, sizing, shop outputs - is
plain Python inside the add-in on your PC.  It needs no internet connection, no Claude and no
other service once installed.

## Rulebook design guidelines (0.3)

Commands: **Tag Members**, **Rulebook Check**, **Re-run Rulebook Check** (TubeFab panel, and the
*Rulebook* group of the palette).  The engine lives in `tubefab_core/rules/` and also runs from
the CLI / tests without Fusion.

Built-in rule packs (numbers and section references only, no rulebook text):

| Pack | Edition read | Confidence |
|---|---|---|
| FIA Appendix J 253-8 safety cages (Groups N, A, RGT) | 2020 chapter, which the 2026 Art. 253 refers to | rulebook |
| FIA Appendix J 283-8 cross-country | 2020 chapter | rulebook |
| Formula DRIFT PRO, section 2.2 | 2026 V1.1 | rulebook |
| Formula DRIFT PROSPEC, section 2.2 | 2026 V1.1 | rulebook |
| SCCA Time Trials Safety Level 3 (cage) and Level 2 (roll bar) | 2026, updated Aug 7 2026 | rulebook |
| NASA CCR 15.6 roll cage | 2024.0 (newest found) | rulebook |
| AORC (BITD / UNLTD) Car/Truck TR34 | 2026 | rulebook |
| NHRA GR 4:10 roll bar / 4:11 full-bodied cage | 2026 | partial (e.t. thresholds and the member-code illustrations were not readable) |
| Motorsport Australia Schedule J (Type 3) | 2026 | rulebook |
| Motorsport UK NCR Ch. 7 App. 3 ROPS | 2026 | partial |
| ARA Rally Technical Rules | 2023 + Bulletin 2024-8, sizes via the Frog Racing summary | partial |

Not built in (no verified text): NASA Rally Sport GRR 3.7, CARS/CRC, FFSA, OMAE, SCCA GCR 9.4.

What is checked, each against the pack's own numbers and with its reference:

* **Materials and sizes**: allowed material families (seamless / DOM / ERW / 4130 / T45 / Docol R8),
  no alloy-mild mixing where required, tube OD x wall per member class and vehicle weight
  (weight tables, AORC "one size smaller" secondary tubes, NASA's next-class rule when a hoop
  has too many bends, NHRA mild vs chromoly walls, FIA imperial equivalents).
* **Bends**: CLR >= k x OD from the die radius; mandrel / ovality as shop checks.
* **Required members** by structure option (FIA 253-1/2/3, FD, SCCA, NASA, AORC, MA Type 3),
  year-gated items (FIA backstay diagonal from 2020, roof reinforcement from 2005), weight-gated
  items (AORC > 6,000 lb), per-side door bar counts.
* **Geometry**: main hoop tilt and planarity, front pillar lean, uprights, backstay angle from
  vertical / included angle / attachment below the hoop top / distance to the upper bend,
  diagonal end distances (FIA 100 mm, FD 6 in, NASA 12 in) and span (SCCA 50 % / 75 %), bend
  counts and totals (FD / NASA 4 bends, 180 +/- 10 deg), straight members, door bar height vs the
  door aperture, door bar angle, verticals, junction distances, windscreen pillar bend and ends,
  mounting point count, cage extent vs the axles, same-OD rules.
* **Occupant envelope**: helmet spheres, clearance to tubes (AORC 3 in, FIA 283 80 mm forward of
  the seat back), hoop top above the helmet (SCCA, NHRA, MA), helmet below the hoop-top line,
  hoop behind the helmet (NHRA 6 in), harness bar height and shoulder angle (NASA 20 deg).
* **Mounting plates** from the plate spec you enter (thickness, area, sides, bolts, grade, backing).
* **Gussets** from the modelled gussets (thickness, leg 2-4 x D, AORC 3 x 3 x 0.125 in).
* **Checklist** items the model can't show (welding, padding, inspection holes, plating, fluid
  lines, door aperture A/B/C/E): tick them in the dialog once verified.

Output: verdict **MEETS / INCOMPLETE / NOT COMPLIANT**, compliance % (PASS over all scored
items), and a TubeFab safety score (70 points from the weighted mandatory checks, 30 for
reinforcement beyond the minimum - TubeFab's own measure, not a sanctioning-body rating).
In Fusion: helmet spheres and clearance shells, dashed orange **ghost bars** for missing
members, failing tubes in red, and an HTML report palette.  On export: `*_rulebook_check.pdf`,
`.txt`, `.json`, and the same pages at the end of the shop packet.  All lengths in inches and mm.

Roles are guessed from geometry in the vehicle frame (up / forward / driver side, set in the
dialog) and marked *auto*; set them with **Tag Members** before trusting a result.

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

* The rulebook check measures the model against published numbers. It is not a structural analysis, a homologation or a sanctioning-body certification; the scrutineer has the final word and rulebooks change every season.
* The CLR, clamp length and wall values in the default dies are generic starting points (`verified: false`). Measure your tooling.

## License and disclaimers

TubeFab is open source under the **MIT License** (see `LICENSE`), © 2026 Arc Industries Welding.
You may use, change and share it, including commercially. Keep the copyright notice.

**It is a design aid, not a certification.** Roll cages are safety equipment.
* The structural check is a screening and sizing tool. It is not an approved homologation calculation and not a crash simulation.
* The rulebook check compares the model with the rulebook numbers. The scrutineer or technical inspector has the final word.
* Always build to the current official rulebook, use qualified welding, and have the cage inspected.
* The software comes with no warranty (see `LICENSE`).

TubeFab is not affiliated with or endorsed by Autodesk, the FIA, Formula DRIFT, SCCA, NASA, NHRA, AORC, Motorsport Australia, Motorsport UK, the American Rally Association or any other body named here. Their names are used only to identify the rulebook a check refers to. Rule packs hold numbers and section references, not rulebook text. Get the rulebook from its publisher.

The Windows download includes the Python embeddable runtime from python.org, under the PSF License (`app/python/LICENSE.txt`).

Contributions are welcome: see `CONTRIBUTING.md`. Report security problems privately: see `SECURITY.md`.

