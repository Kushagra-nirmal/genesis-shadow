import unittest

from telemetry import get_system_snapshot


class TelemetryTests(unittest.TestCase):

    def test_system_snapshot(self):
        data = get_system_snapshot()

        self.assertIn("timestamp", data)
        self.assertIn("system", data)
        self.assertIn("cpu", data)
        self.assertIn("memory", data)
        self.assertIn("storage", data)
        self.assertIn("battery", data)

        self.assertGreaterEqual(data["cpu"]["usage_percent"], 0)
        self.assertGreater(data["memory"]["total_bytes"], 0)
        self.assertGreater(data["storage"]["total_bytes"], 0)
        self.assertGreaterEqual(data["system"]["uptime_seconds"], 0)


if __name__ == "__main__":
    unittest.main()
