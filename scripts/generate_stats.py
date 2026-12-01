#!/usr/bin/env python3
import datetime as dt
import html
import json
import os
import re
import urllib.request
from pathlib import Path


LOGIN = "emmesaux"
GRAPHQL_URL = "https://api.github.com/graphql"
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "assets"
QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!, $after: String) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays { date contributionCount }
        }
      }
    }
    repositories(first: 100, after: $after, ownerAffiliations: OWNER,
                 privacy: PUBLIC, isFork: false) {
      nodes {
        name
        description
        stargazerCount
        primaryLanguage { name color }
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""


def fetch_stats(token, start, end):
    totals = {}
    colors = {}
    projects = {}
    cursor = None
    contributions = None

    while True:
        payload = json.dumps({
            "query": QUERY,
            "variables": {
                "login": LOGIN,
                "from": start.isoformat().replace("+00:00", "Z"),
                "to": end.isoformat().replace("+00:00", "Z"),
                "after": cursor,
            },
        }).encode()
        request = urllib.request.Request(
            GRAPHQL_URL,
            data=payload,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.load(response)
        if result.get("errors"):
            raise RuntimeError(f"GitHub GraphQL error: {result['errors']}")
        user = result["data"]["user"]
        if user is None:
            raise RuntimeError(f"GitHub user {LOGIN} was not found")
        if contributions is None:
            contributions = user["contributionsCollection"]["contributionCalendar"]
        repositories = user["repositories"]
        for repository in repositories["nodes"]:
            if repository["name"] in {"UnisaPlus", "OpenMguesser"}:
                projects[repository["name"]] = repository
            for edge in repository["languages"]["edges"]:
                language = edge["node"]["name"]
                totals[language] = totals.get(language, 0) + edge["size"]
                colors[language] = edge["node"]["color"]
        if not repositories["pageInfo"]["hasNextPage"]:
            break
        cursor = repositories["pageInfo"]["endCursor"]

    days = [
        {"date": dt.date.fromisoformat(day["date"]), "count": day["contributionCount"]}
        for week in contributions["weeks"]
        for day in week["contributionDays"]
    ]
    return contributions["totalContributions"], days, totals, colors, projects


def calculate_streaks(days, today):
    counts = {day["date"]: day["count"] for day in days}
    current_day = today if counts.get(today, 0) else today - dt.timedelta(days=1)
    current = 0
    while counts.get(current_day, 0):
        current += 1
        current_day -= dt.timedelta(days=1)

    longest = run = 0
    previous = None
    for day in sorted(counts):
        if counts[day] and (previous is None or day == previous + dt.timedelta(days=1)):
            run += 1
        elif counts[day]:
            run = 1
        else:
            run = 0
        longest = max(longest, run)
        previous = day
    return current, longest


def write_contributions_svg(total, current, longest, year):
    metrics = [
        (f"{total:,}", f"Contributions in {year}"),
        (str(current), "Current streak"),
        (str(longest), f"Longest streak in {year}"),
    ]
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="495" height="170" viewBox="0 0 495 170">',
        '<rect width="495" height="170" rx="8" fill="#0D1117"/>',
    ]
    for index, (value, label) in enumerate(metrics):
        x = 82 + index * 165
        if index:
            parts.append(f'<path d="M{index * 165} 20v130" stroke="#30363D"/>')
        parts.extend([
            f'<text x="{x}" y="78" text-anchor="middle" fill="#FFFFFF" '
            'font-family="Segoe UI,Arial,sans-serif" font-size="32" font-weight="700">'
            f'{html.escape(value)}</text>',
            f'<text x="{x}" y="116" text-anchor="middle" fill="#C9D1D9" '
            'font-family="Segoe UI,Arial,sans-serif" font-size="12">'
            f'{html.escape(label)}</text>',
        ])
    parts.append("</svg>")
    (OUTPUT_DIR / "github-stats.svg").write_text("\n".join(parts), encoding="utf-8")


def write_languages_svg(totals, colors):
    top = sorted(totals.items(), key=lambda item: item[1], reverse=True)[:5]
    denominator = sum(totals.values())
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="495" height="170" viewBox="0 0 495 170">',
        '<rect width="495" height="170" rx="8" fill="#0D1117"/>',
        '<text x="20" y="30" fill="#FF5B2E" font-family="Segoe UI,Arial,sans-serif" '
        'font-size="17" font-weight="600">Linguaggi più usati</text>',
    ]
    for index, (language, size) in enumerate(top):
        y = 55 + index * 22
        percentage = size * 100 / denominator if denominator else 0
        color = colors.get(language) or "#8B949E"
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            color = "#8B949E"
        parts.extend([
            f'<text x="20" y="{y + 12}" fill="#C9D1D9" '
            'font-family="Segoe UI,Arial,sans-serif" font-size="13">'
            f'{html.escape(language)}</text>',
            f'<rect x="140" y="{y}" width="260" height="10" rx="5" fill="#21262D"/>',
            f'<rect x="140" y="{y}" width="{260 * percentage / 100:.2f}" height="10" '
            f'rx="5" fill="{color}"/>',
            f'<text x="475" y="{y + 12}" text-anchor="end" fill="#8B949E" '
            'font-family="Segoe UI,Arial,sans-serif" font-size="12">'
            f'{percentage:.1f}%</text>',
        ])
    if not top:
        parts.append(
            '<text x="20" y="80" fill="#8B949E" font-family="Segoe UI,Arial,sans-serif" '
            'font-size="14">Nessun dato disponibile</text>'
        )
    parts.append("</svg>")
    (OUTPUT_DIR / "top-languages.svg").write_text("\n".join(parts), encoding="utf-8")


def write_project_svg(name, project):
    description = (project.get("description") or "Progetto open source").strip()
    if len(description) > 58:
        description = description[:55].rstrip() + "..."
    language = project.get("primaryLanguage")
    language_name = language["name"] if language else "Open source"
    language_color = language["color"] if language else "#8B949E"
    if not language_color or not re.fullmatch(r"#[0-9A-Fa-f]{6}", language_color):
        language_color = "#8B949E"
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="495" height="140" viewBox="0 0 495 140">',
        '<rect width="495" height="140" rx="8" fill="#0D1117" stroke="#30363D"/>',
        '<text x="20" y="38" fill="#58A6FF" font-family="Segoe UI,Arial,sans-serif" '
        'font-size="19" font-weight="600">'
        f'{html.escape(name)}</text>',
        '<text x="20" y="68" fill="#C9D1D9" font-family="Segoe UI,Arial,sans-serif" '
        'font-size="13">'
        f'{html.escape(description)}</text>',
        f'<circle cx="25" cy="106" r="5" fill="{language_color}"/>',
        '<text x="38" y="111" fill="#8B949E" font-family="Segoe UI,Arial,sans-serif" '
        'font-size="12">'
        f'{html.escape(language_name)}</text>',
        '<text x="475" y="111" text-anchor="end" fill="#8B949E" '
        'font-family="Segoe UI,Arial,sans-serif" font-size="12">'
        f'Stars: {project["stargazerCount"]}</text>',
        "</svg>",
    ]
    filename = name.lower().replace(" ", "-")
    (OUTPUT_DIR / f"project-{filename}.svg").write_text("\n".join(parts), encoding="utf-8")


def main():
    token = os.environ.get("GH_TOKEN")
    if not token:
        raise RuntimeError("GH_TOKEN is required to generate profile statistics")
    now = dt.datetime.now(dt.timezone.utc)
    year = now.year
    start = dt.datetime(year, 1, 1, tzinfo=dt.timezone.utc)
    total, days, languages, colors, projects = fetch_stats(token, start, now)
    current, longest = calculate_streaks(days, now.date())
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    write_contributions_svg(total, current, longest, year)
    write_languages_svg(languages, colors)
    for name in ("UnisaPlus", "OpenMguesser"):
        if name not in projects:
            raise RuntimeError(f"Featured repository {name} was not found")
        write_project_svg(name, projects[name])


if __name__ == "__main__":
    main()
