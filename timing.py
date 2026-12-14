"""Record how long each part of an update run takes, and warn when a run nears 10 minutes.

Used by .github/workflows/update.yml:
    python3 timing.py mark NAME    remember the time now under NAME
    python3 timing.py report       print the durations, write the step summary, warn if slow
Times are kept in the file named by RADAR_TIMING (default: the runner's temporary folder).
Standard library only, no secrets, no network.
"""
import json
import os
import sys
import time
from pathlib import Path

WARN_SECONDS = 8 * 60     # warn when the total passes 8 minutes, so a run nearing 10 is noticed
LIMIT_SECONDS = 10 * 60
# (label, start mark, end mark)
PARTS = [('collector', 'collector_start', 'collector_end'),
         ('model download', 'model_start', 'model_end'),
         ('summarise', 'summarise_start', 'summarise_end'),
         ('publish', 'publish_start', 'publish_end')]


def timing_file():
    return Path(os.environ.get('RADAR_TIMING') or Path(os.environ.get('RUNNER_TEMP', '/tmp')) / 'radar_timing.json')


def load(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def span(marks, start, end):
    if start in marks and end in marks:
        return max(0.0, marks[end] - marks[start])
    return None


def summarise(marks, now):
    """Return (rows, total). A part that did not run, or did not finish, is None."""
    rows = [(label, span(marks, a, b)) for label, a, b in PARTS]
    start = marks.get('job_start')
    total = None if start is None else max(0.0, now - start)
    return rows, total


def fmt(seconds):
    if seconds is None:
        return 'not run'
    seconds = int(round(seconds))
    return '%dm %02ds' % divmod(seconds, 60)


def report(marks, now, summary_path=None):
    rows, total = summarise(marks, now)
    lines = ['Run time: ' + ', '.join('%s %s' % (label, fmt(sec)) for label, sec in rows) + ', total ' + fmt(total)]
    out = list(lines)
    if total is not None and total > WARN_SECONDS:
        out.append('::warning::Update run took %s, over %d minutes and nearing the %d minute mark.' % (fmt(total), WARN_SECONDS // 60, LIMIT_SECONDS // 60))
    for line in out:
        print(line)
    if summary_path:
        with open(summary_path, 'a', encoding='utf8') as f:
            f.write('### Run time\n\n| Part | Duration |\n|---|---|\n')
            for label, sec in rows:
                f.write('| %s | %s |\n' % (label, fmt(sec)))
            f.write('| **total** | %s |\n' % fmt(total))
            if total is not None and total > WARN_SECONDS:
                f.write('\nOver %d minutes: nearing the %d minute mark.\n' % (WARN_SECONDS // 60, LIMIT_SECONDS // 60))
    return rows, total


def main(argv):
    path = timing_file()
    if len(argv) >= 3 and argv[1] == 'mark':
        marks = load(path)
        marks[argv[2]] = time.time()
        path.write_text(json.dumps(marks))
        return 0
    if len(argv) >= 2 and argv[1] == 'report':
        report(load(path), time.time(), os.environ.get('GITHUB_STEP_SUMMARY'))
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
