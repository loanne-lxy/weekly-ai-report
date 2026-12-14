import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import publish_weekly


class PublishWeeklyTests(unittest.TestCase):
    def test_rollover_restores_previous_three_weeks_from_history(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            older_weeks = ["2026-W50", "2026-W51", "2026-W52", "2026-W53"]
            issue_header = '<div class="issue"><b>Weekly report</b></div>'
            stale_nav = ('<span class="hist">过往周报<span class="sep">·</span>'
                         '<a class="hist-link mono" href="../2026-W50/">2026-W50</a></span>')
            for week in older_weeks:
                report = root / "output" / week
                report.mkdir(parents=True)
                (report / "index.html").write_text(issue_header.replace("</div>", stale_nav + "</div>"), encoding="utf-8")
            old_detail = root / "output/2026-W52/detail.html"
            old_detail.write_text("Original detail", encoding="utf-8")

            baseline = root / "baseline/old/metrics.json"
            archived = root / "archive/baseline_ground_truth.json"
            runner = root / "baseline_runner.py"
            for original in (baseline, archived, runner):
                original.parent.mkdir(parents=True, exist_ok=True)
                original.write_text("local content", encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True)
            subprocess.run(["git", "add", "--all"], cwd=root, check=True)
            subprocess.run(["git", "commit", "-qm", "Publish archived weeks"], cwd=root, check=True)
            old_detail.write_text("Published correction", encoding="utf-8")
            subprocess.run(["git", "commit", "-qam", "Correct older detail without touching its homepage"], cwd=root, check=True)

            current = root / "output/2027-W01/index.html"
            current.parent.mkdir()
            current.write_text(issue_header + '<a href="events/a.html">Event</a>', encoding="utf-8")
            detail = current.parent / "events/a.html"
            detail.parent.mkdir()
            detail.write_text("Event detail", encoding="utf-8")

            with patch.object(publish_weekly, "ROOT", root):
                before = publish_weekly.tracked_paths()
                with self.assertRaises(ValueError):
                    publish_weekly.stage_week("2027-W02")
                self.assertEqual(publish_weekly.tracked_paths(), before)
                publish_weekly.stage_week("2027-W01")
                publish_weekly.stage_week("2027-W01")
                self.assertEqual(publish_weekly.tracked_paths(), [
                    "baseline_runner.py", "output/2027-W01/events/a.html", "output/2027-W01/index.html",
                ])
                subprocess.run(["git", "commit", "-qm", "Publish latest week only"], cwd=root, check=True)
                old_detail.write_text("Unpublished local edit", encoding="utf-8")
                site = root / "site"
                publish_weekly.build_pages(site)

            for original in (baseline, archived, runner):
                self.assertEqual(original.read_text(encoding="utf-8"), "local content")
            self.assertEqual(old_detail.read_text(encoding="utf-8"), "Unpublished local edit")
            self.assertTrue((root / "output/2026-W50/index.html").exists())
            self.assertNotIn("hist-link", current.read_text(encoding="utf-8"))
            self.assertFalse((site / "2026-W50").exists())
            self.assertIn("./2027-W01/", (site / "index.html").read_text(encoding="utf-8"))
            published = (site / "2027-W01/index.html").read_text(encoding="utf-8")
            for week in older_weeks[1:]:
                self.assertIn(f'../{week}/', published)
                self.assertTrue((site / week / "index.html").is_file())
                self.assertNotIn("2026-W50", (site / week / "index.html").read_text(encoding="utf-8"))
            self.assertIn('href="events/a.html"', published)
            self.assertEqual((site / "2026-W52/detail.html").read_text(encoding="utf-8"), "Published correction")
            self.assertTrue((site / "2027-W01/events/a.html").is_file())

    def test_missing_archive_fails_before_creating_public_site(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            latest = root / "output/2026-W52/index.html"
            latest.parent.mkdir(parents=True)
            latest.write_text("Latest", encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "add", "--all"], cwd=root, check=True)
            subprocess.run([
                "git", "-c", "user.email=test@example.invalid", "-c", "user.name=Test",
                "commit", "-qm", "Latest only",
            ], cwd=root, check=True)
            site = root / "site"
            with patch.object(publish_weekly, "ROOT", root):
                with self.assertRaisesRegex(ValueError, "2026-W51"):
                    publish_weekly.build_pages(site)
            self.assertFalse(site.exists())
