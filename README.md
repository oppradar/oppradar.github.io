# Radar by Switchyard

[Radar](https://oppradar.github.io/) is Switchyard's free, live feed of client requests for AI, automation and web agencies. It targets the UK, US, Canada, Australia, New Zealand and Ireland. The collector uses the Python standard library. A small open model runs on the GitHub Actions runner only to write a one-line summary of each lead. Nothing else uses a model: categories, flags, budgets, ranking, filtering and the template opener stay rule-based. No AI credits, sign-in, tracking scripts or client submissions.

## Public site

- The HTML embeds the latest feed and uses local artwork, fonts and icons from assets/. Keep this directory alongside index.html. The DM Sans, Newsreader and three.js licences are included.
- Branding: `assets/switchyard.png` (wordmark), `switchyard-light.png` (for dark surfaces), and `icon-64.png` / `icon-180.png` (the S mark for tabs and home screens) are derived from the original Switchyard artwork. The original files are kept outside the repository.
- Recommended puts high-ticket leads first, then mixes sources and service types. Newest first is chronological. Direct, Marketplaces and Tenders have separate views. Category chips, market, search and filters are shareable in the URL.
- **Pipeline:** visitors can save leads and move them through Saved, Contacted, Won or "Not for me", add private notes and export a CSV. Everything stays in the browser's local storage (`radar.pipeline`, with `radar.saved` kept for older pages). Saved leads keep a short snapshot, so they stay in the pipeline after they leave the feed.
- **Summary:** each card shows one short line in place of the description. Open the lead to read the full excerpt. Set `site.summaries` to false in settings.json to show the original description and skip the model.
- **Lead panel:** each lead opens in a side panel with the brief, cautions, a template opener built from the lead's category and tools (plain text, no AI) and the visitor's optional agency details (`radar.agency`). J and K step through leads.
- **New since your last visit:** leads published after the previous visit get a "New" label and a filter. Reloads within 30 minutes keep the same baseline.
- **Keyboard:** `/` search, `J`/`K` next and previous, `Enter` open, `S` save, `X` not for me, `V` view original, `P` pipeline, `?` shortcuts.
- **Feeds:** feed.json includes all accepted rows before the optional budget filter. feed.xml is an Atom feed of the latest 60. `feeds/<category>.xml` and `feeds/<market>.xml` hold the same for one category or market, listed in `meta.feeds`. Only excerpts are published. Follow the original link to confirm availability and terms.
- **Hero scene:** `assets/scene.js` is a built bundle of `scene/scene.js` with three.js r187. It draws signal rings from the telescope dish and one light per lead from the last 72 hours, and "picks up" leads in turn. It loads after the page, pauses when off screen, and is skipped for visitors who prefer reduced motion or save data. Rebuild it with `sh scene/build.sh` (needs Node; the collector does not).
- Listings expire after 14 days. Tenders also expire at their closing date. Some sources do not report when a project fills. The source status panel reports the last check of each group and the number of listings contributed.

### Deployment and timing

Enable GitHub Pages with GitHub Actions as the source. Run Update feed once on main. For a custom domain set the SITE_URL repository variable. Keep local inputs, private notes and the SQLite database out of Git.

Update feed runs on production changes and targets minutes 06, 21, 36 and 51 UTC. It tests the code, restores the SQLite cache, checks due sources and publishes the static site. After the site is built, the runner writes a one-line summary for each new lead with Qwen2.5-1.5B-Instruct (Apache-2.0) through llama.cpp. The model file is cached between runs, and each lead is summarised once. If the download or the model fails or runs out of time, that step logs the error and the site still publishes. A lead the model does not finish still gets a cleaned title, or a short line from the post when that title is too vague. A tender shows the buyer, value and closing date. Collection honours per-source cooldowns and server retry instructions. A fully failed scan leaves the last successful deployment intact. Check the Actions log for failed queries. A lost cache rebuilds from available results.

On oppradar/oppradar.github.io, Feed watchdog also checks for missed runs. The radar-interval environment has a 15-minute wait timer and no secrets. Each job waits before it gets a runner, checks the age of recent builds, dispatches a missing update and queues one successor. A shared concurrency group serialises the checks. The watchdog does not check out code. To start it manually, run Feed watchdog on main. To pause both mechanisms, disable both workflows and cancel pending runs. The timer guard stops a chain if a job starts too early.

GitHub may queue or delay runs. The target is approximate. Visible tabs check for a newer feed every minute and on return. After 35 minutes without a successful source check the site warns visitors.

### Preview locally

    python3 -m unittest
    python3 radar.py site            # live scan, writes public/index.html
    python3 radar.py demo            # fictional data, writes data/demo/site/index.html

Open the file in a browser. The page works offline because the listings are embedded in it.

### Focus and quality filters

Rules check both the buyer's request and the work being commissioned. Filtering targets seller advertising, review manipulation, unrelated manual work, hardware, games, crypto, agencies recruiting staff for their own clients, employment adverts, contract, staffing and retainer roles (including contract-to-hire and W2, C2C or 1099 work), ongoing or long-term hourly work (a one-off job that quotes an hourly rate stays), repeat listings from staffing firms and large consultancies, and closed or unpaid projects. Only one-off projects are kept. Public tenders are exempt from the contract wording rule, since every tender is a contract. A keyword mentioned in a prohibition or skills footer is insufficient. Community recommendations can qualify without an explicit budget. Some requests and locations remain ambiguous.

Each lead shows the tools it mentions (n8n, Make, Zapier, GoHighLevel, HubSpot, OpenAI, Vapi, WhatsApp and others), its stated budget, and whether it is a direct request from a community board or a marketplace post that means bidding and fees. Every budget size is listed. A stated budget of about $1,000 or more is marked High ticket (high_ticket in feed.json), shown first and collected in the High ticket section (#cat=High%20ticket), with its own feed at feeds/high-ticket.xml. For a range, the middle figure counts, so $250 to $750 counts as $500 and $750 to $1,500 as $1,125. Posts with no stated budget or an hourly rate are never marked High ticket. The conversion to dollars is rough and only drives that filter. Cards show the original figures.

Sections: every lead sits in one section, chosen from its headline: Websites, Online stores, Chatbots & voice, Automation, CRM & sales, AI & integrations, Apps & software, Lead gen and Documents & data. When the headline names several, the more specific one wins, so an AI voice agent that mentions a website files under voice. Other matches still appear as tags. Category chips, counts and the per-category feeds use the section only.

Markets: posts must be in English. Freelancer.com projects are kept only when the client's own country is one of the six above. Other posts are dropped when they name another country or quote rupee, peso or similar budgets. A country label appears when a post names one. Small businesses (trades, salons, clinics, restaurants, agents and so on) can be selected with the small business filter. "Can anyone recommend…" and "we need a new website" posts count as leads even without a budget. On social sources, marketing posts by sellers are dropped.

Sources:

Every source is checked every 15 minutes, apart from rate-limited UiPath (2 hours), tenders (hourly) and two small boards (30 minutes).

* Freelancer.com's official public API: 22 core searches (websites, WordPress, Shopify, landing pages, chatbots, AI receptionists, voice and AI agents, automation, n8n, Zapier, Make, GoHighLevel, CRM, HubSpot, API integration, scraping, OpenAI, Google Sheets automation, booking systems) and 20 more (answering services, virtual receptionists, appointment booking, WhatsApp bots, Twilio, Vapi, Voiceflow, Airtable, Bubble, Webflow, Wix, Squarespace, Calendly, lead follow-up, email automation, Pipedrive, Salesforce, Power Automate, ChatGPT integration, AI voice). Another 94 searches cover specific tools, apps and software, and small-business trades (plumbers, electricians, roofers, dental, salons, restaurants, law firms and more). Each API request can return up to 100 projects before filtering.
* PeoplePerHour's public technology and AI listing pages are supported but off: the site returns empty pages to GitHub's cloud servers, and Radar does not work around blocks.
* Bluesky searches for 28 core buyer phrases and 43 variations such as "need a new website", "looking for a web designer" and "who built your website". No login needed.
* Community boards and feeds including n8n, Make, Bubble, UiPath, Airtable, Zapier, WeWeb, Ghost, Shopify, Webflow, WordPress, Hacker News and Mastodon.
* Discourse Meta's marketplace and Adalo's jobs board, kept only when a post offers payment.
* n8n's "Help me build my workflow", Activepieces' marketplace and Latenode's partner board, kept only when a post offers payment ("happy to pay", "budget is", a price, "looking to hire").
* UK Contracts Finder open notices marked suitable for SMEs, with matching titles and future deadlines. Applicants should verify framework restrictions. Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
* UK Find a Tender open notices (the official OCDS API), with matching titles and future deadlines. A notice that also appears on Contracts Finder or FreeTender is shown once, from the most official copy (the same applies to TED and FreeTender). Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
* Irish contract notices from [TED](https://ted.europa.eu/), the EU tenders journal, through its anonymous search API, kept when the title is website, CRM, chatbot, app or automation work. Titles are shortened and descriptions trimmed. Data: TED (ted.europa.eu), reused under its legal notice.
* [FreeTender](https://freetender.net/developers) public JSON feeds for IT in all six markets and professional services in the UK. Only matching projects with a named buyer and a closing date are eligible. Grants, market research and stated values above one million in the original currency are excluded. Where the publisher supplies only a calendar date, Radar uses midnight UTC for age calculations. Check the original notice before bidding.
* Reddit remains off pending approved access. X, LinkedIn and Facebook are outside the public feed.

### Post a project (businesses)

Businesses can post a request through Switchyard's Google Form. A person checks each request and copies the approved ones, in their own words, into a separate **Public** tab, which is published as CSV. The `switchyard` source reads that tab every 15 minutes. These leads appear first, under **Posted on Switchyard**, and agencies reply by email to Switchyard, which forwards up to 5 replies to the business.

* The Public tab may only have these columns: Ref, Date, Needs, Business, Town, Country, Budget, Timescale, Details, Status, Replies. Any other column, such as a name, email or phone number, stops the import. Emails, phone numbers and links in Details are removed.
* Set Status to `full`, `closed` or `filled`, or set Replies to the cap, to close a request. Deleting the row takes it off at the next check.
* Nothing shows on the page until `post.form` (a Google Forms link) and `post.relay` (the reply address) are set in `settings.json`, and the source's `url` is the sheet's published CSV link.
* A link such as `/?brief=SY-0001` opens that request, and `#post` opens the form section.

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

The monitor checks the inbox and schedule roughly once a minute. Feeds run every 5 to 60 minutes or less often on errors. It honours Retry-After and saves cooldowns in SQLite. Use settings.json to adjust queries, age windows or thresholds. Set enabled to false on a source to disable it. Add a permitted RSS or Atom feed with a distinct name, for example:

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
