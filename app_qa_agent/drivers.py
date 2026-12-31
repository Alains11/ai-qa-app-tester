"""Unified mobile/native app driver abstraction (Android, iOS, and Mock)."""

from __future__ import annotations

import json
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app_qa_agent.models import Action, ActionType, Bounds, DeviceInfo, ScreenState, UIElement

# Minimal valid 1x1 PNG bytes for offline/mock screenshots.
MINIMAL_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)

_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")


def parse_bounds(raw: str | None) -> Bounds | None:
    """Parse Android '[x1,y1][x2,y2]' bounds string."""
    if not raw:
        return None
    match = _BOUNDS_RE.search(raw)
    if not match:
        return None
    return Bounds(
        left=int(match.group(1)),
        top=int(match.group(2)),
        right=int(match.group(3)),
        bottom=int(match.group(4)),
    )


def parse_android_xml_hierarchy(xml_text: str) -> list[UIElement]:
    """Parse UIAutomator XML hierarchy into normalized UIElement objects."""
    elements: list[UIElement] = []
    if not xml_text.strip():
        return elements
    root = ET.fromstring(xml_text)
    for idx, node in enumerate(root.iter("node")):
        attrs = node.attrib
        cls_name = attrs.get("class", "android.view.View")
        elements.append(
            UIElement(
                element_id=attrs.get("resource-id") or f"node_{idx}",
                class_name=cls_name,
                text=attrs.get("text", ""),
                content_desc=attrs.get("content-desc", ""),
                resource_id=attrs.get("resource-id", ""),
                clickable=attrs.get("clickable", "false").lower() == "true",
                enabled=attrs.get("enabled", "true").lower() == "true",
                editable="edittext" in cls_name.lower()
                or attrs.get("editable", "false").lower() == "true",
                focusable=attrs.get("focusable", "false").lower() == "true",
                bounds=parse_bounds(attrs.get("bounds")),
            )
        )
    return elements


def parse_ios_hierarchy(raw: str) -> list[UIElement]:
    """Parse iOS XCUITest page source (XML or JSON) into normalized UIElement objects."""
    stripped = raw.strip()
    if not stripped:
        return []
    elements: list[UIElement] = []

    if stripped.startswith("{") or stripped.startswith("["):
        data = json.loads(stripped)

        def _walk_json(node: dict[str, Any], idx_counter: list[int]) -> None:
            idx = idx_counter[0]
            idx_counter[0] += 1
            cls_name = str(node.get("type", "XCUIElementTypeOther"))
            rect = node.get("rect")
            bounds = None
            if isinstance(rect, dict):
                x = int(rect.get("x", 0))
                y = int(rect.get("y", 0))
                w = int(rect.get("width", 0))
                h = int(rect.get("height", 0))
                bounds = Bounds(x, y, x + w, y + h)
            name = str(node.get("name", "") or "")
            label = str(node.get("label", "") or "")
            value = str(node.get("value", "") or "")
            elements.append(
                UIElement(
                    element_id=name or f"ios_{idx}",
                    class_name=cls_name,
                    text=value or label,
                    content_desc=label or name,
                    resource_id=name,
                    clickable=cls_name.endswith(("Button", "Cell", "Link", "Switch", "Tab")),
                    enabled=bool(node.get("enabled", True)),
                    editable="TextField" in cls_name,
                    focusable=bool(node.get("enabled", True)),
                    bounds=bounds,
                )
            )
            for child in node.get("children", []):
                if isinstance(child, dict):
                    _walk_json(child, idx_counter)

        roots = data if isinstance(data, list) else [data]
        counter = [0]
        for root_node in roots:
            if isinstance(root_node, dict):
                _walk_json(root_node, counter)
        return elements

    root = ET.fromstring(stripped)
    for idx, node in enumerate(root.iter()):
        if not node.tag.startswith("XCUIElementType"):
            continue
        attrs = node.attrib
        x = int(float(attrs.get("x", 0)))
        y = int(float(attrs.get("y", 0)))
        w = int(float(attrs.get("width", 0)))
        h = int(float(attrs.get("height", 0)))
        bounds = Bounds(x, y, x + w, y + h) if (w > 0 or h > 0) else None
        name = attrs.get("name", "")
        label = attrs.get("label", "")
        value = attrs.get("value", "")
        elements.append(
            UIElement(
                element_id=name or f"ios_{idx}",
                class_name=node.tag,
                text=value or label,
                content_desc=label or name,
                resource_id=name,
                clickable=node.tag.endswith(("Button", "Cell", "Link", "Switch", "Tab")),
                enabled=attrs.get("enabled", "true").lower() == "true",
                editable="TextField" in node.tag,
                focusable=attrs.get("accessible", "true").lower() == "true",
                bounds=bounds,
            )
        )
    return elements


class AppDriver(ABC):
    """Unified interface for Android, iOS, and simulated mobile app drivers."""

    @abstractmethod
    def launch_app(self, app_id: str) -> ScreenState:
        """Launch the target app bundle/package and return its initial screen."""

    @abstractmethod
    def get_screen_state(self) -> ScreenState:
        """Capture current UI hierarchy, logs, orientation, and screenshot."""

    @abstractmethod
    def perform_action(self, action: Action) -> ScreenState:
        """Execute an action on the device and return the resulting screen state."""

    @abstractmethod
    def get_logs(self) -> list[str]:
        """Fetch recent application/system log lines."""

    @abstractmethod
    def get_screenshot(self) -> bytes:
        """Capture a PNG screenshot as raw bytes."""

    @abstractmethod
    def get_device_info(self) -> DeviceInfo:
        """Return device and OS metadata for reporting."""

    @abstractmethod
    def close(self) -> None:
        """Release any driver resources or sessions."""


CommandRunner = Callable[[list[str]], str]


def _default_subprocess_runner(cmd: list[str]) -> str:
    completed = subprocess.run(cmd, check=True, capture_output=True, text=True)
    return completed.stdout


class AndroidDriver(AppDriver):
    """Android driver backed by ADB (with optional UIAutomator2 acceleration)."""

    def __init__(
        self,
        app_id: str,
        device_id: str | None = None,
        adb_path: str = "adb",
        command_runner: CommandRunner | None = None,
    ) -> None:
        self.app_id = app_id
        self.device_id = device_id
        self.adb_path = adb_path
        self._run = command_runner or _default_subprocess_runner
        self._orientation = "portrait"
        self._last_elements: list[UIElement] = []

    def _adb_cmd(self, *args: str) -> list[str]:
        cmd = [self.adb_path]
        if self.device_id:
            cmd.extend(["-s", self.device_id])
        cmd.extend(args)
        return cmd

    def launch_app(self, app_id: str) -> ScreenState:
        self.app_id = app_id
        start = time.perf_counter()
        self._run(
            self._adb_cmd(
                "shell",
                "monkey",
                "-p",
                app_id,
                "-c",
                "android.intent.category.LAUNCHER",
                "1",
            )
        )
        state = self.get_screen_state()
        state.transition_latency_ms = (time.perf_counter() - start) * 1000.0
        return state

    def get_screen_state(self) -> ScreenState:
        xml_raw = self._dump_hierarchy()
        elements = parse_android_xml_hierarchy(xml_raw)
        self._last_elements = elements
        activity = self._current_activity()
        return ScreenState(
            screen_name=activity,
            hierarchy_raw=xml_raw,
            hierarchy_format="xml",
            elements=elements,
            screenshot_bytes=self.get_screenshot(),
            logs=self.get_logs(),
            orientation=self._orientation,
        )

    def perform_action(self, action: Action) -> ScreenState:
        start = time.perf_counter()
        if action.action_type == ActionType.TAP:
            target = self._resolve_element(action.target_id, action.target_label)
            if target and target.bounds:
                x, y = target.bounds.center
                self._run(self._adb_cmd("shell", "input", "tap", str(x), str(y)))
        elif action.action_type == ActionType.INPUT:
            target = self._resolve_element(action.target_id, action.target_label)
            if target and target.bounds:
                x, y = target.bounds.center
                self._run(self._adb_cmd("shell", "input", "tap", str(x), str(y)))
            if action.value:
                escaped = action.value.replace(" ", "%s")
                self._run(self._adb_cmd("shell", "input", "text", escaped))
        elif action.action_type == ActionType.SWIPE:
            coords = self._swipe_coords(action.direction or "up")
            self._run(self._adb_cmd("shell", "input", "swipe", *[str(c) for c in coords], "300"))
        elif action.action_type == ActionType.BACK:
            self._run(self._adb_cmd("shell", "input", "keyevent", "4"))
        elif action.action_type == ActionType.ROTATE:
            self._orientation = "landscape" if self._orientation == "portrait" else "portrait"
            rotation = "1" if self._orientation == "landscape" else "0"
            self._run(
                self._adb_cmd("shell", "settings", "put", "system", "accelerometer_rotation", "0")
            )
            self._run(
                self._adb_cmd("shell", "settings", "put", "system", "user_rotation", rotation)
            )
        elif action.action_type == ActionType.WAIT:
            time.sleep(0.5)

        state = self.get_screen_state()
        state.transition_latency_ms = (time.perf_counter() - start) * 1000.0
        return state

    def get_logs(self) -> list[str]:
        try:
            output = self._run(self._adb_cmd("logcat", "-d", "-t", "100"))
            return [line for line in output.splitlines() if line.strip()]
        except Exception:
            return []

    def get_screenshot(self) -> bytes:
        try:
            cmd = self._adb_cmd("exec-out", "screencap", "-p")
            completed = subprocess.run(cmd, check=True, capture_output=True)
            return completed.stdout
        except Exception:
            return b""

    def get_device_info(self) -> DeviceInfo:
        os_version = "unknown"
        model = "unknown"
        try:
            os_version = self._run(
                self._adb_cmd("shell", "getprop", "ro.build.version.release")
            ).strip()
            model = self._run(self._adb_cmd("shell", "getprop", "ro.product.model")).strip()
        except Exception:
            pass
        return DeviceInfo(
            platform="android",
            device_id=self.device_id or "default-android",
            os_version=os_version,
            model=model,
            app_id=self.app_id,
            driver_name="AndroidDriver(ADB)",
            orientation=self._orientation,
        )

    def close(self) -> None:
        return None

    def _dump_hierarchy(self) -> str:
        self._run(self._adb_cmd("shell", "uiautomator", "dump", "/sdcard/window_dump.xml"))
        return self._run(self._adb_cmd("shell", "cat", "/sdcard/window_dump.xml"))

    def _current_activity(self) -> str:
        try:
            out = self._run(self._adb_cmd("shell", "dumpsys", "activity", "activities"))
            match = re.search(r"mResumedActivity:.*?\s([\w.]+/[\w.$]+)", out)
            if match:
                return match.group(1)
        except Exception:
            pass
        return "unknown_activity"

    def _resolve_element(self, target_id: str | None, target_label: str | None) -> UIElement | None:
        for el in self._last_elements:
            if target_id and el.element_id == target_id:
                return el
        if target_label:
            needle = target_label.lower()
            for el in self._last_elements:
                if needle in el.label.lower():
                    return el
        return None

    @staticmethod
    def _swipe_coords(direction: str) -> tuple[int, int, int, int]:
        direction = direction.lower()
        if direction == "down":
            return (540, 500, 540, 1500)
        if direction == "left":
            return (900, 960, 180, 960)
        if direction == "right":
            return (180, 960, 900, 960)
        return (540, 1500, 540, 500)


class IOSDriver(AppDriver):
    """iOS driver backed by Appium / XCUITest."""

    def __init__(
        self,
        app_id: str,
        device_id: str | None = None,
        appium_url: str = "http://127.0.0.1:4723",
        session: Any | None = None,
    ) -> None:
        self.app_id = app_id
        self.device_id = device_id or "iPhone Simulator"
        self.appium_url = appium_url
        self._session = session
        self._orientation = "portrait"
        self._last_elements: list[UIElement] = []

    def _ensure_session(self) -> Any:
        if self._session is not None:
            return self._session
        try:
            from appium import webdriver  # type: ignore[import-not-found]
            from appium.options.ios import XCUITestOptions  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "Appium-Python-Client is required for IOSDriver. "
                "Install with: pip install 'ai-qa-app-tester[ios]'"
            ) from exc

        options = XCUITestOptions()
        options.bundle_id = self.app_id
        options.device_name = self.device_id
        self._session = webdriver.Remote(self.appium_url, options=options)
        return self._session

    def launch_app(self, app_id: str) -> ScreenState:
        self.app_id = app_id
        start = time.perf_counter()
        session = self._ensure_session()
        session.activate_app(app_id)
        state = self.get_screen_state()
        state.transition_latency_ms = (time.perf_counter() - start) * 1000.0
        return state

    def get_screen_state(self) -> ScreenState:
        session = self._ensure_session()
        source = session.page_source
        elements = parse_ios_hierarchy(source)
        self._last_elements = elements
        screen_name = f"ios:{self.app_id}"
        return ScreenState(
            screen_name=screen_name,
            hierarchy_raw=source,
            hierarchy_format="json" if source.strip().startswith(("{", "[")) else "xml",
            elements=elements,
            screenshot_bytes=self.get_screenshot(),
            logs=self.get_logs(),
            orientation=self._orientation,
        )

    def perform_action(self, action: Action) -> ScreenState:
        start = time.perf_counter()
        session = self._ensure_session()
        if action.action_type == ActionType.TAP and action.target_id:
            session.find_element("accessibility id", action.target_id).click()
        elif action.action_type == ActionType.INPUT and action.target_id:
            el = session.find_element("accessibility id", action.target_id)
            el.clear()
            el.send_keys(action.value or "")
        elif action.action_type == ActionType.BACK:
            session.back()
        elif action.action_type == ActionType.ROTATE:
            self._orientation = "landscape" if self._orientation == "portrait" else "portrait"
            session.orientation = self._orientation.upper()
        elif action.action_type == ActionType.WAIT:
            time.sleep(0.5)

        state = self.get_screen_state()
        state.transition_latency_ms = (time.perf_counter() - start) * 1000.0
        return state

    def get_logs(self) -> list[str]:
        try:
            session = self._ensure_session()
            entries = session.get_log("syslog")
            return [str(entry.get("message", entry)) for entry in entries[-100:]]
        except Exception:
            return []

    def get_screenshot(self) -> bytes:
        try:
            session = self._ensure_session()
            return session.get_screenshot_as_png()
        except Exception:
            return b""

    def get_device_info(self) -> DeviceInfo:
        return DeviceInfo(
            platform="ios",
            device_id=self.device_id,
            os_version="iOS (Appium)",
            model=self.device_id,
            app_id=self.app_id,
            driver_name="IOSDriver(Appium/XCUITest)",
            orientation=self._orientation,
        )

    def close(self) -> None:
        if self._session is not None:
            try:
                self._session.quit()
            except Exception:
                pass
            self._session = None


@dataclass
class MockScreen:
    """Simulated screen definition for deterministic CI and offline testing."""

    name: str
    xml: str
    latency_ms: float = 120.0
    logs: list[str] = field(default_factory=list)
    transitions: dict[str, str] = field(default_factory=dict)


def _default_mock_screens() -> dict[str, MockScreen]:
    return {
        "login": MockScreen(
            name="login",
            latency_ms=180.0,
            xml="""<hierarchy rotation="0">
  <node index="0" class="android.widget.EditText" resource-id="com.example.demo:id/email" text="" content-desc="Email input" clickable="true" enabled="true" bounds="[80,320][1000,460]" />
  <node index="1" class="android.widget.EditText" resource-id="com.example.demo:id/password" text="" content-desc="Password input" clickable="true" enabled="true" bounds="[80,500][1000,640]" />
  <node index="2" class="android.widget.Button" resource-id="com.example.demo:id/login_btn" text="Sign In" content-desc="Sign In" clickable="true" enabled="true" bounds="[80,700][1000,820]" />
  <node index="3" class="android.widget.ImageButton" resource-id="com.example.demo:id/help_icon" text="" content-desc="" clickable="true" enabled="true" bounds="[980,80][1012,112]" />
</hierarchy>""",
            transitions={
                "com.example.demo:id/login_btn": "home",
                "com.example.demo:id/help_icon": "help",
            },
        ),
        "home": MockScreen(
            name="home",
            latency_ms=2350.0,  # Intentionally slow to demonstrate latency check
            xml="""<hierarchy rotation="0">
  <node index="0" class="android.widget.TextView" resource-id="com.example.demo:id/welcome" text="Welcome back" content-desc="Welcome banner" clickable="false" enabled="true" bounds="[60,180][800,260]" />
  <node index="1" class="android.widget.Button" resource-id="com.example.demo:id/search_btn" text="Search" content-desc="Search" clickable="true" enabled="true" bounds="[60,300][500,420]" />
  <node index="2" class="android.widget.Button" resource-id="com.example.demo:id/settings_btn" text="Settings" content-desc="Settings" clickable="true" enabled="true" bounds="[540,300][1000,420]" />
  <node index="3" class="android.widget.Button" resource-id="com.example.demo:id/delete_account_btn" text="Delete Account" content-desc="Delete Account" clickable="true" enabled="true" bounds="[60,900][1000,1020]" />
</hierarchy>""",
            transitions={
                "com.example.demo:id/search_btn": "empty_state",
                "com.example.demo:id/settings_btn": "settings",
                "com.example.demo:id/delete_account_btn": "account_deleted",
            },
        ),
        "empty_state": MockScreen(
            name="empty_state",
            latency_ms=140.0,
            xml="""<hierarchy rotation="0">
  <node index="0" class="android.widget.TextView" resource-id="com.example.demo:id/empty_msg" text="No results found" content-desc="Empty state message" clickable="false" enabled="true" bounds="[120,600][960,700]" />
  <node index="1" class="android.widget.Button" resource-id="com.example.demo:id/retry_btn" text="Retry" content-desc="Retry search" clickable="true" enabled="true" bounds="[300,760][780,880]" />
</hierarchy>""",
            transitions={"com.example.demo:id/retry_btn": "home"},
        ),
        "settings": MockScreen(
            name="settings",
            latency_ms=210.0,
            logs=[
                "E/AndroidRuntime: FATAL EXCEPTION: main - NullPointerException in SettingsFragment"
            ],
            xml="""<hierarchy rotation="0">
  <node index="0" class="android.widget.TextView" resource-id="com.example.demo:id/settings_title" text="Settings" content-desc="Settings title" clickable="false" enabled="true" bounds="[60,180][800,260]" />
  <node index="1" class="android.widget.Button" resource-id="com.example.demo:id/purchase_btn" text="Buy Now Pro Plan" content-desc="Purchase Pro Plan" clickable="true" enabled="true" bounds="[60,400][1000,520]" />
</hierarchy>""",
            transitions={"com.example.demo:id/purchase_btn": "home"},
        ),
        "help": MockScreen(
            name="help",
            latency_ms=90.0,
            xml="""<hierarchy rotation="0">
  <node index="0" class="android.widget.TextView" resource-id="com.example.demo:id/help_text" text="Need help signing in?" content-desc="Help text" clickable="false" enabled="true" bounds="[80,260][980,360]" />
</hierarchy>""",
        ),
        "account_deleted": MockScreen(
            name="account_deleted",
            latency_ms=50.0,
            xml="""<hierarchy rotation="0">
  <node index="0" class="android.widget.TextView" resource-id="com.example.demo:id/deleted" text="Account permanently deleted" clickable="false" enabled="true" bounds="[80,400][980,500]" />
</hierarchy>""",
        ),
    }


class MockAppDriver(AppDriver):
    """Deterministic simulator driver for offline development and CI testing."""

    def __init__(
        self,
        app_id: str = "com.example.demo",
        platform: str = "mock",
        screens: dict[str, MockScreen] | None = None,
        initial_screen: str = "login",
    ) -> None:
        self.app_id = app_id
        self.platform = platform
        self.screens = screens if screens is not None else _default_mock_screens()
        self.initial_screen = initial_screen
        self._current_screen = initial_screen
        self._history: list[str] = []
        self._orientation = "portrait"
        self._inputs: dict[str, str] = {}
        self.executed_actions: list[Action] = []

    def launch_app(self, app_id: str) -> ScreenState:
        self.app_id = app_id
        self._current_screen = self.initial_screen
        self._history = []
        self.executed_actions = []
        return self.get_screen_state()

    def get_screen_state(self) -> ScreenState:
        screen = self.screens[self._current_screen]
        elements = parse_android_xml_hierarchy(screen.xml)
        return ScreenState(
            screen_name=screen.name,
            hierarchy_raw=screen.xml,
            hierarchy_format="xml",
            elements=elements,
            transition_latency_ms=screen.latency_ms,
            screenshot_bytes=MINIMAL_PNG_BYTES,
            logs=list(screen.logs),
            orientation=self._orientation,
        )

    def perform_action(self, action: Action) -> ScreenState:
        self.executed_actions.append(action)
        screen = self.screens[self._current_screen]

        if action.action_type == ActionType.INPUT and action.target_id:
            self._inputs[action.target_id] = action.value or ""
        elif action.action_type == ActionType.TAP and action.target_id:
            next_screen = screen.transitions.get(action.target_id)
            if next_screen and next_screen in self.screens:
                self._history.append(self._current_screen)
                self._current_screen = next_screen
        elif action.action_type == ActionType.BACK and self._history:
            self._current_screen = self._history.pop()
        elif action.action_type == ActionType.ROTATE:
            self._orientation = "landscape" if self._orientation == "portrait" else "portrait"

        return self.get_screen_state()

    def get_logs(self) -> list[str]:
        return list(self.screens[self._current_screen].logs)

    def get_screenshot(self) -> bytes:
        return MINIMAL_PNG_BYTES

    def get_device_info(self) -> DeviceInfo:
        return DeviceInfo(
            platform=self.platform,
            device_id="mock-simulator-01",
            os_version="SimOS 1.0",
            model="Deterministic Simulator",
            app_id=self.app_id,
            driver_name="MockAppDriver",
            orientation=self._orientation,
        )

    def close(self) -> None:
        return None


def create_driver(
    platform: str,
    app_id: str,
    device_id: str | None = None,
    appium_url: str = "http://127.0.0.1:4723",
    use_mock: bool = False,
) -> AppDriver:
    """Factory returning the appropriate driver for android, ios, or mock."""
    normalized = platform.lower().strip()
    if use_mock or normalized == "mock":
        return MockAppDriver(app_id=app_id, platform=normalized)
    if normalized == "android":
        return AndroidDriver(app_id=app_id, device_id=device_id)
    if normalized == "ios":
        return IOSDriver(app_id=app_id, device_id=device_id, appium_url=appium_url)
    raise ValueError(f"Unsupported platform '{platform}'. Choose from: android, ios, mock.")
