"""TubeFab - tube design, coping, bending and shop outputs for Autodesk Fusion.

Install: copy this TubeFab folder to the Fusion add-ins folder
  Windows: %APPDATA%\\Autodesk\\Autodesk Fusion 360\\API\\AddIns\\TubeFab
  macOS:   ~/Library/Application Support/Autodesk/Autodesk Fusion 360/API/AddIns/TubeFab
then Utilities > Add-Ins > Scripts and Add-Ins > TubeFab > Run.
"""
import traceback

import adsk.core

from .tubefab_fusion import commands


def run(context):
    try:
        commands.start()
    except Exception:
        adsk.core.Application.get().userInterface.messageBox(
            "TubeFab failed to start:\n" + traceback.format_exc())


def stop(context):
    try:
        commands.stop()
    except Exception:
        adsk.core.Application.get().userInterface.messageBox(
            "TubeFab failed to stop:\n" + traceback.format_exc())
