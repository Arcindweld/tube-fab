#!/bin/bash
# Removes the TubeFab add-in from Fusion. Your die library is kept.
"$(cd "$(dirname "$0")" && pwd)/Install TubeFab for Fusion.command" --uninstall
