#!/usr/bin/env python3
"""Draw a GitHub contribution graph that breaks and heals itself, as an animated SVG.

Two styles exist. "heal" shows an outage, random faults and a rolling update.
"snake" shows a snake that eats days, which grow back behind it. Both start with
the complete graph and always return to it.
"""

import argparse
import datetime
import json
import os
import random
import re
import sys
import urllib.request

# Every time below is on this scale. The seconds option stretches the finished animation.
LOOP = 30.0
SECONDS_MIN = 20
SECONDS_MAX = 90
CELL = 12
PITCH = 15
LEFT = 34
TOP = 26
ROW = 24
LINE = 18
STATUS_Y = TOP + 7 * PITCH + 24
# The small size shows the newest weeks only, so it stays readable on a phone.
SMALL_WEEKS = 22

LEVELS = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}
THEMES = {
    "light": {
        "levels": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"],
        "ink": "#1f2328",
        "muted": "#59636e",
        "accent": "#0969da",
        "failed": "#cf222e",
        "snake": "#8250df",
        "background": "#ffffff",
    },
    "dark": {
        "levels": ["#151b23", "#033a16", "#196c2e", "#2ea043", "#56d364"],
        "ink": "#f0f6fc",
        "muted": "#9198a1",
        "accent": "#4493f8",
        "failed": "#f85149",
        "snake": "#ab7df8",
        "background": "#0d1117",
    },
}

# An outage never hides more than these shares of the graph, so it stays honest at any moment.
OUTAGE_MAX_CONTRIBUTIONS = 0.12
OUTAGE_MAX_DAYS = 0.06
OUTAGE_AT = 1.0
# Seconds that a failure needs to spread by one day.
SPREAD = 0.4
SCATTER_AT = 7.0
SCATTER_SPAN = 0.2
SCATTER_MAX_DAYS = 0.04
ROLL_AT = 12.0
ROLL_END = 25.2
BEST_DAY_AT = 27.6
HEAL_LAGS = [2.0, 2.6, 3.2, 3.8, 4.3, 4.8]
SCATTER_STEPS = 1, 2, 3
PENDING = 0.4
SETTLE = 0.7
PULSE = 0.4
# A day that fails has its own element for this long, then the rolling update takes over.
FAULT_WINDOW = max(HEAL_LAGS) + PENDING + SETTLE
ROLL_LAG = 0.45
# A replaced day is at its bluest this long after it is back.
POP = 0.15
SNAKE_AT = 1.0
SNAKE_LAG_MIN = 1.0
SNAKE_END = LOOP - 2.4
SNAKE_LENGTH = 9
STATUS_TICK = {"heal": 0.3, "snake": 1.0}


def fetch_calendar(user, token):
    query = """
    query($user: String!) {
      user(login: $user) {
        contributionsCollection {
          contributionCalendar {
            weeks { contributionDays { date weekday contributionCount contributionLevel } }
          }
        }
      }
    }"""
    request = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": {"user": user}}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json", "User-Agent": "mendgraph"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body = json.load(response)
    if body.get("errors"):
        sys.exit("GitHub API error: " + "; ".join(error["message"] for error in body["errors"]))
    return body["data"]["user"]["contributionsCollection"]["contributionCalendar"]


def number(value):
    return f"{value:.2f}".rstrip("0").rstrip(".")


def percent(seconds):
    return number(seconds / LOOP * 100) + "%"


def day_name(date):
    return f"{date:%b} {date.day}"


def plural(count, noun):
    return f"{count:,} {noun}" + ("" if count == 1 else "s")


class Graph:
    def __init__(self, calendar):
        self.weeks = len(calendar["weeks"])
        self.count = {}
        self.level = {}
        self.date = {}
        for week, entry in enumerate(calendar["weeks"]):
            for day in entry["contributionDays"]:
                key = (week, day["weekday"])
                self.count[key] = day["contributionCount"]
                self.level[key] = LEVELS[day["contributionLevel"]]
                self.date[key] = datetime.date.fromisoformat(day["date"])
        self.active = [key for key in self.count if self.count[key]]
        self.total = sum(self.count.values())
        self.small = self.weeks <= SMALL_WEEKS
        self.row = ROW + LINE if self.small else ROW
        self.width = LEFT + self.weeks * PITCH + 4
        self.height = STATUS_Y + self.row - 14

    def first_day(self, week):
        return min(date for key, date in self.date.items() if key[0] == week)

    def months(self):
        """Return (first week, last week, name, contributions) for each run of weeks that start in one month."""
        spans = []
        for week in range(self.weeks):
            name = f"{self.first_day(week):%B}"
            count = sum(self.count.get((week, weekday), 0) for weekday in range(7))
            if spans and spans[-1][2] == name:
                spans[-1][1] = week
                spans[-1][3] += count
            else:
                spans.append([week, week, name, count])
        return spans

    def longest_streak(self):
        longest = run = 0
        for key in sorted(self.count, key=self.date.get):
            run = run + 1 if self.count[key] else 0
            longest = max(longest, run)
        return longest

    def facts(self):
        """Return two status texts for the complete graph, longest streak and best day."""
        best = max(self.active, key=self.count.get)
        return (
            f"healthy, longest streak {plural(self.longest_streak(), 'day')}",
            f"healthy, best day {day_name(self.date[best])} with {self.count[best]:,}",
        )

    def chunks(self):
        """Split the year at month borders into a few parts and return (first week, name, contributions) for each."""
        size = 3 if self.small else 4
        parts = {}
        for first, last, name, count in self.months():
            parts.setdefault((first + last) * size // (2 * self.weeks), []).append((first, name[:3], count))
        return [
            (months[0][0], months[0][1] if len(months) == 1 else f"{months[0][1]} to {months[-1][1]}", sum(month[2] for month in months))
            for months in parts.values()
        ]


class Event:
    """One change to one day. The day is missing from `start` to `back`, or never when `hides` is false."""

    def __init__(self, frames, start, lag, hides=True):
        self.frames = frames
        self.start = start
        self.back = start + lag + (PENDING if hides else 0)
        self.settled = self.back + SETTLE
        self.hides = hides


def keyframes(name, stops):
    return f"@keyframes {name}{{" + "".join(
        f"{percent(at)}{{opacity:{opacity};transform:scale({scale});fill:var({fill});stroke:var({stroke});stroke-opacity:{line}}}"
        for at, opacity, scale, fill, stroke, line in stops
    ) + "}"


def grow_back(up):
    return [
        (up + POP, 1, 1.18, "--a", "--a", 0),
        (up + SETTLE, 1, 1, "--c", "--a", 0),
        (LOOP, 1, 1, "--c", "--a", 0),
    ]


def fail_keyframes(name, lag):
    up = lag + PENDING
    beats = int((lag - 0.3) / PULSE)
    return keyframes(name, [
        (0, 1, 1, "--c", "--f", 0),
        *[(0.2 + beat * PULSE, 1, 0.75, "--e", "--f", 0.45 if beat % 2 else 1) for beat in range(beats)],
        (lag - 0.1, 1, 0.75, "--e", "--f", 1),
        (lag, 1, 0.8, "--e", "--a", 1),
        (up, 1, 0.8, "--e", "--a", 1),
        *grow_back(up),
    ])


def eaten_keyframes(name, lag):
    up = lag + PENDING
    return keyframes(name, [
        (0, 1, 1, "--c", "--a", 0),
        (0.1, 0, 0.4, "--c", "--a", 0),
        (lag, 0, 0.5, "--e", "--a", 1),
        (lag + 0.15, 1, 0.8, "--e", "--a", 1),
        (up, 1, 0.8, "--e", "--a", 1),
        *grow_back(up),
    ])


def update_keyframes(name, lag):
    return keyframes(name, [
        (0, 1, 1, "--c", "--a", 0),
        (0.15, 1, 0.8, "--c", "--a", 1),
        (lag, 1, 0.8, "--c", "--a", 1),
        *grow_back(lag),
    ])


def pick_outage(graph, rng):
    """Return the days of one outage, nearest to its centre first, with their distance to it."""
    for radius in (2.9, 2.3, 1.6):
        options = []
        for week in range(3, graph.weeks - 3):
            for weekday in range(1, 6):
                days = [key for key in graph.active if distance(key, (week, weekday)) <= radius]
                lost = sum(graph.count[key] for key in days)
                if 3 <= len(days) <= len(graph.count) * OUTAGE_MAX_DAYS and lost <= graph.total * OUTAGE_MAX_CONTRIBUTIONS:
                    options.append(((week, weekday), days))
        if options:
            largest = max(len(days) for _, days in options)
            centre, days = rng.choice([option for option in options if len(option[1]) >= largest * 0.75])
            return sorted((distance(key, centre), key) for key in days)
    return []


def distance(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def week_step(graph):
    return (ROLL_END - ROLL_AT - ROLL_LAG - SETTLE - 0.3) / max(1, graph.weeks - 1)


def heal_scene(graph, rng):
    streak, best = graph.facts()
    status = [(0, best)]
    updates = {
        key: Event("r", ROLL_AT + key[0] * week_step(graph) + key[1] * 0.05, ROLL_LAG, hides=False) for key in graph.active
    }

    faults = {}
    outage = pick_outage(graph, rng)
    if outage:
        nearest, farthest = outage[0][0], outage[-1][0]
        for away, key in outage:
            step = round((farthest - away) / (farthest - nearest or 1) * (len(HEAL_LAGS) - 1))
            faults[key] = Event(f"f{step}", OUTAGE_AT + (away - nearest) * SPREAD, HEAL_LAGS[step])
        dates = sorted(graph.date[key] for _, key in outage)
        status += [
            (OUTAGE_AT, f"outage, {day_name(dates[0])} to {day_name(dates[-1])} is down"),
            (min(fault.back for fault in faults.values()) - PENDING, "healing it from the edges in"),
        ]

    # The rolling update reaches the first weeks before a fault there would be over.
    others = [key for key in graph.active if key not in faults and updates[key].start > SCATTER_AT + SCATTER_SPAN + FAULT_WINDOW]
    scattered = {}
    failed = sorted(rng.sample(others, min(int(len(graph.count) * SCATTER_MAX_DAYS), len(others) // 5)))
    for index, key in enumerate(failed):
        step = SCATTER_STEPS[index * len(SCATTER_STEPS) // len(failed)]
        scattered[key] = Event(f"f{step}", SCATTER_AT + rng.random() * SCATTER_SPAN, HEAL_LAGS[step])
    if scattered:
        status += [
            (min(fault.start for fault in scattered.values()), f"{plural(len(scattered), 'random day')} failed"),
            (min(fault.back for fault in scattered.values()) - PENDING, "replacing them, oldest first"),
        ]
        faults.update(scattered)

    # The first text takes over from the scene before it. Each later one starts when its first week turns blue.
    for index, (first, name, count) in enumerate(graph.chunks()):
        at = ROLL_AT + (ROLL_LAG + POP + first * week_step(graph) if index else SCATTER_SPAN / 2)
        status.append((at, f"rolling update, {count:,} from {name}"))
    status += [(max(update.settled for update in updates.values()), streak), (BEST_DAY_AT, best)]
    frames = [fail_keyframes(f"f{step}", lag) for step, lag in enumerate(HEAL_LAGS)] + [update_keyframes("r", ROLL_LAG)]
    return faults, updates, frames, status


def snake_path(graph):
    return [(week, weekday if week % 2 == 0 else 6 - weekday) for week in range(graph.weeks) for weekday in range(7)]


def snake_pace(graph):
    """Return the seconds per day and the seconds until an eaten day starts to grow back."""
    days = graph.weeks * 7 - 1
    travel = SNAKE_END - SNAKE_AT - PENDING - SETTLE
    step = (travel - SNAKE_LAG_MIN) / days
    # A day may only come back after the whole body has passed it.
    if step * SNAKE_LENGTH > SNAKE_LAG_MIN:
        step = travel / (days + SNAKE_LENGTH)
    return step, max(SNAKE_LAG_MIN, step * SNAKE_LENGTH)


def snake_scene(graph, rng):
    _, best = graph.facts()
    step, lag = snake_pace(graph)
    path = snake_path(graph)
    eaten = {key: Event("s", SNAKE_AT + index * step, lag) for index, key in enumerate(path) if graph.count.get(key)}
    done = max(day.settled for day in eaten.values())
    status = [(0, best)]
    for first, name, count in graph.chunks():
        text = f"snake is eating {name}" if count else f"nothing to eat, {name}"
        status.append((SNAKE_AT + first * 7 * step, text))
    status = [entry for entry in status if entry[0] < done - 2.5]
    status += [(done - 2.5, "still hungry, but it all grows back"), (done, best)]
    return {}, eaten, [eaten_keyframes("s", lag)], status


SCENES = {"heal": heal_scene, "snake": snake_scene}


def draw_axes(graph):
    out = []
    previous = None
    for first, last, name, _ in graph.months():
        if last - first >= 2 and name != previous:
            out.append(f'<text x="{LEFT + first * PITCH}" y="16">{name[:3]}</text>')
        previous = name
    out += [f'<text x="0" y="{TOP + weekday * PITCH + 10}">{name}</text>' for weekday, name in ((1, "Mon"), (3, "Wed"), (5, "Fri"))]
    return out


def draw_day(graph, key, fault, sweep, delay):
    x = LEFT + key[0] * PITCH
    y = TOP + key[1] * PITCH

    def rect(event):
        return (
            f'<rect class="k l{graph.level[key]} {event.frames}" x="{x}" y="{y}" width="{CELL}" height="{CELL}" rx="2.5"'
            f' style="{delay(event.start)}"/>'
        )

    if not fault:
        return rect(sweep)
    return f'<g class="h" style="{delay(fault.start)}">{rect(sweep)}</g><g class="o" style="{delay(fault.start)}">{rect(fault)}</g>'


def draw_snake(graph, theme):
    """Return the CSS and the shapes of the snake. The body is one dash that moves along the whole path."""
    step, _ = snake_pace(graph)
    path = snake_path(graph)
    # It leaves through the right edge, with enough extra path for the whole body.
    path += [(graph.weeks + extra, path[-1][1]) for extra in range(SNAKE_LENGTH + 1)]
    last = len(path) - 1
    turns = [(index, key) for index, key in enumerate(path) if key[1] in (0, 6) and (key[0] < graph.weeks or index == last)]
    x, y = LEFT + CELL / 2, TOP + CELL / 2
    line = "M" + "L".join(f"{number(x + week * PITCH)} {number(y + weekday * PITCH)}" for _, (week, weekday) in turns)
    length = last * PITCH
    body = (SNAKE_LENGTH - 1) * PITCH
    show, hide = percent(SNAKE_AT), percent(SNAKE_AT + last * step)
    css = [
        f"@keyframes b{{0%,{show}{{stroke-dashoffset:{body}px;visibility:hidden}}{percent(SNAKE_AT + 0.01)}{{visibility:visible}}"
        f"{hide},100%{{stroke-dashoffset:{body - length}px;visibility:hidden}}}}",
        f"@keyframes p{{0%,{show}{{transform:translate(0,0);visibility:hidden}}{percent(SNAKE_AT + 0.01)}{{visibility:visible}}"
        + "".join(
            f"{percent(SNAKE_AT + index * step)}{{transform:translate({week * PITCH}px,{weekday * PITCH}px)}}"
            for index, (week, weekday) in turns[1:-1]
        )
        + f"{hide},100%{{transform:translate({path[-1][0] * PITCH}px,{path[-1][1] * PITCH}px);visibility:hidden}}}}",
    ]
    shapes = [
        f'<path class="b" d="{line}" fill="none" stroke="{theme["snake"]}" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"'
        f' stroke-dasharray="{body} {length + body}" visibility="hidden"/>',
        f'<g class="p" visibility="hidden"><circle cx="{number(x)}" cy="{number(y)}" r="7" fill="{theme["snake"]}"/>'
        f'<circle cx="{number(x)}" cy="{number(y)}" r="2.5" fill="{theme["background"]}"/></g>',
    ]
    return css, shapes


def status_rows(graph, faults, sweeps, status, tick):
    """Return the distinct status rows and the (time, row index) steps between them."""
    events = [*faults.items(), *sweeps.items()]
    rows = []
    steps = []
    times = {at for at, _ in status} | {index * tick for index in range(int(LOOP / tick))}
    for at in sorted(times):
        text = [label for start, label in status if start <= at][-1]
        down = [(key, event) for key, event in events if event.hides and event.start <= at < event.back]
        if text.startswith("outage") or text.endswith("failed"):
            state = "failed"
        elif text.startswith("healthy") and not any(event.start <= at < event.settled for _, event in events):
            state = "healthy"
        else:
            state = "busy"
        row = (text, state, graph.total - sum(graph.count[key] for key, _ in down))
        if row not in rows:
            rows.append(row)
        if not steps or steps[-1][1] != rows.index(row):
            steps.append((at, rows.index(row)))
    return rows, steps


def draw_status(graph, theme, rows):
    out = [
        f'<clipPath id="s"><rect y="{STATUS_Y - 14}" width="{graph.width}" height="{graph.row - 4}"/></clipPath>'
        '<g clip-path="url(#s)"><g class="st">'
    ]
    dots = {"healthy": theme["levels"][3], "busy": theme["accent"], "failed": theme["failed"]}
    since = f" since {day_name(min(graph.date.values()))}" if graph.small else ""
    for index, (text, state, up) in enumerate(rows):
        y = STATUS_Y + index * graph.row
        amount = plural(graph.total, "contribution") if up == graph.total else f"{up:,} of {graph.total:,}"
        place = f'x="{LEFT + 14}" y="{y + LINE}"' if graph.small else f'x="{graph.width - 4}" y="{y}" text-anchor="end"'
        out.append(
            f'<circle cx="{LEFT + 5}" cy="{y - 4.5}" r="4" fill="{dots[state]}"/><text class="m" x="{LEFT + 14}" y="{y}">{text}</text>'
            f"<text {place}>{amount}{since}</text>"
        )
    return out + ["</g></g>"]


def render(calendar, user, style, theme_name, seconds=int(LOOP)):
    graph = Graph(calendar)
    theme = THEMES[theme_name]
    # Seeded with the newest day, so faults move every day while light and dark stay identical.
    rng = random.Random(f"{user.lower()} {max(graph.date.values())}")
    if graph.active:
        faults, sweeps, frames, status = SCENES[style](graph, rng)
    else:
        faults, sweeps, frames, status = {}, {}, [], [(0, "healthy, no contributions yet")]
    rows, steps = status_rows(graph, faults, sweeps, status, STATUS_TICK[style])

    def delay(at):
        return f"animation-delay:{number(at * seconds / LOOP)}s"

    css = [
        f"svg{{--a:{theme['accent']};--e:{theme['background']};--f:{theme['failed']}}}",
        f"text{{font:13px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;fill:{theme['muted']}}}.m{{fill:{theme['ink']}}}",
        ".k{transform-box:fill-box;transform-origin:center;stroke-width:1.5;stroke-opacity:0}",
        *[f".l{level}{{--c:{colour};fill:{colour}}}" for level, colour in enumerate(theme["levels"])],
        *frames,
        *[f".{name}{{animation:{name} {seconds}s linear infinite}}" for name in sorted({e.frames for e in [*faults.values(), *sweeps.values()]})],
        "@keyframes st{" + "".join(f"{percent(at)}{{transform:translateY({-graph.row * row}px)}}" for at, row in steps) + "}",
        f".st{{animation:st {seconds}s step-end infinite}}",
    ]
    out = draw_axes(graph)
    squares = "".join(f"M{LEFT + week * PITCH} {TOP + weekday * PITCH}h{CELL}v{CELL}h-{CELL}z" for week, weekday in graph.count)
    empty = theme["levels"][0]
    out.append(f'<path d="{squares}" fill="{empty}" stroke="{empty}" stroke-linejoin="round"/>')
    out += [draw_day(graph, key, faults.get(key), sweeps[key], delay) for key in graph.active]

    if faults:
        window = percent(FAULT_WINDOW)
        after = percent(FAULT_WINDOW + 0.01)
        css += [
            f"@keyframes h{{0%,{window}{{visibility:hidden}}{after},100%{{visibility:visible}}}}",
            f"@keyframes o{{0%,{window}{{visibility:visible}}{after},100%{{visibility:hidden}}}}",
            f".h{{animation:h {seconds}s step-end infinite}}.o{{visibility:hidden;animation:o {seconds}s step-end infinite}}",
        ]
    if style == "snake" and graph.active:
        snake_css, snake = draw_snake(graph, theme)
        css += [*snake_css, f".b{{animation:b {seconds}s linear infinite}}.p{{animation:p {seconds}s linear infinite}}"]
        out += snake
    out += draw_status(graph, theme, rows)
    css.append("@media(prefers-reduced-motion:reduce){*{animation:none!important}}")

    title = f"GitHub contribution graph of {user}"
    description = f"{plural(graph.total, 'contribution')} since {min(graph.date.values()):%B %Y}. " + (
        "Days fail and heal until the graph is complete again." if style == "heal" else "A snake eats the days and they grow back behind it."
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {graph.width} {graph.height}" width="{graph.width}" height="{graph.height}"'
        f' role="img" aria-labelledby="t d"><title id="t">{title}</title><desc id="d">{description}</desc>'
        f'<style>{"".join(css)}</style>{"".join(out)}</svg>\n'
    )


def user_name(value):
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", value):
        raise argparse.ArgumentTypeError(f"{value!r} is not a GitHub user name")
    return value


def style_list(value):
    styles = [style.strip() for style in value.split(",")]
    unknown = [style for style in styles if style not in SCENES]
    if unknown:
        raise argparse.ArgumentTypeError(f"unknown style {', '.join(unknown)}, choose from {', '.join(SCENES)}")
    return styles


def loop_seconds(value):
    if not value.isdecimal() or not SECONDS_MIN <= int(value) <= SECONDS_MAX:
        raise argparse.ArgumentTypeError(f"{value!r} is not a whole number from {SECONDS_MIN} to {SECONDS_MAX}")
    return int(value)


def main():
    parser = argparse.ArgumentParser(description="Draw a GitHub contribution graph that breaks and heals itself.")
    parser.add_argument("user", type=user_name, help="GitHub user name")
    parser.add_argument("--style", type=style_list, default=["heal"], help="heal, snake, or both as heal,snake (default: heal)")
    parser.add_argument("--seconds", type=loop_seconds, default=int(LOOP), help=f"length of one loop, {SECONDS_MIN} to {SECONDS_MAX} (default: {int(LOOP)})")
    parser.add_argument("--output", default="mendgraph", help="directory for the SVG files (default: mendgraph)")
    args = parser.parse_args()
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        sys.exit("set GITHUB_TOKEN to a token that can read public data")
    calendar = fetch_calendar(args.user, token)
    sizes = {"": calendar, "-small": {"weeks": calendar["weeks"][-SMALL_WEEKS:]}}
    os.makedirs(args.output, exist_ok=True)
    for style in args.style:
        for theme in THEMES:
            for size, weeks in sizes.items():
                path = os.path.join(args.output, f"{style}-{theme}{size}.svg")
                with open(path, "w", encoding="ascii") as handle:
                    handle.write(render(weeks, args.user, style, theme, args.seconds))
                print(path)


if __name__ == "__main__":
    main()
