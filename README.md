# Opportunity Radar

A free public website of client leads for AI and automation agencies in English-speaking markets: small businesses and people in the US, UK, Canada, Australia, New Zealand and Ireland asking for a website, an AI receptionist or chatbot, a CRM or GoHighLevel setup, or a workflow automated. Python scripts run on GitHub Actions every 15 minutes, read public sources, keep the requests and publish a static page at https://oppradar.github.io. No AI models are called, so there are no AI credits to spend. Visitors need no account. There is no server, database host, cookie or tracker.

## Public site

What gets published, in the public folder:

* index.html: the page, with search, use-case categories, time window, sort (newest, best leads, biggest budget) and filters (hide small jobs, budget stated, direct requests only). Filters are kept in the address so a view can be shared.
* feed.xml: an Atom feed of the newest 60 listings, for RSS readers.
* feed.json: every listing, for anyone who wants to build on it.

Each lead has a title, a short excerpt, use-case categories, tools mentioned, budget, signals and cautions, and a link to the original post. Author names are not republished. Listings older than 14 days drop off.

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

A post is kept only when someone wants to pay for work and the post matches at least one automation use case. These are the page's categories: Chatbots & voice agents, Workflow automation, CRM & sales, AI agents & integrations, Lead gen & scraping, and Documents & data. Manual services are dropped unless the post asks to automate them: data entry, virtual assistants, appointment setters, cold calling, video editing, design, AI-training panels. So are sellers advertising themselves, salaried or full-time roles, internships, unpaid or equity-only work, closed posts and risky requests.

Each lead shows the tools it mentions (n8n, Make, Zapier, GoHighLevel, HubSpot, OpenAI, Vapi, WhatsApp and others), its stated budget, and whether it is a direct request from a community board or a marketplace post that means bidding and fees. By default the page hides jobs whose stated budget is under about $250 (site.min_budget_usd in settings.json). Posts with no stated budget or an hourly rate stay visible. The conversion to dollars is rough and only drives that filter. Cards show the original figures.

Markets: posts must be in English. Freelancer.com projects are kept only when the client's own country is one of the six above. Other posts are dropped when they name another country or quote rupee, peso or similar budgets. A country label appears when a post names one. Small businesses (trades, salons, clinics, restaurants, agents and so on) get a "Small business" label. "Can anyone recommend…" and "we need a new website" posts count as leads even without a budget. On social sources, marketing posts by sellers are dropped.

Sources:

* Freelancer.com's official public API, searched for websites, WordPress, Shopify, landing pages, chatbots, AI receptionists, voice and AI agents, automation, n8n, Zapier, Make, GoHighLevel, CRM, HubSpot, API integration, scraping, OpenAI, Google Sheets automation and booking systems.
* Bluesky search for buyer phrases such as "need a new website" and "looking for a web designer". No login needed.
* The Make, n8n, Bubble and UiPath hire boards, and Mastodon #hiring, #fedihire and #freelance.
* Reddit, built in but off until Reddit approves API access. See "Reddit" below.

Not covered: X needs its paid API ($0.005 per post read, with a spending cap); it can be added later. LinkedIn and Facebook groups offer no permitted automated access. GitHub bounties, Hacker News, WordPress jobs, Streamlit and the AI-training feed are switched off in settings.json.

### Reddit

The scheduled job searches small-business subreddits (r/smallbusiness, r/sweatystartup, r/UKsmallbusiness, r/AusSmallBusiness, r/Contractor, r/HVAC, r/Plumbing, r/realtors, r/Dentistry and others) and reads r/forhire, r/hiring, r/n8n, r/zapier and r/gohighlevel through Reddit's official API. It stays off until three settings exist:

1. At reddit.com/prefs/apps create a "script" app (redirect URI http://localhost:8080) and request API access if Reddit asks. Describe the use: non-commercial, read-only, public posts, title plus short excerpt plus link, kept 14 days.
2. Save the keys as repository secrets. Each command asks for the value:

       gh secret set RADAR_REDDIT_CLIENT_ID -R oppradar/oppradar.github.io
       gh secret set RADAR_REDDIT_CLIENT_SECRET -R oppradar/oppradar.github.io

3. Set the identifier Reddit requires, with your Reddit username:

       gh variable set RADAR_REDDIT_USER_AGENT -R oppradar/oppradar.github.io --body "web:oppradar:1.0 (by /u/YOUR_USERNAME)"

The next run picks Reddit up automatically.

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
