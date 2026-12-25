# Snapshot Pantry

Your database just died. How much do you get back? That depends on what you were doing every night before it happened.

**[What's left in the pantry?](jars/)** has 31 jars, one for each day of real earthquakes in October 2026. Pick your backup habits, pick a disaster, and see which jars are still full.

![Changing backup habits and seeing which days of records survive](docs/images/jars.webp)

Download [`jars/index.html`](jars/index.html) and open it. There's nothing to install.

Two things people get wrong:

- **A second live database isn't a backup.** It's great when a disk dies. When someone deletes everything by mistake, it copies the mistake right away.
- **A copy you haven't tested might not open.** Then you're back to the one before it, if there is one.

Every answer on the page was tried on a real PostgreSQL database. It was filled with these records, wrecked four ways at three different times, and brought back with every mix of habits. All 384 results match.

## Try it on a real database

The repo also has an app that makes a real PostgreSQL copy, deletes some records, and lets you go back to the moment right before. You can also damage a copy first and watch the restore fail safely.

![A restore that brought the deleted records back](docs/images/restored.jpg)

You need Python 3.11 or newer, Node 24 or newer, and Docker.

```sh
python scripts/bootstrap.py
npm ci
npm run build
python scripts/seed_demo.py --workspace .runtime/demo
python -m pantry.server --workspace .runtime/demo --port 8924
```

Then open <http://127.0.0.1:8924>. The fourth command makes one copy and six restores to look at, including three that fail on purpose.

Each job runs in its own container with no network. A restore only counts if every record matches what was there at that moment.

<details>
<summary>Good to know</summary>

- The page assumes you notice the problem right away. If a mistake sits for weeks, you need copies that go back that far.
- In the tests, the second database and the list of changes were fully caught up. On a slow connection they can be a few seconds behind.
- This is for learning and practice. It isn't a backup service.
- Some of the records are quarry blasts and ice quakes, since the list has everything the sensors reported.

</details>

More: [how it works](docs/ARCHITECTURE.md), [running it](docs/RUNBOOK.md), [what was tested](docs/VALIDATION.md), [sources and licences](docs/SOURCES.md). An older app for copies of files is in [legacy](legacy/README.md). Earthquake records are from the U.S. Geological Survey.
