"""Make the archived Render modules importable when these tests run explicitly.

``pytest.ini`` points the default suite at ``tests/``, so this folder is only
collected when named directly (``pytest archive/render/tests``).
"""

from __future__ import annotations

import os
import sys

_HERE = os.path.abspath(os.path.dirname(__file__))
_ARCHIVE = os.path.abspath(os.path.join(_HERE, ".."))
_ROOT = os.path.abspath(os.path.join(_ARCHIVE, "..", ".."))

for path in (_ROOT, _ARCHIVE):
    if path not in sys.path:
        sys.path.insert(0, path)
