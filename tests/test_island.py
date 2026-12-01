"""Island providers and UI behavior, with no audio, location, or media side effects."""
import asyncio
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")

from nova.ui import state
from nova.ui.models import Dashboard, MediaItem, Weather, weather_label
from nova.ui.providers import CalendarProvider, MediaProvider, WeatherProvider


class StateTests(unittest.TestCase):
    def tearDown(self):
        state.reset()

    def test_pcm_levels_drive_speaking_and_clear_on_interruption(self):
        state.reset();state.set_phase("thinking");state.set_model("qwen3:8b")
        state.audio_level(.2)
        self.assertEqual(state.snapshot().phase,"speaking")
        self.assertAlmostEqual(state.snapshot().level,.2)
        state.speech_finished()
        self.assertEqual(state.snapshot().phase,"thinking")
        self.assertEqual(state.snapshot().level,0)

    def test_stop_is_shared_with_voice_capture(self):
        state.reset();self.assertFalse(state.stopping())
        state.request_stop();self.assertTrue(state.stopping())

    def test_selected_media_does_not_silently_change_target(self):
        items=(MediaItem("one","First"),MediaItem("two","Second"))
        view=Dashboard(media=items,selected="two")
        self.assertEqual(view.current_media.id,"two")


class FakeSession:
    def __init__(self,name):
        self.source_app_user_model_id=name+".exe"
        self.name=name
        self.commands=[]

    async def try_get_media_properties_async(self):
        return SimpleNamespace(title=self.name+" track",artist="Artist",album_artist="",thumbnail=None)

    def get_playback_info(self):
        return SimpleNamespace(playback_status=4,controls=SimpleNamespace(is_play_pause_toggle_enabled=True,
            is_play_enabled=True,is_pause_enabled=True,is_previous_enabled=True,is_next_enabled=True))

    def get_timeline_properties(self):
        return SimpleNamespace(position=timedelta(seconds=30),start_time=timedelta(0),end_time=timedelta(seconds=200))

    async def try_toggle_play_pause_async(self):
        self.commands.append("toggle");return True


class MediaTests(unittest.IsolatedAsyncioTestCase):
    async def test_separate_play_and_pause_work_without_a_toggle_handler(self):
        session=FakeSession("YouTube Music")
        session.playing=False
        def info():
            return SimpleNamespace(playback_status=4 if session.playing else 5,
                controls=SimpleNamespace(is_play_enabled=not session.playing,is_pause_enabled=session.playing,
                                         is_play_pause_toggle_enabled=False))
        async def play():
            session.commands.append("play");session.playing=True;return True
        async def pause():
            session.commands.append("pause");session.playing=False;return True
        session.get_playback_info=info
        session.try_play_async=play
        session.try_pause_async=pause
        provider=MediaProvider();provider.handles={"ytm":session};provider.selected="ytm"
        self.assertTrue(await provider.command("play_pause"))
        self.assertTrue(session.playing)
        self.assertTrue(await provider.command("play_pause"))
        self.assertFalse(session.playing)
        self.assertEqual(session.commands,["play","pause"])

    async def test_rejected_explicit_action_can_use_an_advertised_toggle(self):
        session=FakeSession("YouTube Music")
        async def pause():
            session.commands.append("pause");return False
        session.try_pause_async=pause
        provider=MediaProvider();provider.handles={"ytm":session}
        self.assertTrue(await provider.command("play_pause","ytm"))
        self.assertEqual(session.commands,["pause","toggle"])

    async def test_sessions_keep_stable_ids_and_only_selected_player_is_controlled(self):
        first,second=FakeSession("Brave"),FakeSession("Spotify")
        provider=MediaProvider()
        sessions=[first,second]
        provider.manager=SimpleNamespace(get_sessions=lambda:sessions,get_current_session=lambda:first)
        items,_=await provider.refresh()
        ids={item.app:item.id for item in items}
        provider.selected=ids["Spotify"]
        sessions.reverse()
        refreshed,selected=await provider.refresh()
        self.assertEqual(selected,ids["Spotify"])
        self.assertEqual({item.app:item.id for item in refreshed},ids)
        self.assertTrue(await provider.command("play_pause"))
        self.assertEqual(first.commands,[])
        self.assertEqual(second.commands,["toggle"])

    async def test_removed_session_cannot_receive_a_command(self):
        provider=MediaProvider()
        self.assertFalse(await provider.command("play_pause","closed-player"))


class CalendarWeatherTests(unittest.TestCase):
    def test_local_events_and_voice_reminders_share_calendar(self):
        with tempfile.TemporaryDirectory() as folder:
            provider=CalendarProvider();provider.path=Path(folder)/"calendar.json"
            when=datetime.now().replace(microsecond=0)+timedelta(hours=1)
            provider.add(when,"A local event")
            with patch("nova.utils.proactive.pending_reminders",return_value=[{"due":when.timestamp()+60,"text":"A voice reminder"}]):
                items=provider.refresh()
            self.assertEqual([item.title for item in items],["A local event","A voice reminder"])

    def test_weather_maps_real_api_fields_and_units(self):
        provider=WeatherProvider()
        data={"current":{"temperature_2m":22,"apparent_temperature":23,"relative_humidity_2m":60,
                         "wind_speed_10m":11,"weather_code":2},
              "daily":{"temperature_2m_max":[25],"temperature_2m_min":[16]}}
        with patch.object(provider,"_json",return_value=data) as fetch:
            weather=provider._forecast("Your location",12.34,56.78)
        self.assertTrue(weather.available)
        self.assertEqual(weather.temperature,22)
        self.assertEqual(weather.humidity,60)
        self.assertIn("latitude=12.34",fetch.call_args.args[0])
        self.assertEqual(weather_label(weather.code),"Partly cloudy")


class IslandWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app=QApplication.instance() or QApplication([])

    def tearDown(self):
        state.reset()

    def test_four_pages_expand_and_collapse_to_the_small_circle(self):
        from nova.ui.island import Island
        island=Island(preview=True)
        for page in range(4):
            island.set_page(page)
            self.assertEqual((island.width(),island.height()),(1120,138))
        island.set_expanded(False,animate=False)
        self.assertEqual((island.width(),island.height()),(64,64))
        island.close()

    def test_calendar_navigation_changes_selected_month_too(self):
        from nova.ui.island import Island
        island=Island(preview=True)
        today=datetime.now().date()
        island._shift_month(1)
        month=today.year*12+today.month
        self.assertEqual((island.selected_day.year,island.selected_day.month),(month//12,month%12+1))
        island.close()

    def test_render_contains_a_real_orb_and_transparent_corners(self):
        from nova.ui.island import preview
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"island.png"
            preview(path)
            with Image.open(path) as image:
                self.assertEqual(image.size,(1120,138))
                self.assertEqual(image.getpixel((0,0))[3],0)
                self.assertGreater(image.getpixel((43,39))[1],100)

    def test_ribbon_stays_above_physical_pixel_155_on_scaled_monitors(self):
        from PySide6.QtCore import QRect
        from nova.ui.layout import ribbon_geometry
        for origin in ((0,0),(-1920,120)):
            for dpr in (1,1.25,1.5,2):
                with self.subTest(origin=origin,dpr=dpr):
                    screen=QRect(*origin,1920,1080)
                    available=QRect(*origin,1920,1040)
                    panel=ribbon_geometry(screen,available,dpr)
                    self.assertLessEqual((panel.y()+panel.height()-screen.y())*dpr,155)
                    self.assertLessEqual(abs(panel.center().x()-available.center().x()),1)
                    self.assertAlmostEqual(panel.width()*dpr,1120,delta=1)

    def test_ribbon_fits_a_narrow_monitor_and_a_top_taskbar(self):
        from PySide6.QtCore import QRect
        from nova.ui.layout import ribbon_geometry
        panel=ribbon_geometry(QRect(0,0,800,600),QRect(0,40,800,560))
        self.assertLessEqual(panel.width(),776)
        self.assertGreaterEqual(panel.y(),40)
        self.assertLessEqual(panel.y()+panel.height(),155)

    def test_city_editor_accepts_typing_without_the_overlay_covering_it(self):
        from PySide6.QtCore import QTimer, Qt
        from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit
        from nova.ui.island import Island
        services=Mock();services.city=""
        island=Island(services,preview=True);island.show()
        observations={}
        def enter_city():
            dialog=QApplication.activeModalWidget()
            if not isinstance(dialog,QInputDialog):
                observations["error"]="City editor was not modal"
                if dialog: dialog.reject()
                return
            observations["hidden"]=not island.isVisible()
            observations["focusable"]=not bool(dialog.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
            editor=dialog.findChild(QLineEdit)
            editor.setFocus();editor.insert("Pune")
            dialog.accept()
        QTimer.singleShot(0,enter_city)
        island.choose_city()
        self.assertEqual(observations,{"hidden":True,"focusable":True})
        services.request_weather.assert_called_once_with(city="Pune")
        self.assertTrue(island.isVisible())
        island.close()

    def test_cancel_city_restores_the_ribbon_without_changing_location(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        from nova.ui.island import Island
        services=Mock();services.city=""
        island=Island(services,preview=True);island.show()
        QTimer.singleShot(0,lambda:QApplication.activeModalWidget().reject())
        island.choose_city()
        services.request_weather.assert_not_called()
        self.assertTrue(island.isVisible())
        island.close()

    def test_compact_render_has_only_a_small_circular_sphere(self):
        from nova.ui.island import preview
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"orb.png"
            preview(path,collapsed=True)
            with Image.open(path) as image:
                self.assertEqual(image.size,(64,64))
                self.assertGreater(image.getpixel((32,32))[3],200)
                for corner in ((0,0),(63,0),(0,63),(63,63)):
                    self.assertEqual(image.getpixel(corner)[3],0)

    def test_cover_art_uses_only_the_palette_and_preserves_transparency(self):
        from PySide6.QtGui import QColor, QImage
        from nova.ui.theme import PALETTE, themed_artwork
        source=QImage(64,1,QImage.Format.Format_RGBA8888)
        for x in range(64):
            source.setPixelColor(x,0,QColor(x*4,255-x*4,x*2,180))
        result=themed_artwork(source)
        colors={result.pixelColor(x,0).name() for x in range(result.width())}
        self.assertTrue(colors.issubset(set(PALETTE)))
        self.assertEqual(result.pixelColor(0,0).alpha(),180)

    def test_location_permission_is_polled_on_ui_thread_without_fetching(self):
        from nova.ui.app import LocationAccess
        from nova.ui.island import Island
        from winrt.windows.devices.geolocation import GeolocationAccessStatus
        services=Mock();island=Island(services,preview=True)
        access=LocationAccess(island,services)
        access.operation=SimpleNamespace(status=1,get_results=lambda:GeolocationAccessStatus.ALLOWED)
        access._poll()
        services.request_weather.assert_called_once_with(city="",permission=True)
        island.close()

    def test_cancel_location_does_not_continue_with_a_pending_request(self):
        from nova.ui.app import LocationAccess
        from nova.ui.island import Island
        services=Mock();island=Island(services,preview=True)
        access=LocationAccess(island,services);operation=Mock();access.operation=operation
        access.cancel()
        operation.cancel.assert_called_once()
        self.assertIsNone(access.operation)
        services.request_weather.assert_not_called()
        island.close()

    def test_cancel_before_permission_begins_prevents_the_windows_request(self):
        from nova.ui.app import LocationAccess
        from nova.ui.island import Island
        island=Island(Mock(),preview=True)
        access=LocationAccess(island,Mock())
        access.begin_timer.start(150)
        access.cancel()
        self.assertFalse(access.begin_timer.isActive())
        self.assertIsNone(access.operation)
        island.close()

    def test_gui_and_voice_worker_finish_together(self):
        from nova.ui.app import run_with_overlay
        voice=Mock()
        with patch("nova.ui.app.IslandServices") as service, patch("nova.ui.app.LocationAccess"), patch("nova.ui.app.QSystemTrayIcon"):
            run_with_overlay(voice)
        voice.assert_called_once()
        service.return_value.start.assert_called_once()
        service.return_value.stop.assert_called_once()


class VoiceLifecycleTests(unittest.TestCase):
    def test_monitor_stops_when_conversation_ends_or_fails(self):
        from nova.realtime import run_realtime
        for error in (None,RuntimeError("voice unavailable")):
            with self.subTest(error=error), patch("nova.realtime.print_banner"), patch("nova.realtime.build_phase1_processor"), \
                    patch("nova.realtime.USE_WAKE_WORD",False), patch("nova.realtime.USE_PROACTIVE",True), \
                    patch("nova.utils.proactive.ProactiveMonitor") as monitor, patch("nova.realtime._conversation",side_effect=error):
                if error:
                    with self.assertRaises(RuntimeError):
                        run_realtime()
                else:
                    run_realtime()
                monitor.return_value.stop.assert_called_once()


if __name__=="__main__":
    unittest.main()
