import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import timing


class RunTiming(unittest.TestCase):
    def marks(self, total, summarise=78):
        start = 1000.0
        return dict(job_start=start, collector_start=start + 2, collector_end=start + 15,
                    summarise_start=start + 20, summarise_end=start + 20 + summarise,
                    publish_start=start + 20 + summarise, publish_end=start + total), start + total

    def run_report(self, marks, now):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            summary = Path(d) / 'summary.md'
            with redirect_stdout(out):
                rows, total = timing.report(marks, now, str(summary))
            return out.getvalue(), summary.read_text(), rows, total

    def test_reports_each_part_and_the_total(self):
        marks, now = self.marks(120)
        text, summary, rows, total = self.run_report(marks, now)
        self.assertIn('collector 0m 13s', text)
        self.assertIn('summarise 1m 18s', text)
        self.assertIn('model download not run', text)
        self.assertIn('total 2m 00s', text)
        self.assertIn('| summarise | 1m 18s |', summary)
        self.assertIn('| **total** | 2m 00s |', summary)
        self.assertNotIn('::warning::', text)

    def test_warns_only_when_the_total_passes_eight_minutes(self):
        marks, now = self.marks(8 * 60)
        self.assertNotIn('::warning::', self.run_report(marks, now)[0])
        marks, now = self.marks(8 * 60 + 1)
        text, summary, _, _ = self.run_report(marks, now)
        self.assertIn('::warning::Update run took 8m 01s', text)
        self.assertIn('Over 8 minutes', summary)
        marks, now = self.marks(9 * 60 + 30)
        self.assertIn('::warning::', self.run_report(marks, now)[0])

    def test_missing_marks_do_not_fail(self):
        text, summary, rows, total = self.run_report({}, 5.0)
        self.assertIsNone(total)
        self.assertIn('total not run', text)
        self.assertNotIn('::warning::', text)

    def test_marks_are_saved_and_read_back(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get('RADAR_TIMING')
            os.environ['RADAR_TIMING'] = str(Path(d) / 'marks.json')
            try:
                self.assertEqual(timing.main(['timing.py', 'mark', 'job_start']), 0)
                self.assertEqual(timing.main(['timing.py', 'mark', 'collector_start']), 0)
                marks = timing.load(timing.timing_file())
                self.assertEqual(set(marks), {'job_start', 'collector_start'})
            finally:
                if old is None:
                    os.environ.pop('RADAR_TIMING', None)
                else:
                    os.environ['RADAR_TIMING'] = old


if __name__ == '__main__':
    unittest.main()
