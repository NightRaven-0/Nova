"""Screen geometry for a ribbon contained in the first 155 physical pixels."""
import math

from PySide6.QtCore import QRect

RIBBON_WIDTH = 1120
RIBBON_HEIGHT = 138
MAX_BOTTOM = 155
TOP_GAP = 8


def ribbon_geometry(screen, available, dpr=1.0):
    """Return logical Qt geometry, accounting for Windows display scaling."""
    dpr = max(1.0, float(dpr))
    top = max(screen.y() + math.ceil(TOP_GAP / dpr), available.y())
    bottom = screen.y() + math.floor(MAX_BOTTOM / dpr)
    width = max(1, min(round(RIBBON_WIDTH / dpr), available.width() - math.ceil(24 / dpr)))
    height = max(1, min(round(RIBBON_HEIGHT / dpr), round(width*RIBBON_HEIGHT/RIBBON_WIDTH), bottom - top))
    left = available.x() + (available.width() - width) // 2
    return QRect(left, top, width, height)
