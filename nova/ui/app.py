"""Run the Qt island on the main thread and Nova's voice engine on a worker."""
from __future__ import annotations

import signal
import sys
import threading
import traceback

from PySide6.QtCore import QObject, QTimer, Signal, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QRadialGradient
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMenu, QPushButton, QSystemTrayIcon, QVBoxLayout

from nova.ui import state
from nova.ui.island import Island
from nova.ui.theme import ORB_COLORS, apply_theme
from nova.ui.services import IslandServices


class Bridge(QObject):
    dashboard = Signal(object)
    finished = Signal(object)


def tray_icon():
    image = QPixmap(64,64)
    image.fill(Qt.GlobalColor.transparent)
    painter=QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient=QRadialGradient(QPointF(22,20),48)
    for position,tint in ORB_COLORS:
        gradient.setColorAt(position,QColor(tint))
    painter.setBrush(gradient);painter.setPen(Qt.PenStyle.NoPen);painter.drawEllipse(7,7,50,50);painter.end()
    return QIcon(image)


class LocationAccess(QObject):
    """Request WinRT permission on the UI thread; never change Windows settings."""
    def __init__(self, island, services):
        super().__init__(island)
        self.island, self.services = island, services
        self.operation = None
        self.dialog = None
        self.begin_timer = QTimer(self)
        self.begin_timer.setSingleShot(True)
        self.begin_timer.timeout.connect(self._begin)
        self.poll = QTimer(self)
        self.poll.setInterval(100)
        self.poll.timeout.connect(self._poll)

    def request(self, foreground=False):
        if self.operation is not None or self.begin_timer.isActive():
            return
        if foreground:
            self.dialog = QDialog(self.island)
            self.dialog.setWindowTitle("Nova · Device location")
            self.dialog.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
            layout=QVBoxLayout(self.dialog)
            label=QLabel("Requesting Windows location access for local weather.\nAny Windows permission prompt is yours to answer.")
            layout.addWidget(label)
            cancel=QPushButton("Cancel");layout.addWidget(cancel)
            cancel.clicked.connect(self.cancel)
            self.dialog.rejected.connect(self.cancel)
            self.dialog.show();self.dialog.activateWindow()
            self.begin_timer.start(150)
        else:
            self._begin()

    def _begin(self):
        try:
            from winrt.windows.devices.geolocation import Geolocator
            self.operation=Geolocator.request_access_async()
            self.poll.start()
        except Exception:
            self._unavailable()

    def _poll(self):
        try:
            # AsyncStatus.STARTED is 0; get_results is safe only after completion.
            if int(self.operation.status)==0:
                return
            result=self.operation.get_results()
            self.operation=None;self.poll.stop()
            from winrt.windows.devices.geolocation import GeolocationAccessStatus
            if result==GeolocationAccessStatus.ALLOWED:
                self.services.request_weather(city="",permission=True)
                self._close_dialog()
            else:
                self._unavailable()
        except Exception:
            self._unavailable()

    def _close_dialog(self):
        if self.dialog:
            dialog,self.dialog=self.dialog,None
            try:
                dialog.rejected.disconnect(self.cancel)
            except (RuntimeError,TypeError):
                pass
            dialog.close()

    def cancel(self, checked=False, notify=True):
        self.begin_timer.stop()
        operation,self.operation=self.operation,None
        self.poll.stop()
        if operation is not None:
            try:
                operation.cancel()
            except Exception:
                pass
        self._close_dialog()
        if notify:
            self.services.location_unavailable("Location request cancelled")

    def _unavailable(self):
        self.operation=None;self.poll.stop();self._close_dialog()
        self.services.location_unavailable("Windows location unavailable · enable access or choose a city")


def run_with_overlay(voice_loop):
    app=QApplication.instance() or QApplication(sys.argv[:1])
    apply_theme(app)
    app.setApplicationName("Nova")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(tray_icon())
    bridge=Bridge()
    services=IslandServices(bridge.dashboard.emit)
    island=Island(services)
    bridge.dashboard.connect(island.update_dashboard)
    tray=QSystemTrayIcon(tray_icon(),app)
    tray.setToolTip("Nova · Local voice companion")
    menu=QMenu()
    menu.addAction("Show Nova",lambda:(island.show(),island.set_expanded(True)))
    menu.addAction("Hide island",island.hide)
    menu.addSeparator()
    worker_done=threading.Event()
    failure=[]

    def stop():
        state.request_stop()
        from nova.brain.gpt_llm import cancel_reply
        cancel_reply()
        if worker_done.is_set():
            tray.hide()
            app.quit()

    menu.addAction("Quit Nova",stop)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason:(island.show(),island.set_expanded(True))
                           if reason==QSystemTrayIcon.ActivationReason.Trigger else None)
    island.quit_requested.connect(stop)

    def worker():
        error=None
        try:
            voice_loop()
        except BaseException as exc:
            error=exc
            traceback.print_exc()
        finally:
            worker_done.set()
            bridge.finished.emit(error)

    def finished(error):
        if error is not None:
            failure.append(error)
            state.set_phase("error",str(error))
            tray.setToolTip("Nova · Voice unavailable; the island is still running")
            island.pinned=True
            island.set_expanded(True)
            return
        tray.hide()
        island.close()
        app.quit()

    bridge.finished.connect(finished)
    previous={}
    for signum in (signal.SIGINT,signal.SIGTERM):
        previous[signum]=signal.signal(signum,lambda *_:stop())
    # A timer gives Python regular opportunities to dispatch console signals.
    heartbeat=QTimer();heartbeat.setInterval(150);heartbeat.timeout.connect(lambda:None);heartbeat.start()
    location=LocationAccess(island,services)
    island.location_requested.connect(lambda:location.request(foreground=True))
    services.start()
    island.show()
    location_timer=QTimer(island)
    location_timer.setSingleShot(True)
    location_timer.timeout.connect(lambda:location.request() if not services.city else services.request_weather())
    location_timer.start(500)
    thread=threading.Thread(target=worker,name="nova-voice",daemon=True)
    QTimer.singleShot(0,thread.start)
    try:
        app.exec()
    finally:
        heartbeat.stop()
        location_timer.stop()
        if not worker_done.is_set():
            stop()
        services.stop()
        tray.hide()
        location.cancel(notify=False)
        for signum,handler in previous.items():
            signal.signal(signum,handler)
    if failure:
        raise failure[0]
