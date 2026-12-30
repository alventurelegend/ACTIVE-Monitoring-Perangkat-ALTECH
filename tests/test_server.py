import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server import DeviceMonitor, extract_latency_ms, ping_command, summarize_ping_output


class LatencyParsingTests(unittest.TestCase):
    def test_parses_windows_and_linux_ping_output(self):
        self.assertEqual(extract_latency_ms("Reply time=12.34 ms TTL=64"), 12.34)
        self.assertEqual(extract_latency_ms("Reply time<1ms TTL=64"), 1.0)
        self.assertEqual(extract_latency_ms("64 bytes from host: time=8.5 ms"), 8.5)

    def test_returns_none_when_ping_has_no_latency(self):
        self.assertIsNone(extract_latency_ms("Request timed out."))

    def test_builds_platform_ping_commands_and_summarizes_results(self):
        with patch("server.platform.system", return_value="Windows"):
            self.assertEqual(
                ping_command("192.168.1.1"),
                ["ping", "-n", "1", "-w", "800", "192.168.1.1"],
            )
        with patch("server.platform.system", return_value="Linux"):
            self.assertEqual(
                ping_command("192.168.1.1"),
                ["ping", "-c", "1", "-W", "1", "192.168.1.1"],
            )
        self.assertEqual(
            summarize_ping_output("Reply from 192.168.1.1: time=2ms TTL=64", True),
            "Reply from 192.168.1.1: time=2ms TTL=64",
        )
        self.assertEqual(
            summarize_ping_output("Request timed out.", False),
            "Request timed out.",
        )


class DeviceMonitorTests(unittest.TestCase):
    def test_poll_interval_is_validated_persisted_and_loaded(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = Path(directory) / "devices.json"
            with patch.object(DeviceMonitor, "_start_worker"):
                monitor = DeviceMonitor(storage)
                self.assertEqual(monitor.poll_interval_seconds(), 1)
                self.assertEqual(monitor.set_poll_interval_seconds(5), 5)
                for invalid_interval in (0, 61, 1.5, True, "5"):
                    with self.assertRaises(ValueError):
                        monitor.set_poll_interval_seconds(invalid_interval)
                reloaded = DeviceMonitor(storage)

            self.assertEqual(reloaded.poll_interval_seconds(), 5)
            settings = json.loads((Path(directory) / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(settings["poll_interval_seconds"], 5)

    def test_ping_worker_waits_for_the_configured_interval(self):
        class CaptureWait:
            stopped = False
            seconds = None

            def is_set(self):
                return self.stopped

            def wait(self, seconds):
                self.seconds = seconds
                self.stopped = True
                return True

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(DeviceMonitor, "_start_worker"):
                monitor = DeviceMonitor(Path(directory) / "devices.json")
                device_id = monitor.add_device("Router", "192.168.1.1")
                monitor.set_poll_interval_seconds(3)

            stop_event = CaptureWait()
            with patch("server.platform.system", return_value="Windows"):
                with patch(
                    "server.ping_device",
                    return_value=(True, 2.0, "Reply from 192.168.1.1: time=2ms TTL=64"),
                ):
                    with patch("server.time.monotonic", side_effect=(10.0, 10.25)):
                        monitor._monitor_device(device_id, stop_event)

        self.assertEqual(stop_event.seconds, 2.75)

    def test_add_normalizes_ip_and_persists_device(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = Path(directory) / "devices.json"
            with patch.object(DeviceMonitor, "_start_worker"):
                monitor = DeviceMonitor(storage)
                monitor.add_device(" Router ", "2001:0db8::1")
                reloaded = DeviceMonitor(storage)

            device = reloaded.list_devices()[0]
            self.assertEqual(device["name"], "Router")
            self.assertEqual(device["ip"], "2001:db8::1")
            self.assertEqual(json.loads(storage.read_text(encoding="utf-8"))[0]["ip"], "2001:db8::1")

    def test_rejects_duplicate_and_invalid_ip(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(DeviceMonitor, "_start_worker"):
                monitor = DeviceMonitor(Path(directory) / "devices.json")
                monitor.add_device("Router", "192.168.1.1")
                with self.assertRaisesRegex(ValueError, "sudah terdaftar"):
                    monitor.add_device("Gateway", "192.168.1.1")
                with self.assertRaisesRegex(ValueError, "IPv4 atau IPv6"):
                    monitor.add_device("Invalid", "not-an-ip")

    def test_records_ping_results_in_one_terminal_history(self):
        class StopAfterOnePing:
            stopped = False

            def is_set(self):
                return self.stopped

            def wait(self, _seconds):
                self.stopped = True
                return True

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(DeviceMonitor, "_start_worker"):
                monitor = DeviceMonitor(Path(directory) / "devices.json")
                device_id = monitor.add_device("Router", "192.168.1.1")
            with patch("server.platform.system", return_value="Windows"):
                with patch(
                    "server.ping_device",
                    return_value=(True, 2.0, "Reply from 192.168.1.1: time=2ms TTL=64"),
                ):
                    monitor._monitor_device(device_id, StopAfterOnePing())

        entries = monitor.terminal_history()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["command"], "ping -n 1 -w 800 192.168.1.1")
        self.assertIn("time=2ms", entries[0]["result"])


if __name__ == "__main__":
    unittest.main()
