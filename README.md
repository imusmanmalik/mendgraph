# mendgraph

Your GitHub contribution graph, but things break in it and it heals itself.

<picture>
  <source media="(min-width: 601px) and (prefers-color-scheme: dark)" srcset="https://imusmanmalik.github.io/mendgraph/heal-dark.svg">
  <source media="(prefers-color-scheme: dark)" srcset="https://imusmanmalik.github.io/mendgraph/heal-dark-small.svg">
  <source media="(max-width: 600px)" srcset="https://imusmanmalik.github.io/mendgraph/heal-light-small.svg">
  <img alt="Contribution graph where days fail and grow back, followed by a rolling update across all weeks" src="https://imusmanmalik.github.io/mendgraph/heal-light.svg">
</picture>

Think of the graph as a cluster. Every week is a node and every day is a workload. A block of days fails and heals from the edges in, a few random days fail and get replaced, then a rolling update walks through the whole year without taking anything down. The status line underneath reports real numbers from your graph while it happens. After 30 seconds (you can change that) everything is back where it started, and it always starts and ends with your complete graph.

The outage picks a new spot every day.

There's a second style, for people who'd miss the snake. It eats your year month by month and the days grow back behind it.

<picture>
  <source media="(min-width: 601px) and (prefers-color-scheme: dark)" srcset="https://imusmanmalik.github.io/mendgraph/snake-dark.svg">
  <source media="(prefers-color-scheme: dark)" srcset="https://imusmanmalik.github.io/mendgraph/snake-dark-small.svg">
  <source media="(max-width: 600px)" srcset="https://imusmanmalik.github.io/mendgraph/snake-light-small.svg">
  <img alt="Contribution graph with a snake that eats days, which grow back behind it" src="https://imusmanmalik.github.io/mendgraph/snake-light.svg">
</picture>

## Put it on your profile

You need the repository that holds your profile README, the one named after your user.

1. In that repository open Settings, then Pages, and set the source to GitHub Actions.
2. Copy [examples/profile.yml](examples/profile.yml) to `.github/workflows/mendgraph.yml`.
3. Run the workflow once from the Actions tab. After that it runs every night.
4. Add this to your README and replace every `USER` with your user name.

```html
<picture>
  <source media="(min-width: 601px) and (prefers-color-scheme: dark)" srcset="https://USER.github.io/USER/heal-dark.svg">
  <source media="(prefers-color-scheme: dark)" srcset="https://USER.github.io/USER/heal-dark-small.svg">
  <source media="(max-width: 600px)" srcset="https://USER.github.io/USER/heal-light-small.svg">
  <img alt="GitHub contribution graph of USER" src="https://USER.github.io/USER/heal-light.svg">
</picture>
```

Phones get the `-small` files, which show the last 22 weeks. A full year on a phone screen shrinks the text to something nobody can read.

A repository has one Pages site, and each deployment replaces it. If yours already serves something else, add the mendgraph step to that workflow and write into its output directory.

## Options

| Input | Default | What it does |
| :-- | :-- | :-- |
| `style` | `heal` | `heal`, `snake`, or both as `heal,snake` |
| `seconds` | `30` | Length of one loop, from 20 to 90. Raise it if the text goes by too fast for you, motion and text slow down together |
| `user` | owner of the repository | Whose graph to draw |
| `output` | `mendgraph` | Directory for the files, named like `heal-dark.svg` and `heal-dark-small.svg` |
| `token` | the job's own token | Only reads public data, so you don't need a personal token |

It also runs on your machine. Python 3.9 or newer is enough, there's nothing to install.

```bash
GITHUB_TOKEN=$(gh auth token) python3 mendgraph.py octocat --style heal,snake
```

## What it can touch

A profile README shows whatever its images show, so it matters who can change them. The job that draws the graph can only read. A second job publishes it with GitHub's own `deploy-pages` action, and neither job can write to your repository. The tool is one Python file that uses only the standard library, short enough to read before you trust it. Tags can move, so pin the action to a commit if you want the strict version.

The SVG has no scripts and loads nothing from outside. It holds still for people who turned on reduced motion.

## License

MIT
