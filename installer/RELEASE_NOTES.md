## Which download do I need?

| You want | Download | How to install |
|---|---|---|
| **Windows: everything** | `TubeFab-…-Windows.zip` | Unzip, then double-click **Install TubeFab.cmd**. It installs the Fusion add-in and the standalone app (with its own Python) for your user, with no admin rights needed. It adds Start menu and desktop shortcuts, and you can remove it in Settings > Apps. To try it without installing, use **Run TubeFab (no install).cmd**. |
| **Windows: installer program** | `TubeFab-…-Windows-Setup.exe` | Double-click. It installs the same things. If Windows SmartScreen warns, click **More info > Run anyway** (the installer is not code-signed yet). |
| **Fusion add-in (Windows or Mac)** | `TubeFab-…-Fusion-AddIn.zip` | Unzip, then double-click **Install TubeFab for Fusion** (`.cmd` on Windows, `.command` on Mac). Restart Fusion. |
| **Standalone app, Mac** | `TubeFab-…-Standalone-macOS.zip` | Unzip and move **TubeFab.app** to Applications. First start: right-click > **Open** > **Open** (the app is not notarized yet). |
| **Standalone app, Windows (no installer)** | `TubeFab-…-Standalone-Windows.zip` | Unzip anywhere and run `TubeFab\TubeFab.exe`. |
| **Standalone app, Linux** | `TubeFab-…-Standalone-Linux.zip` | Unzip and run `TubeFab/TubeFab`. |
| **Standalone with your own Python** | `TubeFab-…-Standalone-Python.zip` | Needs Python 3.9+. Double-click `run_tubefab` (`.cmd` / `.command` / `.sh`). |

`SHA256SUMS.txt` lists the checksum of every file.

## What it does

* **Fusion add-in:** TUBEFAB panel on the Design > Solid tab. **Auto Cage from Scan** builds a rulebook-specific cage that clears your scan, sizes it with the FIA homologation load cases and checks it against the rulebook. It also does tube design, copes, bend sheets, 1:1 wrap templates, DXF, rotary G-code and STEP.
* **Standalone app (no Fusion):** open a scan (STL, OBJ, PLY, XYZ, PTS, CSV), choose what the car is for, slide the main hoop to the B-pillar, then press **Generate cage**. Export writes the shop packet PDF, 1:1 wraps, DXF, G-code, the rulebook report, a tube STL and a `.tubefab.json`. Open that in Fusion with **TubeFab > Import Project** for solid tubes, copes and STEP.

Everything runs on your computer. No internet connection or account is needed.

## Limits

The structural check is a screening and sizing tool. It is not an approved homologation calculation and not a crash simulation. The rulebook check measures the model against the rulebook numbers; the scrutineer or technical inspector has the final word. Build to the current rulebook.
