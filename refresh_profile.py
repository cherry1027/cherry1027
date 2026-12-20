"""Refresh the profile SVG from signed-out public GitHub data."""

from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from subprocess import run
from xml.etree import ElementTree as ET

LOGIN = "cherry1027"
SVG_NS = "http://www.w3.org/2000/svg"
SVG_PATH = Path("github-activity.svg")
README_PATH = Path("README.md")
USER_AGENT = "cherry1027-public-profile-dashboard"
LEVEL_COLORS = ("#263544", "#266246", "#2a8e58", "#34b46e", "#78ef9e")
FRONT_COLORS = ("#1a2531", "#1b4932", "#22603f", "#237b49", "#38a461")
RIGHT_COLORS = ("#172129", "#1c3d2b", "#245135", "#275f3b", "#337245")
HEIGHTS = (0, 4, 7, 12, 19)
LANGUAGE_COLORS = {"TypeScript": "#66aaff", "JavaScript": "#f2cf5e", "Python": "#70d8be"}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")


class ContributionCalendar(HTMLParser):
    def __init__(self):
        super().__init__()
        self.days = {}
        self.heading = []
        self.in_heading = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "h2" and attrs.get("id") == "js-contribution-activity-description":
            self.in_heading = True
        if tag == "td" and "data-date" in attrs and "data-level" in attrs:
            day = date.fromisoformat(attrs["data-date"])
            self.days[day] = int(attrs["data-level"])

    def handle_endtag(self, tag):
        if tag == "h2":
            self.in_heading = False

    def handle_data(self, text):
        if self.in_heading:
            self.heading.append(text)

    def snapshot(self):
        title = " ".join(" ".join(self.heading).split())
        count = re.search(r"([\d,]+) contributions?\b", title)
        days = sorted(self.days.items())
        if count is None or len(days) not in (365, 366):
            raise ValueError("GitHub did not return a complete public contribution calendar")
        if any(day != days[0][0] + timedelta(days=index)
               or level not in range(5) for index, (day, level) in enumerate(days)):
            raise ValueError("Public calendar dates or intensities are invalid")
        return int(count.group(1).replace(",", "")), days


def download(url, accept):
    response = run([
        "curl", "--fail", "--silent", "--show-error", "--location",
        "--max-time", "25", "--user-agent", USER_AGENT,
        "--header", f"Accept: {accept}", url,
    ], check=True, capture_output=True, text=True, encoding="utf-8")
    return response.stdout


def get_contributions():
    parser = ContributionCalendar()
    parser.feed(download(f"https://github.com/users/{LOGIN}/contributions", "text/html"))
    return parser.snapshot()


def get_repositories():
    repositories = []
    repo_ids = set()
    for page in range(1, 21):
        url = (f"https://api.github.com/users/{LOGIN}/repos?"
               f"type=owner&sort=full_name&per_page=100&page={page}")
        batch = json.loads(download(url, "application/vnd.github+json"))
        if not isinstance(batch, list):
            raise ValueError("GitHub did not return repository results")
        for repo in batch:
            if repo["id"] in repo_ids:
                raise ValueError("Public repository listing changed during pagination")
            repo_ids.add(repo["id"])
            if not repo["private"] and repo["name"].lower() != LOGIN:
                repositories.append(repo)
        if len(batch) < 100:
            return repositories
    raise ValueError("Public repository pagination exceeded the supported limit")


def text(node, x, y, value, **attributes):
    ET.SubElement(node, f"{{{SVG_NS}}}text", {
        "x": str(x), "y": str(y), "font-family": "system-ui, sans-serif",
        **attributes,
    }).text = str(value)


def rect(node, x, y, width, height, color, radius=0):
    ET.SubElement(node, f"{{{SVG_NS}}}rect", {
        "x": str(x), "y": str(y), "width": str(width), "height": str(height),
        "rx": str(radius), "fill": color,
    })


def polygon(node, points, color):
    ET.SubElement(node, f"{{{SVG_NS}}}polygon", {
        "points": " ".join(f"{x:.1f},{y:.1f}" for x, y in points), "fill": color,
    })


def group(root, name):
    node = root.find(f".//*[@id='{name}']")
    if node is None:
        raise ValueError(f"Dashboard is missing the {name} slot")
    return node


def replace_children(node):
    for child in list(node):
        node.remove(child)


def draw_calendar(root, days):
    tiles = group(root, "calendar-tiles")
    months = group(root, "calendar-months")
    replace_children(tiles)
    replace_children(months)
    first = days[0][0]
    offset = (first.weekday() + 1) % 7
    week_count = (len(days) + offset + 6) // 7
    step = 749 / max(52, week_count - 1)
    by_position = {index + offset: pair for index, pair in enumerate(days)}

    for week in range(week_count):
        for weekday in range(7):
            entry = by_position.get(week * 7 + weekday)
            if entry is None:
                continue
            day, level = entry
            x, y = 85 + step * week - 5.55 * weekday, 222 + .68 * week + 7.63 * weekday
            a = (x, y)
            b = (x + step - 2.2, y + .51)
            c = (b[0] - 4.9, y + 7.04)
            d = (x - 4.9, y + 6.53)
            top = [(px, py - HEIGHTS[level]) for px, py in (a, b, c, d)]
            if level:
                polygon(tiles, (top[3], top[2], c, d), FRONT_COLORS[level])
                polygon(tiles, (top[1], top[2], c, b), RIGHT_COLORS[level])
            polygon(tiles, top, LEVEL_COLORS[level])
            if day.day == 1 and day.month % 2 == 1 and 0 < week < week_count - 1:
                text(months, 90 + step * week, 398, MONTHS[day.month - 1],
                     fill="#a0b5af", **{"font-size": "12"})


def draw_languages(root, top):
    segments = group(root, "language-segments")
    legend = group(root, "language-legend")
    replace_children(segments)
    replace_children(legend)
    total = sum(count for _, count in top)
    x = 43.0
    for index, (name, count) in enumerate(top):
        color = LANGUAGE_COLORS.get(name, ("#bba1f6", "#ffa66e", "#f1808d")[index])
        width = count / total * 814
        rect(segments, x, 586, width + .4, 12, color)
        x += width
        legend_x = 43 + index * 273
        rect(legend, legend_x, 615, 10, 10, color, 2)
        text(legend, legend_x + 18, 625, name, fill="#eaf4ef",
             **{"font-size": "14", "font-weight": "700"})
        text(legend, legend_x + 232, 625, count, fill="#a0b5af",
             **{"font-size": "13", "text-anchor": "end"})
    if total == 0:
        text(legend, 43, 625, "No detected languages in source repositories",
             fill="#a0b5af", **{"font-size": "13"})


def date_label(day):
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def render(total, days, repositories):
    root = ET.parse(SVG_PATH).getroot()
    active = sum(level > 0 for _, level in days)
    run = longest = 0
    for _, level in days:
        run = run + 1 if level else 0
        longest = max(run, longest)
    languages = Counter(repo["language"] for repo in repositories
                        if not repo["fork"] and repo["language"])
    top = sorted(languages.items(), key=lambda item: (-item[1], item[0]))[:3]
    first, last = date_label(days[0][0]), date_label(days[-1][0])
    group(root, "contribution-count").text = f"{total:,}"
    group(root, "active-day-count").text = str(active)
    group(root, "longest-streak").text = f"{longest} {'day' if longest == 1 else 'days'}"
    group(root, "calendar-dates").text = f"{first} – {last}"
    group(root, "public-repo-count").text = (
        f"{len(repositories)} public repositories · excludes this profile repo"
    )
    draw_calendar(root, days)
    draw_languages(root, top)
    language_summary = ", ".join(f"{name} {count}" for name, count in top)
    legend = f" Top primary languages by repository: {language_summary}." if top else ""
    description = (
        f"Public GitHub activity through {last}. {total:,} contributions, "
        f"{active} active days, {longest}-day longest streak, and {len(repositories)} "
        f"public repositories excluding this profile repo.{legend}"
    )
    group(root, "overview-desc").text = description
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8") + b"\n", description


def render_readme(svg, description):
    # Key the image URL to its content so GitHub renders the latest revision.
    version = sha256(svg).hexdigest()[:12]
    asset = f"https://raw.githubusercontent.com/{LOGIN}/{LOGIN}/main/github-activity.svg?v={version}"
    calendar = f"https://github.com/{LOGIN}#js-contribution-activity-description"
    alt = (f"Sri Charan Varanasi – GitHub overview. {description}"
           .replace("[", "\\[").replace("]", "\\]"))
    readme = README_PATH.read_text(encoding="utf-8")
    readme, count = re.subn(
        r"(?m)(^<!-- profile-dashboard -->\n)[^\n]+$",
        lambda match: f"{match[1]}[![{alt}]({asset})]({calendar})",
        readme,
    )
    if count != 1:
        raise ValueError("The README dashboard marker was missing or duplicated")
    return readme


def main():
    total, days = get_contributions()
    svg, description = render(total, days, get_repositories())
    readme = render_readme(svg, description)
    SVG_PATH.write_bytes(svg)
    README_PATH.write_text(readme, encoding="utf-8")
    print(description)


if __name__ == "__main__":
    main()
