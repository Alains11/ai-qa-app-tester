"""Unit tests for Android, iOS, and Mock app drivers and hierarchy parsers."""

from __future__ import annotations

import json
import unittest
from typing import Any

from app_qa_agent.drivers import (
    AndroidDriver,
    IOSDriver,
    MockAppDriver,
    create_driver,
    parse_android_xml_hierarchy,
    parse_bounds,
    parse_ios_hierarchy,
)
from app_qa_agent.models import Action, ActionType


class _FakeIOSSession:
    def __init__(self) -> None:
        self.activated: list[str] = []
        self.orientation = "PORTRAIT"
        self.quit_called = False
        self.page_source = json.dumps(
            {
                "type": "XCUIElementTypeApplication",
                "name": "DemoApp",
                "children": [
                    {
                        "type": "XCUIElementTypeButton",
                        "name": "login_btn",
                        "label": "Log In",
                        "enabled": True,
                        "rect": {"x": 20, "y": 100, "width": 200, "height": 50},
                    }
                ],
            }
        )

    def activate_app(self, app_id: str) -> None:
        self.activated.append(app_id)

    def find_element(self, by: str, value: str) -> Any:
        class _El:
            def click(self) -> None:
                return None

            def clear(self) -> None:
                return None

            def send_keys(self, text: str) -> None:
                return None

        return _El()

    def back(self) -> None:
        return None

    def get_log(self, log_type: str) -> list[dict[str, str]]:
        return [{"message": "iOS app launched"}]

    def get_screenshot_as_png(self) -> bytes:
        return b"png"

    def quit(self) -> None:
        self.quit_called = True


class TestDrivers(unittest.TestCase):
    def test_parse_bounds(self) -> None:
        bounds = parse_bounds("[10,20][110,70]")
        self.assertIsNotNone(bounds)
        assert bounds is not None
        self.assertEqual(bounds.width, 100)
        self.assertEqual(bounds.height, 50)
        self.assertEqual(bounds.center, (60, 45))
        self.assertIsNone(parse_bounds("invalid"))

    def test_parse_android_xml_hierarchy(self) -> None:
        xml = """<hierarchy>
          <node class="android.widget.Button" resource-id="com.a:id/ok" text="OK" content-desc="OK" clickable="true" enabled="true" bounds="[0,0][100,60]" />
        </hierarchy>"""
        elements = parse_android_xml_hierarchy(xml)
        self.assertEqual(len(elements), 1)
        self.assertEqual(elements[0].element_id, "com.a:id/ok")
        self.assertTrue(elements[0].clickable)

    def test_parse_ios_xml_hierarchy(self) -> None:
        xml = """<AppiumAUT>
          <XCUIElementTypeButton name="submit" label="Submit" enabled="true" x="10" y="20" width="120" height="48" />
        </AppiumAUT>"""
        elements = parse_ios_hierarchy(xml)
        self.assertEqual(len(elements), 1)
        self.assertEqual(elements[0].element_id, "submit")
        self.assertTrue(elements[0].clickable)
        self.assertIsNotNone(elements[0].bounds)

    def test_mock_driver_flow_back_and_rotate(self) -> None:
        driver = MockAppDriver(app_id="com.example.demo")
        initial = driver.launch_app("com.example.demo")
        self.assertEqual(initial.screen_name, "login")
        self.assertTrue(initial.screenshot_bytes.startswith(b"\x89PNG"))

        home = driver.perform_action(
            Action(
                ActionType.TAP, target_id="com.example.demo:id/login_btn", target_label="Sign In"
            )
        )
        self.assertEqual(home.screen_name, "home")

        rotated = driver.perform_action(Action(ActionType.ROTATE))
        self.assertEqual(rotated.orientation, "landscape")

        back = driver.perform_action(Action(ActionType.BACK))
        self.assertEqual(back.screen_name, "login")

    def test_android_driver_with_injected_runner(self) -> None:
        commands: list[list[str]] = []

        def fake_runner(cmd: list[str]) -> str:
            commands.append(cmd)
            if "cat" in cmd:
                return """<hierarchy><node class="android.widget.Button" resource-id="btn" text="Go" clickable="true" enabled="true" bounds="[10,10][110,90]" /></hierarchy>"""
            if "dumpsys" in cmd:
                return "mResumedActivity: ActivityRecord{abc u0 com.example.app/.MainActivity t1}"
            if "ro.build.version.release" in cmd:
                return "14\n"
            if "ro.product.model" in cmd:
                return "Pixel 8\n"
            return ""

        driver = AndroidDriver(
            app_id="com.example.app", device_id="emu-5554", command_runner=fake_runner
        )
        state = driver.launch_app("com.example.app")
        self.assertEqual(state.screen_name, "com.example.app/.MainActivity")
        self.assertEqual(len(state.elements), 1)
        driver.perform_action(Action(ActionType.TAP, target_id="btn"))
        self.assertTrue(any("tap" in c for c in commands))
        info = driver.get_device_info()
        self.assertEqual(info.os_version, "14")
        self.assertEqual(info.model, "Pixel 8")

    def test_ios_driver_with_fake_session(self) -> None:
        session = _FakeIOSSession()
        driver = IOSDriver(app_id="com.example.ios", session=session)
        state = driver.launch_app("com.example.ios")
        self.assertEqual(session.activated, ["com.example.ios"])
        self.assertEqual(state.hierarchy_format, "json")
        driver.perform_action(Action(ActionType.ROTATE))
        self.assertEqual(session.orientation, "LANDSCAPE")
        driver.close()
        self.assertTrue(session.quit_called)

    def test_create_driver_factory(self) -> None:
        self.assertIsInstance(create_driver("mock", "com.a"), MockAppDriver)
        self.assertIsInstance(create_driver("android", "com.a", use_mock=True), MockAppDriver)
        self.assertIsInstance(create_driver("android", "com.a"), AndroidDriver)
        self.assertIsInstance(create_driver("ios", "com.a"), IOSDriver)
        with self.assertRaises(ValueError):
            create_driver("windows_phone", "com.a")


if __name__ == "__main__":
    unittest.main()
