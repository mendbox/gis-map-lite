# SPDX-License-Identifier: GPL-3.0-or-later
"""Mendbox GIS Map: real-world city blocks in Blender (OpenStreetMap buildings + open terrain)."""
try:
    import bpy  # noqa: F401
    _HAS_BPY = True
except ImportError:
    _HAS_BPY = False

if _HAS_BPY:
    from . import operator

    def register():
        operator.register()

    def unregister():
        operator.unregister()
