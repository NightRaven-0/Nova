"""Nova's five-color palette, shared by every native surface and artwork."""
from PySide6.QtGui import QColor, QFont, QImage, QPalette
from PySide6.QtCore import Qt

SHADOW = "#1a1423"
VIOLET = "#372549"
MAUVE = "#774c60"
DUSTY = "#b75d69"
ALMOND = "#eacdc2"
PALETTE = (SHADOW,VIOLET,MAUVE,DUSTY,ALMOND)
ORB_COLORS = ((0,ALMOND),(.32,ALMOND),(.60,DUSTY),(.83,MAUVE),(1,VIOLET))

MENU_STYLE = f"""QMenu {{background:{VIOLET};color:{ALMOND};border:1px solid {MAUVE};border-radius:10px;padding:7px;font-size:14px;}}
QMenu::item {{padding:8px 20px;}}
QMenu::item:selected {{background:{DUSTY};color:{SHADOW};border-radius:6px;}}
QMenu::item:disabled {{color:{MAUVE};}}
QMenu::separator {{height:1px;background:{MAUVE};margin:5px;}}
"""

APP_STYLE = MENU_STYLE + f"""
QDialog {{background:{SHADOW};color:{ALMOND};font-size:14px;}}
QLabel {{color:{ALMOND};font-size:14px;}}
QLineEdit,QDateTimeEdit,QSpinBox,QComboBox {{padding:8px;background:{VIOLET};color:{ALMOND};border:1px solid {MAUVE};border-radius:6px;selection-background-color:{DUSTY};selection-color:{SHADOW};font-size:14px;}}
QLineEdit:focus,QDateTimeEdit:focus {{border:1px solid {ALMOND};}}
QPushButton {{padding:8px 14px;background:{ALMOND};color:{SHADOW};border:1px solid {MAUVE};border-radius:7px;font-size:14px;}}
QPushButton:hover,QPushButton:pressed {{background:{DUSTY};color:{SHADOW};}}
QPushButton:disabled {{background:{MAUVE};color:{ALMOND};}}
QCalendarWidget QWidget {{background:{VIOLET};color:{ALMOND};}}
QCalendarWidget QAbstractItemView {{background:{SHADOW};color:{ALMOND};selection-background-color:{DUSTY};selection-color:{SHADOW};alternate-background-color:{VIOLET};}}
QToolTip {{background:{VIOLET};color:{ALMOND};border:1px solid {MAUVE};padding:6px;font-size:13px;}}
"""


def apply_theme(app):
    # Fusion prevents Windows accent colors from leaking into Qt's controls.
    app.setStyle("Fusion")
    palette=QPalette()
    roles={"Window":SHADOW,"WindowText":ALMOND,"Base":VIOLET,"AlternateBase":MAUVE,
           "Text":ALMOND,"Button":VIOLET,"ButtonText":ALMOND,"BrightText":ALMOND,
           "Highlight":DUSTY,"HighlightedText":SHADOW,"Link":DUSTY,"LinkVisited":MAUVE,
           "ToolTipBase":VIOLET,"ToolTipText":ALMOND,"PlaceholderText":ALMOND,
           "Light":ALMOND,"Midlight":DUSTY,"Mid":MAUVE,"Dark":SHADOW,"Shadow":SHADOW}
    for role,value in roles.items():
        palette.setColor(getattr(QPalette.ColorRole,role),QColor(value))
    app.setPalette(palette)
    font=QFont("Segoe UI");font.setPixelSize(14);app.setFont(font)
    app.setStyleSheet(APP_STYLE)


def themed_artwork(image):
    """Quantize cover art into the same five colors, without changing its source."""
    if image.isNull():
        return image
    import numpy as np
    image=image.scaled(128,128,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
    image=image.convertToFormat(QImage.Format.Format_RGBA8888)
    pixels=np.frombuffer(image.constBits(),dtype=np.uint8).reshape(image.height(),image.bytesPerLine())
    rgba=pixels[:,:image.width()*4].reshape(image.height(),image.width(),4)
    rgb=rgba[:,:,:3].astype(np.uint32)
    brightness=(rgb[:,:,0]*299+rgb[:,:,1]*587+rgb[:,:,2]*114)//1000
    lookup=np.array([QColor(value).getRgb()[:3] for value in PALETTE],dtype=np.uint8)
    output=rgba.copy()
    output[:,:,:3]=lookup[np.minimum(brightness//52,4)]
    return QImage(output.data,image.width(),image.height(),output.strides[0],QImage.Format.Format_RGBA8888).copy()
