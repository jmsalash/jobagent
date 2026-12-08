# Jobagent

A local job-search assistant. Give it your CV once, and it:

- builds a **career record**: one Markdown file holding everything you have done, which
  you can read and edit;
- runs **saved searches** across job boards and scores every ad against your record;
- writes a **tailored CV and cover letter** for any job ad, from your full record rather
  than a fixed two-page CV, and has two reviewers check them before you see them:
  one for fit, one for claims your record does not support;
- tracks what you have sent.

Everything runs on your machine. Your data stays in a local `data/` folder.

## What you need

- [Claude Code](https://docs.claude.com/en/docs/claude-code), installed and logged in.
  Jobagent uses it for every model call, so a Claude subscription or API access is
  required.
- Python 3.11 or newer.
- LibreOffice (optional but recommended): used to export PDFs and to keep each CV to the
  length of your template. Without it you get Word files only.

## Getting started

```bash
git clone <this repository> jobagent
cd jobagent
claude
```

When Claude Code starts in this folder, Jobagent starts too and opens in your browser at
http://127.0.0.1:8765. The first start installs its Python dependencies, which takes about
a minute.

The first time, you are asked for your current CV (PDF, Word or text) and anything it
leaves out. Add as much as you can: projects, numbers, tools, results. Jobagent turns it
into your career record, which you review and save. If your CV is a Word file you can
also tick **Use this file's design for my CVs** to keep its fonts, colours and header;
otherwise CVs use a plain standard design. Either can be changed later under
**Settings → CV design**. Then either:

- set up a **search** to have job ads found and scored for you, or
- start a **New application** by pasting a single job ad or link.

You can also start it without Claude Code running: `./scripts/start.sh`.

## How CVs are made

Every application can be made at one of three levels, chosen next to the button that
starts it:

- **Quick**: picked from your phrase bank by a small, fast model. About a minute.
- **Balanced** (default): picked from the phrase bank, with the headline and summary fitted
  to the ad and one review.
- **Best**: written fresh from your whole career record by the strongest model and
  reviewed twice. A few minutes.

The phrase bank is written once, the first time you use Quick or Balanced (a few minutes),
and every phrase in it is checked against your career record. Quick and Balanced can only
use approved phrases, so they cannot invent experience.

## Languages

Keep one master CV, in whatever language you like. Every CV and letter is written and
reviewed in that language, against your record. When an ad is in another language, the
finished CV and letter are translated into it as the last step: formatting kept, every
number checked, and the CV held to the master's page count (a more concise translation
first, then the lowest-priority bullets, from the translation only). A copy in your
master's language is kept beside it. Each application has a **CV and letter language**
choice ("As the ad" by default); changing it translates the finished pack without
writing it again. Fixed translations for your titles or headings go in your writing rules.

## Applying for you (optional)

Install the browser add-on with `pip install -e '.[browser]'`. It uses your Google Chrome if
you have it; otherwise run `playwright install chromium` once.

On a finished application, **Fill in the form** opens the ad in a browser window and fills
the employer's form from your CV, cover letter, career record and standard answers. The
browser has its own profile inside `data/`, so sign-ins are remembered and nothing from your
everyday browsing is visible to it.

What it may do on its own is set in **Settings**, and enforced in code, not left to the model:

- **Register for me** (off by default): creates new accounts with your email and your one
  generic password, the only password jobagent keeps (in your system keychain, never in its
  files). The model never sees it; the code types it.
- Sites where you already have an account are yours to sign in to, in jobagent's window,
  which remembers you for next time. jobagent never registers there and keeps no password for
  them; a site that answers "this email already has an account" is marked as yours.
- Submitting is your choice per job: **Fill in the form** stops before Submit; **Fill in and
  submit** sends it too; after a fill that stopped, **Submit it now** sends the form you have
  checked. A sent application is filed as sent.
- Equality questions get "prefer not to say" (or are left to you); salary, notice period and
  right to work use your standard answers, or are left to you when empty.
- Accounts that need email verification wait in Pending, marked "Verify your account".
- LinkedIn Easy Apply is never automated: jobagent has the CV, letter and answers ready and
  you click through.

**LinkedIn**: **Find jobs on LinkedIn** (on Matches and New application) opens LinkedIn's own
job search in jobagent's browser window. Sign in there if asked; you stay signed in unless
you turn that off in Settings. Search as usual: every job card and the job you have open get
a **+ jobagent** button that sends that job here to be scored, and it then shows under Pending.
jobagent never searches or browses LinkedIn by itself.

The same browser also reads ads from sites that turn away plain requests.

## Your data

Everything personal lives in `data/` (git-ignored):

| Path | What it is |
| --- | --- |
| `data/career.md` | Your career record. Every CV, letter and score is written from it. |
| `data/writing-rules.md` | Your rules for generated text, added to every prompt that writes. Phrases listed under `## Never write` are refused wherever they appear. |
| `data/cv/cv-template.docx` | Your CV template: its layout, header, job titles, dates and education are kept as they are in every generated CV. Built in the standard design from your career record, or your own Word file (Settings → CV design). Your own file needs an experience heading (such as Experience) and each role's dates as a range (Jan 2020 – Present, 2018 – 2021); summary, skills and education headings are used when present, other sections are kept as they are, and single-column layouts only (no tables); a file that doesn't fit is refused with the reason. The template it replaced is kept as `previous-template.docx`. Optional `cv-template-UK.docx` / `cv-template-EU.docx` variants are used for UK or EU jobs. |
| `data/phrase-bank.json` | Approved wording written once from your career record, which Quick and Balanced CVs are assembled from. Rebuilt from My career when your record changes. |
| `data/jobagent.db` | Searches, jobs and applications. |
| `data/output/` | Generated CVs and letters. |

## Settings

Put these in a `.env` file in the repository root, or set them in your environment.

| Variable | Default | Purpose |
| --- | --- | --- |
| `JOBAGENT_DATA` | `./data` | Where your data lives. |
| `JOBAGENT_PORT` | `8765` | Port for the local web app. |
| `JOBAGENT_MODEL` | `opus` | Model for analysis, scoring and writing. |
| `JOBAGENT_FAST_MODEL` | `sonnet` | Model for cover letters and for fitting a Balanced CV's summary to the ad. |
| `JOBAGENT_REVIEW_MODEL` | `haiku` | Model for the reviews and for picking phrases from the phrase bank. |
| `JOBAGENT_SEARCH_MODEL` | `haiku` | Model that reads and scores the ads saved searches find. |
| `JOBAGENT_EFFORT` | `low` | How hard the models think (`low`, `medium`, `high`, `xhigh`, `max`, or `default` for the model's own choice). Hidden reasoning is most of what a CV costs. |
| `JOBAGENT_EFFORT_<STAGE>` | | Overrides it for one stage: `WRITE`, `FAST`, `REVIEW` or `SEARCH`. |
| `JOBAGENT_SEARCH_CONCURRENCY` | `4` | How many ads a search scores at once. |
| `JOBAGENT_ONDEMAND_CONCURRENCY` | `3` | How many CVs can be generated at once. |
| `JOBAGENT_SCHEDULER` | on | Set to `0` to stop scheduled searches from running. |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | | Enables the Adzuna job source. |
| `REED_API_KEY` | | Enables the Reed job source. |
| `JOBSERVE_SHID` | | Enables the JobServe job source. |

Sources without credentials are skipped; the others still work.

## Development

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q
```

The web interface is React and Vite, in `jobagent/web/frontend`. A built copy ships in
`jobagent/web/static/dist`; after changing the interface, run `npm install` and
`npm run build` in that folder.

## Licence

MIT. See [LICENSE](LICENSE).
