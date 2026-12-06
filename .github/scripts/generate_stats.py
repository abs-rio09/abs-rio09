#!/usr/bin/env python3
"""Generate self-hosted SVG stat cards for the profile README.

Outputs (in ./assets):
  - top-langs.svg          : "Technology Footprint" stacked bar + legend
  - contribution-graph.svg : daily contributions line graph (last 31 days)

Runs inside GitHub Actions with GITHUB_TOKEN; uses only the Python stdlib.
"""
import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from html import escape

USER = os.environ.get("GH_USER", "abs-rio09")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUT_DIR = os.environ.get("OUT_DIR", "assets")
DAYS = 31

# Theme (matches the streak card)
BG, BORDER, TITLE, TEXT, MUTED, ACCENT = (
    "#0D1117", "#30363D", "#FFFFFF", "#C9D1D9", "#8B949E", "#00D4FF")

# Linguist colors for common languages; unknown ones fall back to grey.
LANG_COLORS = {
    "TypeScript": "#3178c6", "JavaScript": "#f1e05a", "HTML": "#e34c26",
    "CSS": "#663399", "Python": "#3572A5", "C": "#555555", "C++": "#f34b7d",
    "Java": "#b07219", "Go": "#00ADD8", "PHP": "#4F5D95", "Shell": "#89e051",
    "TeX": "#3D6117", "Jupyter Notebook": "#DA5B0B", "Dockerfile": "#384d54",
    "Makefile": "#427819", "CMake": "#DA3434", "Kotlin": "#A97BFF",
    "Dart": "#00B4AB", "Rust": "#dea584", "SCSS": "#c6538c", "Vue": "#41b883",
    "Hack": "#878787", "Blade": "#f7523f", "PLpgSQL": "#336790",
}


def api(url, data=None):
    """GET (or POST JSON) against the GitHub API and return parsed JSON."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "profile-stats"}
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def fetch_languages():
    """Sum language bytes over the user's own (non-fork) public repos."""
    totals, page = {}, 1
    while True:
        repos = api(f"https://api.github.com/users/{USER}/repos"
                    f"?type=owner&per_page=100&page={page}")
        if not repos:
            break
        for repo in repos:
            if repo.get("fork") or repo.get("archived"):
                continue
            if repo["name"].lower() == USER.lower():  # skip the profile repo itself
                continue
            for lang, size in api(repo["languages_url"]).items():
                totals[lang] = totals.get(lang, 0) + size
        page += 1
    return totals


def fetch_contributions():
    """Return [(date, count)] for the last DAYS days via the GraphQL API."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=DAYS + 1)
    query = """query($login:String!,$from:DateTime!,$to:DateTime!){
      user(login:$login){contributionsCollection(from:$from,to:$to){
        contributionCalendar{weeks{contributionDays{date contributionCount}}}}}}"""
    res = api("https://api.github.com/graphql", {
        "query": query,
        "variables": {"login": USER, "from": start.isoformat(), "to": end.isoformat()},
    })
    if "errors" in res:
        raise RuntimeError(res["errors"])
    weeks = res["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    days = [(date.fromisoformat(d["date"]), d["contributionCount"])
            for w in weeks for d in w["contributionDays"]]
    days.sort()
    return days[-DAYS:]


def render_langs(totals, width=360, height=195, top_n=8):
    """Compact card: title, one stacked bar, two-column legend."""
    items = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    grand = sum(v for _, v in items) or 1
    if len(items) > top_n:  # fold the long tail into "Other"
        rest = sum(v for _, v in items[top_n - 1:])
        items = items[:top_n - 1] + [("Other", rest)]

    pad, bar_y, bar_h = 22, 58, 9
    bar_w = width - 2 * pad
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             f'viewBox="0 0 {width} {height}" font-family="Segoe UI,Ubuntu,sans-serif">',
             f'<rect x="0.5" y="0.5" width="{width-1}" height="{height-1}" rx="6" '
             f'fill="{BG}" stroke="{BORDER}"/>',
             f'<text x="{pad}" y="38" fill="{TITLE}" font-size="18" font-weight="600">'
             f'Technology Footprint</text>',
             f'<clipPath id="bar"><rect x="{pad}" y="{bar_y}" width="{bar_w}" '
             f'height="{bar_h}" rx="4.5"/></clipPath>', '<g clip-path="url(#bar)">']
    x = float(pad)
    for lang, size in items:
        w = bar_w * size / grand
        parts.append(f'<rect x="{x:.2f}" y="{bar_y}" width="{w + 0.5:.2f}" height="{bar_h}" '
                     f'fill="{LANG_COLORS.get(lang, "#8B949E")}"/>')
        x += w
    parts.append("</g>")

    col_w, row_h, leg_y = bar_w / 2, 24, bar_y + 38
    for i, (lang, size) in enumerate(items):
        cx = pad + (i % 2) * col_w
        cy = leg_y + (i // 2) * row_h
        pct = 100 * size / grand
        parts.append(f'<circle cx="{cx + 5:.1f}" cy="{cy - 4}" r="5" '
                     f'fill="{LANG_COLORS.get(lang, "#8B949E")}"/>')
        parts.append(f'<text x="{cx + 16:.1f}" y="{cy}" fill="{TEXT}" font-size="12">'
                     f'{escape(lang)} {pct:.2f}%</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def smooth_path(pts):
    """Catmull-Rom spline through pts, emitted as cubic Bezier segments."""
    d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
    for i in range(len(pts) - 1):
        p0 = pts[i - 1] if i > 0 else pts[i]
        p1, p2 = pts[i], pts[i + 1]
        p3 = pts[i + 2] if i + 2 < len(pts) else p2
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d += (f" C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} "
              f"{p2[0]:.1f},{p2[1]:.1f}")
    return d


def render_graph(days, title, width=900, height=340):
    """Line + area graph of daily contributions with grid and axes."""
    left, right, top, bottom = 58, 24, 56, 52
    pw, ph = width - left - right, height - top - bottom
    counts = [c for _, c in days]
    peak = max(counts + [1])
    step = max(1, -(-peak // 5))          # ceil(peak / 5): ~5 gridlines
    y_max = step * 5
    n = len(days)

    def xy(i, c):
        x = left + (pw * i / (n - 1) if n > 1 else pw / 2)
        y = top + ph - ph * c / y_max
        return x, y

    pts = [xy(i, c) for i, c in enumerate(counts)]
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" font-family="Segoe UI,Ubuntu,sans-serif">',
           '<defs><linearGradient id="fill" x1="0" y1="0" x2="0" y2="1">'
           f'<stop offset="0" stop-color="{ACCENT}" stop-opacity="0.25"/>'
           f'<stop offset="1" stop-color="{ACCENT}" stop-opacity="0.02"/></linearGradient>'
           f'<clipPath id="plot"><rect x="{left}" y="{top-14}" width="{pw}" height="{ph+14}"/>'
           '</clipPath></defs>',
           f'<rect x="0.5" y="0.5" width="{width-1}" height="{height-1}" rx="6" '
           f'fill="{BG}" stroke="{BORDER}"/>',
           f'<text x="{width/2}" y="32" text-anchor="middle" fill="{TEXT}" font-size="16" '
           f'font-weight="600">{escape(title)}</text>']

    # Horizontal gridlines + y labels
    for k in range(6):
        v = step * k
        y = top + ph - ph * v / y_max
        out.append(f'<line x1="{left}" y1="{y:.1f}" x2="{left+pw}" y2="{y:.1f}" '
                   f'stroke="{BORDER}" stroke-dasharray="3 3"/>')
        out.append(f'<text x="{left-10}" y="{y+4:.1f}" text-anchor="end" fill="{MUTED}" '
                   f'font-size="11">{v}</text>')
    # Vertical gridlines + day-of-month labels
    for i, (d, _) in enumerate(days):
        x = pts[i][0]
        out.append(f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{top+ph}" '
                   f'stroke="{BORDER}" stroke-opacity="0.5" stroke-dasharray="3 3"/>')
        out.append(f'<text x="{x:.1f}" y="{top+ph+18}" text-anchor="middle" fill="{MUTED}" '
                   f'font-size="11">{d.day}</text>')

    line = smooth_path(pts)
    area = f"{line} L{pts[-1][0]:.1f},{top+ph} L{pts[0][0]:.1f},{top+ph} Z"
    out.append(f'<g clip-path="url(#plot)"><path d="{area}" fill="url(#fill)"/>'
               f'<path d="{line}" fill="none" stroke="{ACCENT}" stroke-width="3" '
               'stroke-linejoin="round"/></g>')
    for (x, y), (d, c) in zip(pts, days):
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#FFFFFF">'
                   f'<title>{d.isoformat()}: {c}</title></circle>')

    out.append(f'<text x="{left+pw/2}" y="{height-12}" text-anchor="middle" fill="{TEXT}" '
               'font-size="12" font-weight="600">Days</text>')
    out.append(f'<text transform="translate(18 {top+ph/2}) rotate(-90)" text-anchor="middle" '
               f'fill="{TEXT}" font-size="12" font-weight="600">Contributions</text>')
    out.append("</svg>")
    return "\n".join(out)


def write(name, svg):
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, name), "w", encoding="utf-8") as fh:
        fh.write(svg + "\n")


def main():
    if "--demo" in sys.argv:  # offline preview with fake data
        import random
        random.seed(1)
        langs = {"TypeScript": 6000, "C": 2500, "Python": 1500, "PHP": 900,
                 "HTML": 700, "CSS": 300, "Go": 200, "Shell": 50, "TeX": 20}
        today = date.today()
        days = [(today - timedelta(days=DAYS - 1 - i), random.randint(0, 20))
                for i in range(DAYS)]
    else:
        langs = fetch_languages()
        days = fetch_contributions()
    write("top-langs.svg", render_langs(langs))
    write("contribution-graph.svg",
          render_graph(days, "Abu Bakkar Siddik's Contribution Graph"))


if __name__ == "__main__":
    main()
