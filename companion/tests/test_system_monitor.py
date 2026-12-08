import os
import unittest

from companion.jarvis_companion.system_monitor import (
    calculate_cpu_percent,
    get_system_status,
)


class CpuUsageTests(unittest.TestCase):
    def test_calculates_busy_cpu_percentage(self):
        previous = (100, 200, 100)
        current = (150, 300, 150)

        self.assertEqual(calculate_cpu_percent(previous, current), 66.7)

    def test_rejects_non_increasing_cpu_sample(self):
        with self.assertRaisesRegex(ValueError, "invalid CPU time sample"):
            calculate_cpu_percent((100, 100, 100), (100, 100, 100))

    def test_rejects_idle_delta_larger_than_total(self):
        with self.assertRaisesRegex(ValueError, "invalid CPU time sample"):
            calculate_cpu_percent((0, 100, 100), (300, 150, 150))

    @unittest.skipUnless(os.name == "nt", "Windows system metrics require Windows.")
    def test_reads_real_windows_metric_capabilities(self):
        status = get_system_status()

        self.assertGreaterEqual(status["cpu_percent"], 0)
        self.assertLessEqual(status["cpu_percent"], 100)
        self.assertGreater(status["memory"]["total_bytes"], 0)
        self.assertIn("available", status["battery"])
        self.assertFalse(status["gpu"]["available"])
        self.assertFalse(status["temperature"]["available"])


if __name__ == "__main__":
    unittest.main()
