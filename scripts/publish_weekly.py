"""Stage one approved weekly report or build the rolling GitHub Pages archive."""
import argparse
from datetime import date, timedelta
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile


ROOT = Path(__file__).resolve().parents[1]
HISTORY_NAV = re.compile(
    r'<span class="hist">(?:[^<]|<span class="sep">[^<]*</span>'
    r'|<a class="hist-link(?: [^"]*)?"[^>]*>[^<]*</a>)*</span>'
)
ISSUE_HEADER = re.compile(r'(<div class="issue">[^<]*?(?:<b>[^<]*</b>[^<]*)?)(</div>)')


def iso_week(value):
    if not re.fullmatch(r"\d{4}-W\d{2}", value, re.ASCII):
        raise argparse.ArgumentTypeError("expected an ISO week such as 2026-W51")
    try:
        date.fromisocalendar(int(value[:4]), int(value[6:]), 1)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    return value


def tracked_paths(*pathspecs):
    output = subprocess.check_output(["git", "ls-files", "-z", "--", *pathspecs], cwd=ROOT)
    return [os.fsdecode(path) for path in output.split(b"\0") if path]


def stage_week(week):
    report = f"output/{week}"
    if not (ROOT / report / "index.html").is_file():
        raise ValueError(f"report homepage is missing: {report}/index.html")

    remove = [path for path in tracked_paths("output/", "baseline/", ":(glob)archive/baseline_*")
              if not path.startswith(report + "/")]
    remove_args = ["git", "--literal-pathspecs", "rm", "--cached", "-q",
                   "--pathspec-from-file=-", "--pathspec-file-nul"]
    path_input = b"".join(os.fsencode(path) + b"\0" for path in remove)
    if remove:
        subprocess.run([*remove_args, "--dry-run"], cwd=ROOT, input=path_input, check=True)

    subprocess.run(["git", "add", "-f", "--", report], cwd=ROOT, check=True)
    if remove:
        subprocess.run(remove_args, cwd=ROOT, input=path_input, check=True)
    print(f"Staged {report}; stopped tracking {len(remove)} local files.")


def previous_weeks(week):
    monday = date.fromisocalendar(int(week[:4]), int(week[6:]), 1)
    weeks = [(monday - timedelta(weeks=offset)).isocalendar() for offset in range(1, 4)]
    return [f"{week.year:04d}-W{week.week:02d}" for week in weeks]


def archived_revision(report):
    history = subprocess.check_output(
        ["git", "log", "--first-parent", "--format=%H", "HEAD", "--", str(report)],
        cwd=ROOT, text=True,
    )
    for revision in history.splitlines():
        exists = subprocess.run(
            ["git", "cat-file", "-e", f"{revision}:{report.as_posix()}/index.html"],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if exists.returncode == 0:
            return revision
    raise ValueError(f"no archived report for {report}; the Pages build needs the published Git history")


def restore_report(revision, report, destination):
    payload = subprocess.check_output(
        ["git", "archive", "--format=tar", revision, "--", str(report)], cwd=ROOT,
    )
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as archive:
        for member in archive:
            if member.isdir():
                continue
            path = Path(member.name)
            if not member.isfile() or report not in path.parents or ".." in path.parts:
                raise ValueError(f"invalid archived report file: {member.name}")
            target = destination / path.relative_to("output")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)


def copy_tracked_report(report, tracked, destination):
    for path in tracked:
        if report not in path.parents:
            continue
        source = ROOT / path
        if not source.is_file() or source.is_symlink():
            raise ValueError(f"invalid report file: {path}")
        target = destination / path.relative_to("output")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def update_history_nav(homepage, visible):
    separator = '<span class="sep">·</span>'
    links = separator.join(f'<a class="hist-link mono" href="../{week}/">{week}</a>' for week in visible)
    nav = f'<span class="hist">过往周报{separator}{links}</span>' if links else ""
    page = homepage.read_text(encoding="utf-8")
    page, replaced = HISTORY_NAV.subn(lambda _: nav, page, count=1)
    if nav and not replaced:
        page, replaced = ISSUE_HEADER.subn(lambda match: f"{match[1]}{nav}{match[2]}", page, count=1)
        if not replaced:
            raise ValueError(f"missing report header for recent-week links: {homepage}")
    homepage.write_text(page, encoding="utf-8")


def build_pages(destination):
    tracked = [Path(path) for path in tracked_paths("output/")]
    weeks = []
    for path in tracked:
        if len(path.parts) != 3 or path.name != "index.html":
            continue
        try:
            weeks.append(iso_week(path.parent.name))
        except argparse.ArgumentTypeError:
            continue
    if not weeks:
        raise ValueError("no tracked weekly report homepage under output/")

    week = max(weeks)
    visible = [week, *previous_weeks(week)]
    tracked_weeks = set(weeks)
    reports = [Path("output") / label for label in visible]
    revisions = {report: archived_revision(report) for report in reports if report.name not in tracked_weeks}

    destination.mkdir(parents=True, exist_ok=False)
    for index, report in enumerate(reports):
        if report in revisions:
            restore_report(revisions[report], report, destination)
        else:
            copy_tracked_report(report, tracked, destination)
        update_history_nav(destination / report.name / "index.html", visible[index + 1:])

    (destination / "index.html").write_text(
        '<!doctype html>\n<html lang="zh-CN"><head><meta charset="utf-8">\n'
        f'<meta http-equiv="refresh" content="0; url=./{week}/">\n'
        '<title>AI 研究情报周报</title></head>\n'
        f'<body><a href="./{week}/">查看最新周报 {week}</a></body></html>\n',
        encoding="utf-8",
    )
    print(f"Built Pages artifact for {', '.join(visible)} at {destination}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("stage", help="stage only an approved week without removing local files").add_argument("week", type=iso_week)
    commands.add_parser("build", help="build the public site for the latest week and previous three").add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "stage":
            stage_week(args.week)
        else:
            build_pages(args.destination)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
