"""The compact, scrollable desktop island, drawn with Qt's native painter."""
from __future__ import annotations

import calendar
from dataclasses import replace
from datetime import date, datetime, timedelta
import math
import os
import time

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QApplication, QDateTimeEdit, QDialog, QInputDialog, QLabel, QLineEdit, QMenu, QPushButton, QVBoxLayout, QWidget

from nova.ui import state
from nova.ui.models import Dashboard, MediaItem, Hardware, Weather, CalendarItem, weather_label
from nova.ui.layout import RIBBON_WIDTH, RIBBON_HEIGHT, ribbon_geometry
from nova.ui.theme import SHADOW, VIOLET, MAUVE, DUSTY, ALMOND, ORB_COLORS, MENU_STYLE, APP_STYLE, apply_theme, themed_artwork

INK = ALMOND
MUTED = ALMOND
MINT = ALMOND
PAGES = ("Music", "Calendar", "Weather", "Hardware")
COMPACT_SIZE = 64
PHASES = {"starting": "Waking up", "listening": "Listening", "recording": "Listening",
          "transcribing": "Understanding", "thinking": "Thinking", "speaking": "Speaking",
          "sleeping": "Waiting for you", "stopping": "Signing off", "error": "Needs attention"}


def load_fonts():
    # The offscreen Qt backend doesn't enumerate Windows fonts automatically.
    from pathlib import Path
    directory = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts"
    for name in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf", "segoeuil.ttf"):
        path = directory / name
        if path.is_file():
            QFontDatabase.addApplicationFont(str(path))


def color(value, alpha=None):
    result = QColor(value)
    if alpha is not None:
        result.setAlpha(alpha)
    return result


def text(painter, value, x, y, size=12, tint=INK, weight=QFont.Weight.Normal, width=None, align="left"):
    font = QFont("Segoe UI", -1, weight)
    font.setPixelSize(size)
    painter.setFont(font)
    painter.setPen(color(tint))
    value = str(value)
    metrics = QFontMetrics(font)
    if width is not None:
        value = metrics.elidedText(value, Qt.TextElideMode.ElideRight, int(width))
    if align == "right":
        x -= metrics.horizontalAdvance(value)
    elif align == "center":
        x -= metrics.horizontalAdvance(value) / 2
    painter.drawText(QPointF(x, y), value)


def rounded(painter, rect, fill, radius=14, border=None):
    painter.setPen(QPen(color(border), 1) if border else Qt.PenStyle.NoPen)
    painter.setBrush(color(fill))
    painter.drawRoundedRect(rect, radius, radius)


def icon(painter, name, rect, tint=INK):
    painter.save()
    painter.translate(rect.center())
    scale = rect.width() / 20
    painter.scale(scale, scale)
    painter.setPen(QPen(color(tint), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    if name in ("next", "previous"):
        direction = 1 if name == "next" else -1
        painter.scale(direction, 1)
        painter.setBrush(color(tint))
        path.moveTo(-5, -6); path.lineTo(3, 0); path.lineTo(-5, 6); path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPointF(6, -6), QPointF(6, 6))
    elif name == "play":
        painter.setBrush(color(tint))
        path.moveTo(-3, -7); path.lineTo(7, 0); path.lineTo(-3, 7); path.closeSubpath()
        painter.drawPath(path)
    elif name == "pause":
        painter.setBrush(color(tint)); painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(-5, -6, 3, 12), 1, 1)
        painter.drawRoundedRect(QRectF(2, -6, 3, 12), 1, 1)
    elif name == "music":
        painter.drawLine(QPointF(-3, 4), QPointF(-3, -5)); painter.drawLine(QPointF(-3, -5), QPointF(6, -7))
        painter.drawLine(QPointF(6, -7), QPointF(6, 2)); painter.drawEllipse(QRectF(-8, 2, 5, 4)); painter.drawEllipse(QRectF(1, 0, 5, 4))
    elif name == "calendar":
        painter.drawRoundedRect(QRectF(-7, -6, 14, 13), 2, 2)
        painter.drawLine(QPointF(-7, -2), QPointF(7, -2))
        painter.drawLine(QPointF(-3, -8), QPointF(-3, -4)); painter.drawLine(QPointF(3, -8), QPointF(3, -4))
        for x in (-3, 2):
            painter.drawPoint(QPointF(x, 2)); painter.drawPoint(QPointF(x, 5))
    elif name == "weather":
        painter.drawEllipse(QRectF(-4, -4, 8, 8))
        for index in range(8):
            angle = index * math.pi / 4
            painter.drawLine(QPointF(math.cos(angle)*6, math.sin(angle)*6), QPointF(math.cos(angle)*8, math.sin(angle)*8))
    elif name == "system":
        painter.drawRoundedRect(QRectF(-5, -5, 10, 10), 1, 1)
        painter.drawRect(QRectF(-2, -2, 4, 4))
        for pos in (-3, 3):
            painter.drawLine(QPointF(pos, -8), QPointF(pos, -5)); painter.drawLine(QPointF(pos, 5), QPointF(pos, 8))
            painter.drawLine(QPointF(-8, pos), QPointF(-5, pos)); painter.drawLine(QPointF(5, pos), QPointF(8, pos))
    elif name in ("left", "right", "down"):
        if name == "right": painter.rotate(180)
        if name == "down": painter.rotate(-90)
        path.moveTo(2, -4); path.lineTo(-2, 0); path.lineTo(2, 4); painter.drawPath(path)
    elif name == "more":
        painter.setBrush(color(tint)); painter.setPen(Qt.PenStyle.NoPen)
        for x in (-5, 0, 5): painter.drawEllipse(QPointF(x, 0), 1, 1)
    elif name == "location":
        painter.drawEllipse(QRectF(-5, -5, 10, 10)); painter.drawEllipse(QRectF(-1, -1, 2, 2))
        for angle in range(4):
            theta = angle * math.pi / 2
            painter.drawLine(QPointF(math.cos(theta)*6, math.sin(theta)*6), QPointF(math.cos(theta)*9, math.sin(theta)*9))
    elif name == "plus":
        painter.drawLine(QPointF(-5, 0), QPointF(5, 0)); painter.drawLine(QPointF(0, -5), QPointF(0, 5))
    painter.restore()


class Island(QWidget):
    location_requested = Signal()
    quit_requested = Signal()

    def __init__(self, services=None, preview=False):
        super().__init__()
        load_fonts()
        self.services = services
        self.preview = preview
        self.dashboard = Dashboard()
        self.page = 0
        self.expanded = False
        self.pinned = False
        self.month_offset = 0
        self.selected_day = date.today()
        self._hits = []
        self._art_key = None
        self._art = QImage()
        self._level = 0.0
        self._phase = 0.0
        self._last_tick = time.monotonic()
        self._menu_open = False
        self._assistant_override = None
        self._layout_scale = 1.0
        self.setWindowTitle("Nova Island")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.resize(COMPACT_SIZE, COMPACT_SIZE)
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(220)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self._resize_step)
        self.collapse_timer = QTimer(self)
        self.collapse_timer.setSingleShot(True)
        self.collapse_timer.setInterval(600)
        self.collapse_timer.timeout.connect(self._auto_collapse)
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._place()

    def _place(self):
        screen = self.screen() or QApplication.primaryScreen()
        area = screen.availableGeometry()
        ribbon = ribbon_geometry(screen.geometry(), area, screen.devicePixelRatio())
        self.move(area.x() + (area.width() - self.width()) // 2, ribbon.y())

    def _expanded_size(self):
        if self.preview:
            return QSize(RIBBON_WIDTH,RIBBON_HEIGHT)
        screen = self.screen() or QApplication.primaryScreen()
        return ribbon_geometry(screen.geometry(), screen.availableGeometry(), screen.devicePixelRatio()).size()

    def _resize_step(self, size):
        self.resize(size)
        self._place()

    def set_expanded(self, expanded, animate=True):
        self.expanded = expanded
        target = self._expanded_size() if expanded else QSize(COMPACT_SIZE, COMPACT_SIZE)
        self.animation.stop()
        if animate and not self.preview:
            self.animation.setStartValue(self.size()); self.animation.setEndValue(target); self.animation.start()
        else:
            self._resize_step(target)
        self.update()

    def set_page(self, page):
        self.page = page % len(PAGES)
        self.set_expanded(True)

    def update_dashboard(self, dashboard):
        self.dashboard = dashboard
        self.update()

    def _tick(self):
        now = time.monotonic()
        view = self._assistant_override or state.snapshot()
        if view.power_action and not self.expanded:
            self.set_expanded(True)
        desired = min(1, view.level * 6)
        self._level += (desired - self._level) * (.45 if desired > self._level else .16)
        self._phase += min(.1, now - self._last_tick) * (1.8 if view.phase == "speaking" else .6)
        self._last_tick = now
        self.timer.setInterval(33 if self.expanded or view.phase in {"speaking", "thinking"} else 80)
        self.update()

    def enterEvent(self, event):
        self.collapse_timer.stop()
        self.set_expanded(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        if not self.pinned and not self._menu_open:
            self.collapse_timer.start()
        super().leaveEvent(event)

    def _auto_collapse(self):
        if not self.pinned and not self._menu_open and not self.underMouse() and not state.snapshot().power_action:
            self.set_expanded(False)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:
            self.set_page(self.page + (1 if delta < 0 else -1))
        event.accept()

    def mouseMoveEvent(self, event):
        position = event.position() / self._layout_scale
        hover = next((item for item in reversed(self._hits) if item[0].contains(position)), None)
        self.setCursor(Qt.CursorShape.PointingHandCursor if hover else Qt.CursorShape.ArrowCursor)
        self.setToolTip(hover[2] if hover else "Scroll for calendar, weather, and hardware. Click the sphere to pin open.")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.context_menu(); return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        position = event.position() / self._layout_scale
        for rect, action, tooltip in reversed(self._hits):
            if rect.contains(position):
                action(); event.accept(); return

    def mouseDoubleClickEvent(self, event):
        if self.page == 1 and self.expanded:
            self.add_event()

    def closeEvent(self, event):
        event.accept()
        self.hide()

    def _toggle_pin(self):
        self.pinned = not self.pinned
        self.set_expanded(self.pinned or not self.expanded)

    def context_menu(self):
        self._menu_open = True
        menu = QMenu(self)
        menu.setStyleSheet(MENU_STYLE)
        pin = menu.addAction("Keep expanded")
        pin.setCheckable(True); pin.setChecked(self.pinned)
        pin.triggered.connect(lambda checked: (setattr(self, "pinned", checked), self.set_expanded(checked)))
        menu.addAction("Use device location", self.location_requested.emit)
        menu.addAction("Choose weather city…", self.choose_city)
        menu.addSeparator()
        menu.addAction("Hide island", self.hide)
        menu.addAction("Quit Nova", self.quit_requested.emit)
        menu.exec(self.mapToGlobal(self.rect().bottomRight()))
        self._menu_open = False
        self.collapse_timer.start()

    def choose_city(self):
        # An independent, focusable dialog cannot inherit the orb's no-focus flags.
        dialog = QInputDialog()
        dialog.setWindowTitle("Weather location")
        dialog.setLabelText("City (or use device location from Nova's menu):")
        dialog.setTextValue(self.services.city if self.services and isinstance(self.services.city,str) else "")
        if self._exec_dialog(dialog) == QDialog.DialogCode.Accepted:
            city = dialog.textValue().strip()
            if city and self.services:
                self.services.request_weather(city=city)

    def _exec_dialog(self, dialog):
        visible, menu_open = self.isVisible(), self._menu_open
        self._menu_open = True
        self.collapse_timer.stop()
        self.animation.stop()
        dialog.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint
                              | Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowCloseButtonHint)
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setStyleSheet(APP_STYLE)
        dialog.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,False)
        dialog.setMinimumWidth(360)
        dialog.adjustSize()
        area = self.screen().availableGeometry()
        dialog.move(area.center().x()-dialog.width()//2, area.center().y()-dialog.height()//2)
        self.hide()
        focus = QTimer(dialog)
        focus.setSingleShot(True)
        def activate():
            dialog.raise_()
            dialog.activateWindow()
            editor=dialog.findChild(QLineEdit)
            if editor:
                editor.setFocus(Qt.FocusReason.OtherFocusReason)
        focus.timeout.connect(activate)
        focus.start(0)
        try:
            return dialog.exec()
        finally:
            focus.stop()
            dialog.hide()
            self._menu_open = menu_open
            if visible and not state.stopping():
                self.show()
                if not self.pinned:
                    self.collapse_timer.start()

    def add_event(self):
        if self.services is None:
            return
        dialog = QDialog()
        dialog.setWindowTitle("Add calendar event")
        dialog.setStyleSheet(APP_STYLE)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("What is coming up?"))
        title = QLineEdit(); title.setPlaceholderText("Event title"); layout.addWidget(title)
        when = QDateTimeEdit(datetime.combine(self.selected_day, datetime.now().time()).replace(second=0, microsecond=0))
        when.setCalendarPopup(True); layout.addWidget(when)
        button = QPushButton("Add event"); button.clicked.connect(dialog.accept); layout.addWidget(button)
        if self._exec_dialog(dialog) == QDialog.DialogCode.Accepted and title.text().strip():
            self.services.add_event(when.dateTime().toPython(), title.text())

    def source_menu(self):
        if not self.dashboard.media:
            return
        self._menu_open = True
        menu = QMenu(self)
        menu.setStyleSheet(MENU_STYLE)
        for item in self.dashboard.media:
            action = menu.addAction(f"{item.app}  ·  {item.title[:38]}")
            action.setCheckable(True); action.setChecked(item.id == self.dashboard.selected)
            if self.services:
                action.triggered.connect(lambda checked=False, token=item.id: self.services.select(token))
        menu.exec(self.mapToGlobal(self.rect().center()))
        self._menu_open = False

    def _button(self, painter, rect, action, label="", glyph=None, enabled=True, accent=False, tooltip=""):
        rounded(painter, rect, ALMOND if accent and enabled else VIOLET, min(14, rect.height()/2))
        tint = SHADOW if accent and enabled else INK if enabled else MAUVE
        if glyph:
            icon(painter, glyph, QRectF(rect.center().x()-10, rect.center().y()-10, 20, 20), tint)
        if label:
            text(painter, label, rect.center().x(), rect.center().y()+4, 11, tint, QFont.Weight.Medium, align="center")
        if enabled:
            self._hits.append((rect, action, tooltip or label))

    def _orb(self, painter, cx, cy, radius, phase):
        motion = self._level if phase == "speaking" else .07 if phase == "thinking" else .025
        cx += math.sin(self._phase*1.3) * motion * 3
        cy += math.cos(self._phase*1.7) * motion * 2
        glow = QRadialGradient(QPointF(cx, cy), radius + 14)
        glow.setColorAt(0, color(ALMOND, 110)); glow.setColorAt(.6, color(DUSTY, 50)); glow.setColorAt(1, color(MAUVE, 0))
        painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(glow)
        painter.drawEllipse(QPointF(cx, cy), radius+14, radius+14)
        shape = QPainterPath()
        for index in range(97):
            angle = index * math.tau / 96
            ripple = math.sin(angle*3 + self._phase*2) + .55*math.sin(angle*7-self._phase*3)
            size = radius * (1 + ripple*(.012 + motion*.055))
            point = QPointF(cx+math.cos(angle)*size, cy+math.sin(angle)*size)
            shape.moveTo(point) if index == 0 else shape.lineTo(point)
        shape.closeSubpath()
        gradient = QRadialGradient(QPointF(cx-radius*.4, cy-radius*.45), radius*1.8)
        for position, tint in ORB_COLORS:
            gradient.setColorAt(position, color(tint))
        painter.setBrush(gradient); painter.setPen(QPen(color(ALMOND,160),.8)); painter.drawPath(shape)
        painter.save(); painter.setClipPath(shape); painter.setBrush(Qt.BrushStyle.NoBrush)
        for index in range(6):
            y = cy-radius*.75 + index*radius*.3
            wave = math.sin(self._phase*2+index)*motion*radius*.4
            path = QPainterPath(QPointF(cx-radius, y))
            path.cubicTo(QPointF(cx-radius*.4,y-radius*.3+wave), QPointF(cx+radius*.4,y+radius*.35-wave), QPointF(cx+radius,y))
            painter.setPen(QPen(color(ALMOND, 70), .65)); painter.drawPath(path)
        painter.restore()
        if phase == "thinking":
            painter.setBrush(Qt.BrushStyle.NoBrush); painter.setPen(QPen(color(MINT,140),1.3))
            painter.drawArc(QRectF(cx-radius-5,cy-radius-5,2*radius+10,2*radius+10),int(self._phase*140)*16,80*16)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._hits = []
        assistant = self._assistant_override or state.snapshot()
        if self.width() == COMPACT_SIZE and self.height() == COMPACT_SIZE:
            self._layout_scale = 1.0
            # Only the glowing sphere is visible at rest, with no square or label.
            self._orb(painter, COMPACT_SIZE/2, COMPACT_SIZE/2, 22, assistant.phase)
            self._hits.append((QRectF(7,7,50,50),self._toggle_pin,"Pin Nova open"))
            return
        self._layout_scale = self.height() / RIBBON_HEIGHT
        painter.scale(self._layout_scale,self._layout_scale)
        self._canvas_width = self.width()/self._layout_scale
        width = self._canvas_width
        body = QRectF(6, 6, width-12, RIBBON_HEIGHT-12)
        for spread in (5, 3, 1):
            painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(color(SHADOW,10+spread))
            painter.drawRoundedRect(body.adjusted(-spread, -spread*.3, spread, spread), 28+spread, 28+spread)
        gradient = QLinearGradient(body.topLeft(), body.bottomRight())
        gradient.setColorAt(0, color(SHADOW)); gradient.setColorAt(1,color(SHADOW))
        painter.setBrush(gradient); painter.setPen(QPen(color(MAUVE),1)); painter.drawRoundedRect(body,27,27)
        self._orb(painter,44,43,23,assistant.phase)
        self._hits.append((QRectF(14,10,60,61),self._toggle_pin,"Pin or collapse Nova"))
        if width < 700:
            return
        title = assistant.power_action.title() if assistant.power_phase == "confirmation" else "nova"
        text(painter,title,80,40,20,INK,QFont.Weight.DemiBold)
        label = PHASES.get(assistant.phase,"Ready")
        if assistant.power_action:
            if assistant.power_phase == "confirmation":
                label = f"Code {assistant.power_code}"
            elif assistant.power_phase == "executing":
                label = f"{assistant.power_action.title()} now"
            else:
                remaining = max(0, math.ceil(assistant.power_deadline-time.monotonic()))
                label = f"{assistant.power_action.title()} {remaining//60}:{remaining%60:02d}"
        model = assistant.model.split(":")[-1].upper() if assistant.model else "LOCAL"
        text(painter,label,81,59,12,MUTED,width=106)
        text(painter,model,168,111,12,MINT,QFont.Weight.Medium,align="right")
        text(painter,datetime.now().strftime("%I:%M").lstrip("0"),25,111,13,INK,QFont.Weight.Medium)
        if assistant.power_action:
            from nova.utils.power import controller as power
            self._button(painter,QRectF(80,75,108,27),power.cancel,"Cancel power",enabled=assistant.power_phase!="executing")
        else:
            icon(painter,"more",QRectF(155,73,20,20),MUTED)
            self._hits.append((QRectF(148,67,35,29),self.context_menu,"Island settings"))
        painter.setPen(QPen(color(MAUVE),1))
        painter.drawLine(QPointF(199,22),QPointF(199,116))
        (self._music,self._calendar,self._weather,self._hardware)[self.page](painter)
        self._navigation(painter)

    def _navigation(self, painter):
        y = 17
        for index, label in enumerate(PAGES):
            rect = QRectF(217+index*96,y,92,25)
            if index == self.page:
                rounded(painter,rect,ALMOND,10)
            icon(painter,("music","calendar","weather","system")[index],QRectF(rect.x()+8,y+6,13,13),SHADOW if index==self.page else ALMOND)
            text(painter,label,rect.x()+27,y+17,12,SHADOW if index==self.page else ALMOND,QFont.Weight.Medium)
            self._hits.append((rect,lambda value=index:self.set_page(value),"Scroll to change pages"))

    def _music(self, painter):
        item = self.dashboard.current_media
        width = self._canvas_width
        source = item.app if item else "Players"
        count = len(self.dashboard.media)
        rect = QRectF(width-208,17,182,25)
        rounded(painter,rect,VIOLET,11)
        text(painter,f"{source} · {count}",rect.x()+12,34,12,INK,width=146)
        icon(painter,"down",QRectF(width-45,25,11,11),MUTED)
        self._hits.append((rect,self.source_menu,"Choose a player"))
        art = QRectF(219,55,65,65)
        rounded(painter,art,VIOLET,15)
        key = (item.id,item.title,item.artwork) if item else None
        if key != self._art_key:
            self._art_key = key
            self._art = themed_artwork(QImage.fromData(item.artwork)) if item and item.artwork else QImage()
        if not self._art.isNull():
            painter.save(); clip=QPainterPath(); clip.addRoundedRect(art,15,15); painter.setClipPath(clip)
            painter.drawImage(art,self._art); painter.restore()
        else:
            icon(painter,"music",QRectF(237,73,29,29),MINT)
        title_width = width-510
        text(painter,item.title if item else "A little room for music",302,75,19,INK,QFont.Weight.DemiBold,width=title_width)
        text(painter,item.artist if item else "Start a player to see it here",303,95,14,MUTED,width=title_width)
        if not item:
            text(painter,self.dashboard.media_error or "Windows media players appear automatically",303,115,10,MUTED,width=width-340)
            return
        position = item.position + (time.monotonic()-item.sampled if item.playing else 0)
        position = min(item.duration,max(0,position)) if item.duration else 0
        progress = position/item.duration if item.duration else 0
        rounded(painter,QRectF(303,105,title_width,3),MAUVE,1.5)
        if progress:
            rounded(painter,QRectF(303,105,title_width*progress,3),MINT,1.5)
        stamp = lambda seconds:f"{int(seconds)//60}:{int(seconds)%60:02d}"
        text(painter,stamp(position),303,123,12,MUTED)
        text(painter,stamp(item.duration),303+title_width,123,12,MUTED,align="right")
        action = lambda name: self.services.send_command(name,item.id) if self.services else None
        self._button(painter,QRectF(width-182,67,36,34),lambda:action("previous"),glyph="previous",enabled=item.can_previous,tooltip="Previous track")
        self._button(painter,QRectF(width-137,61,46,46),lambda:action("play_pause"),glyph="pause" if item.playing else "play",enabled=item.can_toggle,accent=True,tooltip="Play / pause selected player")
        self._button(painter,QRectF(width-82,67,36,34),lambda:action("next"),glyph="next",enabled=item.can_next,tooltip="Next track")
        if self.dashboard.notice:
            text(painter,self.dashboard.notice,width-26,123,12,MINT,width=182,align="right")
            self._hits.append((QRectF(width-210,111,185,20),lambda:None,self.dashboard.notice))

    def _calendar(self, painter):
        now = date.today()
        month_index = now.year*12+now.month-1+self.month_offset
        year, month = month_index//12,month_index%12+1
        width=self._canvas_width
        text(painter,f"{calendar.month_name[month]} {year}",220,68,17,INK,QFont.Weight.DemiBold)
        self._button(painter,QRectF(width-380,50,29,25),lambda:self._shift_month(-1),glyph="left",tooltip="Previous month")
        self._button(painter,QRectF(width-342,50,29,25),lambda:self._shift_month(1),glyph="right",tooltip="Next month")
        for index, label in enumerate(("M","T","W","T","F","S","S")):
            text(painter,label,width-265+index*35,30,12,MUTED,align="center")
        days = calendar.Calendar(0).monthdatescalendar(year,month)
        event_days = {item.when.date() for item in self.dashboard.events}
        for row, week in enumerate(days):
            for column, day in enumerate(week):
                x,y=width-265+column*35,49+row*14
                if day == self.selected_day:
                    rounded(painter,QRectF(x-13,y-11,27,14),ALMOND,4)
                elif day == now:
                    rounded(painter,QRectF(x-13,y-11,27,14),MAUVE,4)
                tint = SHADOW if day==self.selected_day else ALMOND if day.month==month else DUSTY
                text(painter,day.day,x,y,12,tint,QFont.Weight.DemiBold if day==now else QFont.Weight.Normal,align="center")
                if day in event_days:
                    painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(color(DUSTY));painter.drawEllipse(QPointF(x+11,y-4),1.2,1.2)
                self._hits.append((QRectF(x-15,y-11,30,14),lambda value=day:self._select_day(value),"Select date; double-click to add an event"))
        text(painter,self.selected_day.strftime("%a, %d %b"),470,68,13,MUTED,width=180)
        events = [item for item in self.dashboard.events if item.when.date()==self.selected_day]
        if events:
            for index,item in enumerate(events[:2]):
                text(painter,f"{item.when:%H:%M}  {item.title}",220,92+index*23,14,INK,width=width-690)
            if len(events)>2:
                text(painter,f"+{len(events)-2} more",width-342,120,12,MUTED,align="right")
        else:
            text(painter,"Nothing scheduled · a little room to breathe",220,96,14,MUTED,width=width-690)
        self._button(painter,QRectF(width-435,85,122,29),self.add_event,label="Add event",tooltip="Add local calendar event")

    def _shift_month(self, delta):
        self.month_offset += delta
        today=date.today()
        index=today.year*12+today.month-1+self.month_offset
        year,month=index//12,index%12+1
        self.selected_day=date(year,month,min(self.selected_day.day,calendar.monthrange(year,month)[1]))
        self.update()

    def _select_day(self, day):
        self.selected_day=day
        today=date.today()
        self.month_offset=(day.year-today.year)*12+day.month-today.month
        self.update()

    def _weather(self, painter):
        weather = self.dashboard.weather
        width=self._canvas_width
        location=QRectF(width-281,17,175,25)
        icon(painter,"location",QRectF(location.x(),23,13,13),MINT)
        text(painter,weather.location,location.x()+21,34,12,MUTED,width=148)
        self._hits.append((location,self.location_requested.emit,weather.error or "Refresh device location"))
        self._button(painter,QRectF(width-94,17,68,25),self.choose_city,label="Set city")
        text(painter,"Open-Meteo",221,125,10,MUTED)
        def credits():
            import webbrowser
            webbrowser.open("https://open-meteo.com/")
        self._hits.append((QRectF(215,113,82,17),credits,"Weather by Open-Meteo · CC BY 4.0"))
        if not weather.available:
            icon(painter,"weather",QRectF(221,59,45,45),MINT)
            text(painter,"Weather, wherever you are",286,76,16,INK,QFont.Weight.Medium,width=width-530)
            text(painter,weather.error,286,101,13,MUTED,width=width-530)
            self._button(painter,QRectF(width-218,72,191,31),self.location_requested.emit,label="Use device location",accent=True)
            return
        self._weather_art(painter,weather.code,249,80)
        text(painter,f"{weather.temperature:.0f}°",301,101,49,INK,QFont.Weight.Light)
        text(painter,weather_label(weather.code),406,77,17,INK,QFont.Weight.Medium,width=width-835)
        text(painter,f"High {weather.high:.0f}°   Low {weather.low:.0f}°",406,101,14,MUTED)
        card_width=(width-670)/3
        for index,(label,value) in enumerate((("FEELS LIKE",f"{weather.feels:.0f}°"),("HUMIDITY",f"{weather.humidity:.0f}%"),("WIND",f"{weather.wind:.0f} km/h"))):
            x=643+index*(card_width+4)
            rounded(painter,QRectF(x,57,card_width-4,60),VIOLET,12)
            text(painter,label,x+12,76,12,MUTED,QFont.Weight.Medium)
            text(painter,value,x+12,104,22,INK,QFont.Weight.Medium,width=card_width-20)

    def _weather_art(self,painter,code,cx,cy):
        painter.save()
        painter.translate(cx,cy)
        painter.scale(.62,.62)
        cx=cy=0
        gradient=QRadialGradient(QPointF(cx,cy),49);gradient.setColorAt(0,color(ALMOND,65));gradient.setColorAt(1,color(ALMOND,0))
        painter.setBrush(gradient);painter.setPen(Qt.PenStyle.NoPen);painter.drawEllipse(QPointF(cx,cy),49,49)
        icon(painter,"weather",QRectF(cx-30,cy-30,60,60),ALMOND)
        if code>=2:
            cloud=QPainterPath(QPointF(cx-29,cy+28));cloud.cubicTo(cx-55,cy+28,cx-54,cy+2,cx-34,cy+4)
            cloud.cubicTo(cx-34,cy-19,cx+1,cy-23,cx+6,cy+1);cloud.cubicTo(cx+28,cy-4,cx+32,cy+28,cx+12,cy+28);cloud.closeSubpath()
            painter.setPen(QPen(color(ALMOND),1));painter.setBrush(color(MAUVE));painter.drawPath(cloud)
        painter.restore()

    def _hardware(self,painter):
        hardware=self.dashboard.hardware
        width=self._canvas_width
        temp=f"GPU {hardware.gpu_temp:.0f}°C" if hardware.gpu_temp is not None else "Live system stats"
        text(painter,temp,width-27,34,13,MINT,align="right")
        ready=hardware.ram_total>0
        fmt=lambda rate:f"{rate/1024**2:.1f} MB/s" if rate>=1024**2 else f"{rate/1024:.0f} KB/s"
        percent=lambda value:f"{value:.0f}%" if value is not None else "—"
        vram=100*hardware.vram_used/hardware.vram_total if hardware.vram_total else None
        cards=[("CPU",percent(hardware.cpu if ready else None),"Processor load",hardware.cpu if ready else None),
               ("RAM",percent(hardware.ram if ready else None),f"{hardware.ram_used:.1f} / {hardware.ram_total:.0f} GB",hardware.ram),
               ("GPU",percent(hardware.gpu),f"{hardware.gpu_temp:.0f}°C" if hardware.gpu_temp is not None else "Graphics load",hardware.gpu),
               ("VRAM",percent(vram),f"{hardware.vram_used:.1f} / {hardware.vram_total:.0f} GB" if hardware.vram_total else "Not reported",vram),
               ("DISK",percent(hardware.disk),f"R {fmt(hardware.disk_read)}",hardware.disk),
               ("NET DOWN",fmt(hardware.download),"Download",None),
               ("NET UP",fmt(hardware.upload),"Upload",None)]
        gap=8
        card_width=(width-247-6*gap)/7
        for index,(label,value,detail,bar) in enumerate(cards):
            x=219+index*(card_width+gap)
            rounded(painter,QRectF(x,53,card_width,72),VIOLET,12)
            text(painter,label,x+10,70,12,MUTED,QFont.Weight.DemiBold)
            text(painter,value,x+10,97,24 if index<5 else 19,INK,QFont.Weight.Medium,width=card_width-18)
            text(painter,detail,x+10,114,12 if index!=4 else 10,MUTED,width=card_width-18)
            if index==4:
                text(painter,f"W {fmt(hardware.disk_write)}",x+10,124,10,MUTED,width=card_width-18)
            elif bar is not None:
                rounded(painter,QRectF(x+10,120,card_width-20,2),MAUVE,1)
                if bar>0:
                    rounded(painter,QRectF(x+10,120,(card_width-20)*min(100,bar)/100,2),MINT,1)


def preview(path, page=0, collapsed=False):
    """Render a deterministic fixture without microphones, network, or media actions."""
    app=QApplication.instance() or QApplication([])
    apply_theme(app)
    island=Island(preview=True)
    now=time.monotonic()
    island.dashboard=Dashboard(media=(MediaItem("brave","Brave","Everything In Its Right Place","Radiohead · Kid A",True,74,251,now,b"",True,True,True),
        MediaItem("spotify","Spotify","A second player","",False)),selected="brave",
        hardware=Hardware(cpu=24,ram=43,ram_used=13.8,ram_total=32,gpu=18,vram_used=5.6,vram_total=16,gpu_temp=47,disk=61,download=1_420_000,upload=82_000),
        weather=Weather(True,"Your location",24,25,61,12,2,27,19,time.time(),""),
        events=(CalendarItem(datetime.now().replace(hour=18,minute=30),"An evening walk"),))
    island._assistant_override=state.AssistantView("speaking","qwen3:8b","Here with you",.12)
    island._level=.55;island._phase=1.5;island.page=page
    island.set_expanded(not collapsed,animate=False)
    island.show();app.processEvents();island.timer.stop()
    island.grab().save(str(path))
    island.close()


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--preview",required=True)
    parser.add_argument("--page",type=int,choices=range(4),default=0)
    parser.add_argument("--collapsed",action="store_true")
    args=parser.parse_args()
    preview(args.preview,args.page,args.collapsed)
