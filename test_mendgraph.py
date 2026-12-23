import argparse
import datetime
import random
import re
import unittest
import xml.etree.ElementTree as ElementTree

import mendgraph

SVG = "{http://www.w3.org/2000/svg}"
NAMES = list(mendgraph.LEVELS)


def calendar(count_for, days=368, start=datetime.date(2025, 12, 21)):
    weeks = []
    for offset in range(days):
        date = start + datetime.timedelta(days=offset)
        weekday = (date.weekday() + 1) % 7
        if weekday == 0 or not weeks:
            weeks.append({"contributionDays": []})
        count = int(count_for(offset))
        weeks[-1]["contributionDays"].append({
            "date": date.isoformat(),
            "weekday": weekday,
            "contributionCount": count,
            "contributionLevel": NAMES[0 if not count else min(4, 1 + count // 5)],
        })
    return {"weeks": weeks}


def busy():
    rng = random.Random(1)
    return calendar(lambda _: rng.choice([0, 0, 1, 3, 8, 20]))


CASES = {
    "busy": busy(),
    "every day": calendar(lambda _: 5),
    "empty": calendar(lambda _: 0),
    "one day": calendar(lambda offset: 7 if offset == 200 else 0),
    "one huge day": calendar(lambda offset: 5000 if offset == 200 else 1),
    "54 weeks": calendar(lambda offset: offset % 4, days=372, start=datetime.date(2025, 12, 20)),
    "new account": calendar(lambda offset: offset >= 363),
}

CASES |= {f"{case}, small": {"weeks": year["weeks"][-mendgraph.SMALL_WEEKS:]} for case, year in CASES.items()}
SCENARIOS = [(case, style) for case in CASES for style in mendgraph.SCENES]
ACTIVE_SCENARIOS = [(case, style) for case, style in SCENARIOS if mendgraph.Graph(CASES[case]).active]


def scene(case, style, seed=3):
    graph = mendgraph.Graph(CASES[case])
    return graph, *mendgraph.SCENES[style](graph, random.Random(seed))


class RenderTest(unittest.TestCase):
    def test_output_is_a_small_self_contained_svg(self):
        for case, style in SCENARIOS:
            with self.subTest(case=case, style=style):
                for theme in mendgraph.THEMES:
                    svg = mendgraph.render(CASES[case], "octocat", style, theme)
                    ElementTree.fromstring(svg)
                    self.assertLess(len(svg.encode("ascii")), 150_000)
                    self.assertNotRegex(svg, r"<script|<image|<foreignObject|href|@import|\burl\((?!#)")

    def test_first_frame_shows_every_active_day_once(self):
        for case, style in SCENARIOS:
            with self.subTest(case=case, style=style):
                graph = mendgraph.Graph(CASES[case])
                root = ElementTree.fromstring(mendgraph.render(CASES[case], "octocat", style, "dark"))
                hidden = {rect for group in root.iter(f"{SVG}g") if group.get("class") == "o" for rect in group.iter(f"{SVG}rect")}
                shown = [
                    (int(rect.get("x")), int(rect.get("y")), int(re.search(r"\bl(\d)", rect.get("class")).group(1)))
                    for rect in root.iter(f"{SVG}rect")
                    if (rect.get("class") or "").startswith("k ") and rect not in hidden
                ]
                expected = [
                    (mendgraph.LEFT + week * mendgraph.PITCH, mendgraph.TOP + weekday * mendgraph.PITCH, graph.level[week, weekday])
                    for week, weekday in graph.active
                ]
                self.assertCountEqual(shown, expected)

    def test_status_says_healthy_only_when_the_graph_is_complete(self):
        for case, style in ACTIVE_SCENARIOS:
            with self.subTest(case=case, style=style):
                graph, faults, sweeps, _, status = scene(case, style)
                rows, steps = mendgraph.status_rows(graph, faults, sweeps, status, mendgraph.STATUS_TICK[style])
                self.assertEqual(steps[0][0], 0)
                for text, state, up in rows:
                    if text.startswith("healthy"):
                        self.assertEqual((state, up), ("healthy", graph.total))
                    if state == "failed":
                        self.assertLess(up, graph.total)
                self.assertTrue(rows[steps[0][1]][0].startswith("healthy"))
                self.assertTrue(rows[steps[-1][1]][0].startswith("healthy"))

    def test_status_texts_stay_long_enough_to_read(self):
        for case in ("busy", "every day", "one huge day", "54 weeks", "busy, small", "every day, small"):
            for style in mendgraph.SCENES:
                for seed in range(25):
                    with self.subTest(case=case, style=style, seed=seed):
                        _, _, _, _, status = scene(case, style, seed)
                        times = [at for at, _ in status] + [mendgraph.LOOP]
                        self.assertEqual(times, sorted(times))
                        # Both styles open with their closing text, so the two join up across the loop.
                        for (at, text), until in list(zip(status, times[1:]))[1:]:
                            self.assertGreaterEqual(until - at, 2.2, text)

    def test_rolling_update_text_matches_the_blue_week(self):
        graph, _, updates, _, status = scene("every day", "heal")
        starts = [at for at, text in status if text and text.startswith("rolling")]
        for at, (first, _, _) in list(zip(starts, graph.chunks()))[1:]:
            blue = [week for (week, _), update in updates.items() if abs(update.back + mendgraph.POP - at) < 0.05]
            self.assertIn(first, blue)

    def test_fault_is_over_before_the_rolling_update_reaches_the_day(self):
        for case in {case for case, _ in ACTIVE_SCENARIOS}:
            with self.subTest(case=case):
                _, faults, sweeps, _, _ = scene(case, "heal")
                for key, fault in faults.items():
                    self.assertLess(fault.start + mendgraph.FAULT_WINDOW, sweeps[key].start + 0.001)

    def test_most_of_the_graph_is_always_visible(self):
        for case in ("busy", "every day", "54 weeks"):
            for style in mendgraph.SCENES:
                with self.subTest(case=case, style=style):
                    graph, faults, sweeps, _, _ = scene(case, style)
                    events = [*faults.values(), *sweeps.values()]
                    for tick in range(int(mendgraph.LOOP * 10)):
                        down = sum(event.hides and event.start <= tick / 10 < event.back for event in events)
                        self.assertLessEqual(down / len(graph.count), 0.12)

    def test_outage_avoids_a_day_that_holds_most_contributions(self):
        graph = mendgraph.Graph(CASES["one huge day"])
        for seed in range(20):
            outage = mendgraph.pick_outage(graph, random.Random(seed))
            self.assertLessEqual(sum(graph.count[key] for _, key in outage), graph.total * mendgraph.OUTAGE_MAX_CONTRIBUTIONS)

    def test_light_and_dark_show_the_same_scene(self):
        for case, style in ACTIVE_SCENARIOS:
            with self.subTest(case=case, style=style):
                light, dark = (mendgraph.render(CASES[case], "octocat", style, theme) for theme in ("light", "dark"))
                self.assertEqual(re.sub(r"#[0-9a-f]{6}", "", light), re.sub(r"#[0-9a-f]{6}", "", dark))

    def test_chunk_totals_add_up(self):
        for case in CASES:
            graph = mendgraph.Graph(CASES[case])
            self.assertEqual(sum(count for _, _, count in graph.chunks()), graph.total)

    def test_seconds_stretch_every_animation(self):
        slow = mendgraph.render(CASES["busy"], "octocat", "heal", "dark", 60)
        self.assertEqual(set(re.findall(r"animation:\w+ (\d+)s", slow)), {"60"})
        delays = [
            [float(value) for value in re.findall(r"animation-delay:([\d.]+)s", mendgraph.render(CASES["busy"], "octocat", "heal", "dark", seconds))]
            for seconds in (30, 60)
        ]
        for normal, stretched in zip(*delays):
            self.assertAlmostEqual(stretched, normal * 2, delta=0.02)


class TextTest(unittest.TestCase):
    def test_status_fits_the_small_size(self):
        year = calendar(lambda offset: 9999 if offset in (300, 301) else 1000)
        small = {"weeks": year["weeks"][-mendgraph.SMALL_WEEKS:]}
        for style in mendgraph.SCENES:
            root = ElementTree.fromstring(mendgraph.render(small, "octocat", style, "dark"))
            width = float(root.get("width"))
            for text in root.iter(f"{SVG}text"):
                # Common monospace fonts are at most 0.61 of the font size wide.
                self.assertLess(float(text.get("x")) + len(text.text) * 13 * 0.61, width, text.text)


class ArgumentTest(unittest.TestCase):
    def test_user_name(self):
        self.assertEqual(mendgraph.user_name("octo-cat"), "octo-cat")
        for bad in ("", "-a", "a b", 'x"><script>', "a" * 40):
            with self.assertRaises(argparse.ArgumentTypeError):
                mendgraph.user_name(bad)

    def test_style_list(self):
        self.assertEqual(mendgraph.style_list("heal, snake"), ["heal", "snake"])
        with self.assertRaises(argparse.ArgumentTypeError):
            mendgraph.style_list("heal,cat")

    def test_seconds(self):
        self.assertEqual(mendgraph.loop_seconds("45"), 45)
        for bad in ("19", "91", "-30", "3e1", ""):
            with self.assertRaises(argparse.ArgumentTypeError):
                mendgraph.loop_seconds(bad)


if __name__ == "__main__":
    unittest.main()
