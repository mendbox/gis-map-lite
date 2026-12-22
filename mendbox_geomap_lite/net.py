# SPDX-License-Identifier: GPL-3.0-or-later
"""urlopen that also trusts the certifi bundle Blender ships: some Windows PCs have too few root certificates in their store."""
import ssl
import urllib.request

_context = None


def urlopen(req, timeout):
    global _context
    if _context is None:
        _context = ssl.create_default_context()
        try:
            import certifi
            _context.load_verify_locations(certifi.where())
        except (ImportError, OSError):
            pass
    return urllib.request.urlopen(req, timeout=timeout, context=_context)
