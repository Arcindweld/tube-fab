"""FrameFab - square, round and structural frames with cut lists for Autodesk Fusion.

Install: copy this FrameFab folder to the Fusion add-ins folder
  Windows: %APPDATA%\\Autodesk\\Autodesk Fusion 360\\API\\AddIns\\FrameFab
  macOS:   ~/Library/Application Support/Autodesk/Autodesk Fusion 360/API/AddIns/FrameFab
then Utilities > Add-Ins > Scripts and Add-Ins > FrameFab > Run.
"""
import traceback

import adsk.core

from .framefab_fusion import commands


def run(context):
    try:
        commands.start()
    except Exception:
        adsk.core.Application.get().userInterface.messageBox(
            "FrameFab failed to start:\n" + traceback.format_exc())


def stop(context):
    try:
        commands.stop()
    except Exception:
        adsk.core.Application.get().userInterface.messageBox(
            "FrameFab failed to stop:\n" + traceback.format_exc())
