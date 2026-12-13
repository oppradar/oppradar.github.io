# Opportunity Radar

A free public website that lists fresh paid requests for AI, automation, data and code work. Python scripts run on GitHub Actions every 15 minutes, read public sources, rank what they find and publish a static page to GitHub Pages. No AI models are called, so there are no AI credits to spend. Visitors need no account. There is no server, database host, cookie or tracker.

## Public site

What gets published, in the public folder:

* index.html: the page, with search, categories, time window, sort and filters. Filters are kept in the address so a view can be shared.
* feed.xml: an Atom feed of the newest 60 listings, for RSS readers.
* feed.json: every listing, for anyone who wants to build on it.

Each listing has a title, a short excerpt, detected categories, amount mentions, signals and cautions, and a link to the original post. Author names are not republished. Listings older than 14 days drop off.

### Deploy it (one time, free)

1. Create a public GitHub repository and push this folder to it. The .gitignore keeps data/, public/, GROK.md and Preview.html out of the repository. Public repositories get free Actions minutes and free Pages hosting.
2. In the repository, open Settings, then Pages, and set Source to GitHub Actions.
3. Open the Actions tab, choose Update feed and click Run workflow. The site appears at https://YOUR-NAME.github.io/REPO-NAME/ after the first run.

The workflow in .github/workflows/update.yml then runs every 15 minutes. It runs the tests, restores the previous SQLite store from the Actions cache, collects new posts, and deploys the site. The cache keeps listings and per-source cooldowns between runs. If the cache is evicted, the next run starts fresh and rebuilds over the following hours. The workflow uses the token GitHub provides to every run for GitHub's search API. You add no secrets.

Things to know:

* GitHub may start scheduled runs late during busy periods.
* GitHub turns off scheduled workflows in a public repository after 60 days with no commits. Push any commit, or re-enable the workflow in the Actions tab, to resume it. The page shows a warning when its data is more than three hours old.
* For a custom domain, set it in Settings > Pages and add a repository variable named SITE_URL with the full address, so the feed links use it.

### Preview locally

    python3 -m unittest
    python3 radar.py site            # live scan, writes public/index.html
    python3 radar.py demo            # fictional data, writes data/demo/site/index.html

Open the file in a browser. The page works offline because the listings are embedded in it.

### Focus and quality filters

A post is kept only when it looks like someone wants to pay for work and it mentions an AI, automation, data or code skill. These are dropped: sellers advertising themselves, salaried or full-time roles, internships, unpaid or equity-only work, closed posts, risky requests (credential, exam or fake-review work), $0 placeholders, and GitHub bounties without a cash amount or paid in tokens. Mastodon hashtag posts must also mention freelance, contract, gig or similar. Each GitHub repository is capped at three listings so a single repository cannot flood the page.

Sources: Freelancer.com's public skill feeds (AI, chatbots, LLMs, machine learning, n8n, Zapier, automation, Python, scraping, APIs, data and spreadsheets), Make, n8n, Bubble, Streamlit and UiPath job boards, WordPress jobs, GitHub bounty labels, Mastodon #hiring, #fedihire and #freelance, Hacker News "Seeking freelancer" comments, and RemoWork's AI-training feed, shown in its own category. Bluesky's public search now needs a login, so it is turned off in settings.json. Edit settings.json to add or turn off sources. Only add public HTTPS feeds you are allowed to read.

## Local sprint tool

Everything below describes the original local reader, which still works alongside the site.

## Start

Use macOS or Linux with Python 3.9+ and internet access. There are no packages to install. Extract the ZIP first. On a Mac, open Start.command or run the commands below from the extracted OpportunityRadar folder. For a Linux bot host, use the same Python commands.

    python3 -m unittest
    python3 radar.py watch --hours 48

Keep the process running on an awake machine. The first scan starts immediately. Open data/out/index.html locally after the scan and refresh the page for updates. On Linux you can copy the generated HTML to another machine privately. Ctrl+C stops the monitor. A new watch command starts a new duration and keeps saved decisions. Only run one watcher for a given data folder.

For a single scan use python3 radar.py scan. It respects existing cooldowns. For a network-free preview use python3 radar.py demo and open data/demo/out/index.html. Demo records never enter the real queue.

## Read the results

* Priority shows recent requests with payment language and a score of at least 60.
* Review includes plausible buyers with less evidence or an unclear budget.
* Watchlist keeps older, conditional, very small, longer-term and onboarding-heavy opportunities separate. An urgent delivery date says nothing about when the buyer pays.
* Feed status shows successful queries, the last response and the next check. Zero healthy queries means online coverage is unavailable. Existing results may remain visible during failures. Always check the original listing.

Scores are sorting aids. The basic 15 points increase with recency (up to 19), relevant skills (14), amount mentioned (18) or pay language (10), urgency (13), small scope (7), low reply count (4) and fast payment language (10). Busy threads lose 10. Maximum 100. A price may refer to a rate, a range or an unrelated figure. No exchange rates or payout predictions are assumed. Check location, brief, remaining competition, acceptance criteria, permitted AI use, fees, settlement and buyer identity manually.

## Sources

The default schedule checks the sources listed under Public site. Only the latest result page per query is read. Search access varies. Public endpoints may throttle, block unauthenticated requests or change shape. No bypasses are attempted. Three recent new forum topics per board can get their original text fetched in each scan. Posts without full details may only show a preview. n8n locks replies on hiring posts, so use the application instructions in the original listing.

The monitor checks the inbox and schedule roughly once a minute. Feeds run every 5 to 30 minutes or less often on errors. It honours Retry-After and saves cooldowns in SQLite. Use settings.json to adjust queries, age windows or thresholds. Set enabled to false on a source to disable it. Add a permitted RSS or Atom feed with a distinct name, for example:

    {"name":"My alerts","kind":"rss","url":"https://example.org/jobs.xml","minutes":30}

For a buyer-only job board add "buyer_board":true. For slower channels add "secondary":true. Only configure trusted public HTTPS feeds. Do not add credentials or secret URLs.

## Local imports

Only import material you have permission to process. The default run creates data/inbox. Write a UTF-8 CSV with column headers or a JSONL file containing one object per line. Use unique file names and rename completed files from .tmp to .jsonl or .csv. A complete example with fictional details follows. Use real post times with timezone offsets, not discovery times.

    {"source":"Community","url":"https://example.org/post/42","published":"2026-12-13T18:15:00Z","title":"Need Excel help today","text":"£550 for a one-off reporting job. Payment on delivery.","replies":2}

Required fields are source, url (HTTPS), published (ISO 8601, epoch seconds as a JSON number, or an RSS date), and at least one of title or text. Replies are optional. Do not include private DMs, account tokens or client files. Files with invalid records stay in the inbox for correction. Valid rows can be processed again without creating duplicate IDs. Run python3 radar.py refresh for an immediate local import without network access.

## Optional social searches

The simplest route is to use your existing permitted search connectors with the query list in data/out/searches.json, then send results to the inbox. LinkedIn and community sources are import-only. No bots or connectors are provisioned by these scripts.

There is a separate, opt-in API reader for approved accounts. It never runs from the watcher. Keep tokens in the process environment, outside the files. Each invocation makes one request. Its results enter the inbox.

* X requires RADAR_X_BEARER. The command python3 social.py x --allow-paid-read performs one potentially billable recent search for up to ten posts. Check developer pricing and spending controls first. Do not schedule it if the budget is zero.
* Reddit requires approval for the intended use, a current RADAR_REDDIT_TOKEN and a descriptive RADAR_REDDIT_USER_AGENT. The command python3 social.py reddit --approved-access reads up to 100 recent submissions from four job communities. The caller manages token renewal. Only use it if the applicable access, retention and data handling terms allow your workflow.

## Storage and decisions

data/out/queue.jsonl contains new priority and review records. watch.jsonl contains the watchlist. leads.jsonl includes all open results, including shortlisted records. status.json records query health and counts. Files are snapshots and can be empty. IDs are stable hashes of normalised URLs. Identical long post bodies are collapsed in the report. Similar paraphrases can still appear twice.

    python3 radar.py mark LEAD_ID shortlisted
    python3 radar.py mark LEAD_ID dismissed
    python3 radar.py mark LEAD_ID new

Other stages are contacted, won and lost. Use the 16-character ID printed in the dashboard. Shortlisting removes a lead from the new queue. Dismissed, contacted, won and lost items leave the dashboard. These commands only record local decisions. They have no external effects.

Keep data private. SQLite drops records beyond the longer of 7 days or the configured watch window on refresh. The original processed inputs stay in data/processed until you remove them. Remove imports and cached records as required by the source. Listings can close or change before they expire. The monitor samples the latest results and does not reverify every item. Use a fresh --data directory for an independent run. Exit status 2 means no successful configured online queries for a scan, or an inbox error. Watch mode retries automatically.

## Reference links

[Make](https://community.make.com/c/hire-a-pro/hire-help/74) · [n8n policy](https://community.n8n.io/t/jobs-category-update/323708) · [Bubble](https://forum.bubble.io/c/jobs-freelance/13) · [GitHub search](https://docs.github.com/en/rest/search/search) · [Bluesky](https://docs.bsky.app/docs/api/app-bsky-feed-search-posts) · [HN](https://hn.algolia.com/api) · [WordPress](https://jobs.wordpress.net/job_category/development/) · [RemoWork](https://remowork.life/job-feeds) · [X pricing](https://docs.x.com/x-api/getting-started/pricing) · [Reddit](https://developers.reddit.com/docs/guides/faq)
