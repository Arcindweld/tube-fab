# FrameFab 0.1

A Fusion add-in for frames in square, rectangular and round tube, pipe, angle, channel, wide flange and flat bar.
It shares its stock, PDF and unit code with TubeFab (`tools/sync_shared.py`) and installs on its own.

**Status:** the engine is tested against hand calculations. The Fusion side has **not been run in Fusion yet**.
Run **Self-Test** in a new, empty design first: it builds a 15-member table and compares every body with the
calculated volume.

## Install

1. Unzip the download and keep the `FrameFab` folder somewhere permanent.
2. In Fusion: Utilities > Add-Ins > Scripts and Add-Ins, press +, and pick the `FrameFab` folder.
3. Select FrameFab and press Run. The FRAMEFAB panel appears on the Design > Solid tab.

## Commands

| Command | What it does |
|---|---|
| New Frame | Members along sketch lines or straight edges. Corners miter or butt; ends that land on another member are trimmed to it |
| Edit Members | Change section, position, corner rule or cut priority, or delete |
| Change a Corner | Miter or butt for one corner |
| End Caps | Over the end or inside the tube |
| Update Frame | Rebuild after the sketch moves |
| Add a Size | Your own tube or bar size |
| Frame Check | Payload, point loads, side push and self-weight; stress, sag and buckling per member, with a PDF report |
| Cut List and Shop Files | Cut sheet PDF, cut list, stock plan and weld estimate CSV, cap DXF (inches and mm), one STEP per item |
| Self-Test | Build a sample in an empty design and check it |

Each member is a normal timeline: constrained section sketch, extrude, corner fillets, dimensioned cut line, plane and
split. Section sizes (`FF_...`) and lengths (`M01_L`) are user parameters. Coped ends use the host's shape as a cutting
body. Edit the frame with these commands, not in the member timelines: Update Frame rebuilds the members.

## Limits

* Tube corners are drawn with an outside radius of 2 x wall. Mills vary.
* Rolled shapes have square corners and average flange thickness. Weight uses the nominal lb/ft.
* Ends landing on angle, channel or beam stop at its outer box, not the web.
* Members that cross in the middle aren't cut. Break the line there.
* Sizes are common ones, not a supplier's stock list.

## Frame Check method

Members are beams on their sketch lines (4 elements each) with fully welded joints. Stress is axial plus bending
about both principal axes plus torsion (von Mises) against yield / safety factor. Buckling uses the elastic critical
load factor as in EN 1993-1-1 clause 5.2.1 (10 or more: fine; 3 to 10: forces amplified; under 3: fails). Yields are
typical specified minimums (A500 46 ksi, A36 36 ksi, DOM assumed 60 ksi, welded 6061-T6 15 ksi): type the mill
certificate value when you have it. Not covered: welds, local wall buckling, lateral-torsional buckling, fatigue.
Tested against cantilever, fixed-end and Euler column hand calculations.

**Next:** gussets, tab and slot, base plates, V-notch folds, weld beads in the model.
