# Verbatim

I built a job application helper that runs on your own computer. Your name, dates and links go into forms exactly as you wrote them, and nothing is sent until you press the button.

![Verbatim filling a job application](docs/hero.gif)

More of my work: [raysums.com](https://raysums.com)

## Quick start

Finds jobs that fit you, tailors your resume and cover letter, and fills
application forms with your facts exactly as you wrote them. It never
submits anything. Everything runs on your own computer.

**Needs:** a Claude Code plan, or an API key from Anthropic, OpenAI or
Google, or a local model. Chrome, Arc or Brave. A Mac, or Linux. Not
Windows yet.

Open Terminal and paste:

```bash
git clone https://github.com/raymondsums/verbatim.git && cd verbatim && ./setup
```

Setup gets its own Python, checks your AI model, starts Verbatim (and
starts it again whenever you log in), and opens the setup page in your
browser. Run it again any time; it keeps your files.

With Claude Code, Verbatim runs the Claude Code app you installed and signed
in to yourself, on your own plan. It never sees or stores your Claude login.

### Your first application

1. **Setup page.** Pick your AI model and press Test connection. Drop in
   your resume (or skip it and add it later), check each part, then say
   what job you want. You get your first matches in a few minutes.
2. **Add the extension.** The setup page links to the steps, with pictures.
3. **Pick a job** on your job board and press Tailor for a resume and
   cover letter made for it.
4. **Open the application.** Press Autofill in the Verbatim panel. Check
   every field, answer what it flags, and submit it yourself.
5. **Press Log it.** The application goes on your list, with its status.

Something not working? Open `http://localhost:5053/setup/check`. Each red
line says how to fix it.

To update: `./update`. To remove Verbatim: `./uninstall` (it asks before
deleting your data, and keeps a copy unless you say delete).

`./setup --no-login` starts Verbatim without starting it at login, and
`./setup --port 5070` uses another port.

The rest of this page is how it works, and how to set it up by hand.

## How it works

A job application helper that runs on your own computer. It tailors your
resume and cover letter to a posting, fills application forms from a
Chrome extension, offers the answers you wrote last time, keeps a list
of where you applied, and runs spoken mock interviews with follow-ups and
a coach.

The idea it is built on: your facts go in **exactly as you wrote them**.
Your name, phone, links, dates and work status come from a file you fill
in, character for character. The AI never sees them, so it can never
round "6 years" to "5+". Longer answers are matched to ones you wrote
before and shown to you; nothing goes into a form until you press the
button. Anything it cannot identify is flagged rather than guessed.
Salary, demographic and work authorization questions are always yours to
answer. **It never submits anything.**

```
Chrome extension
      |  http://localhost:5053
      v
Verbatim server (Python, on your computer)
      |-> your AI         (Claude Code, the Anthropic API, OpenAI, Ollama...)
      |-> notes/          (your saved answers and stories, plain Markdown)
      |-> data/           (your application list and job board)
```

## What you need

- Python 3.9 or newer (`python3 --version`)
- Chrome, or a Chrome-based browser (Arc, Brave, Edge)
- An AI, one of:
  - **Claude Code** (the default). Uses your Claude plan, no API key.
  - An **Anthropic API key**.
  - Anything that speaks the **OpenAI chat API**: OpenAI itself, or a
    model running on your own computer with Ollama or LM Studio.
- Optional: Google Chrome installed, for making PDFs. Without it you still
  get Markdown and text versions.

## Setup with a coding agent

`./setup` and the setup page are the easy way (see Quick start). On
Windows, or if you would rather, open this folder in Claude Code (or
another coding agent) and paste the whole of
[SETUP_PROMPT.md](SETUP_PROMPT.md) into it. It checks your setup,
installs everything, asks for your details, and walks you through the
extension. The steps below are the same thing by hand.

## Setup by hand

### 1. Install

```bash
cd verbatim
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Pick your AI

The setup page (`/setup/model`) does this with a Test connection button.
By hand, copy the settings file:

```bash
cp .env.example .env
```

Then set `LLM_PROVIDER` in `.env`:

- **Claude Code** (`LLM_PROVIDER=claude-cli`, the default). Install it from
  https://claude.com/claude-code, run `claude` once in a terminal and sign
  in. Verbatim finds it on its own. If it cannot, set `CLAUDE_BIN` to the
  output of `which claude`.
- **Anthropic API** (`LLM_PROVIDER=anthropic`). Set `ANTHROPIC_API_KEY`.
  A key in the environment also makes Claude Code bill that key instead
  of your plan; the setup page saves its key under its own name to avoid
  that.
- **OpenAI, Ollama or LM Studio** (`LLM_PROVIDER=openai-compatible`). Set
  `LLM_BASE_URL` and `LLM_MODEL`, plus `LLM_API_KEY` for OpenAI. There are
  examples for each in `.env.example`. Small local models work, but
  tailoring and drafting are noticeably better with a large model.

### 3. Add your details

```bash
cp profile.example.json profile.json
cp content/master.example.md content/master.md
cp -r notes.example notes
```

- **`profile.json`** holds your facts: name, contact details, links,
  education, past jobs. Forms are filled from it word for word, so check
  it carefully. Leave the work authorization, sponsorship and EEO fields as
  `null` and those questions will be flagged for you every time instead
  of answered.
- **`content/master.md`** is everything tailoring writes from: your real
  bullets, numbers and projects. It only reorders and rewords what is
  here, so the more you put in, the better the results. A thin file gets
  you generic prose.
- **`notes/`** is a plain folder of Markdown files. Your saved answers and
  your story bank build up here as you use Verbatim. You can edit them by
  hand. Delete the example story once you have your own.

Optional extras:

- `content/motivation.md` (copy `content/motivation.example.md`): why you
  are looking, in your own words. Used for "why this company" answers.
- `content/resume.html`: your own resume as an HTML page. When it exists,
  tailoring edits that page instead of writing a new resume, so your
  layout stays the same.
- `resume_pdf` in `profile.json`: the PDF the extension attaches when there
  is no tailored one.

### 4. Start the server

```bash
python3 server.py
```

Open http://localhost:5053. If you see the Verbatim page, it works. Keep
this terminal open while you use it. To use another port, set `PORT` in
`.env` and use the same address in the extension.

### 5. Load the Chrome extension

The extension is not in the Chrome Web Store, so you load it by hand:

1. Go to `chrome://extensions` (Arc: `arc://extensions`, Brave:
   `brave://extensions`, Edge: `edge://extensions`).
2. Turn on **Developer mode** (top right).
3. Click **Load unpacked** and choose the `extension` folder inside this
   folder.
4. Pin Verbatim from the puzzle piece icon so you can see it.
5. Click the Verbatim icon, open **Settings**, check the server address
   (`http://localhost:5053` unless you changed the port) and press **Save
   and test**. It should say the server is answering.

## First use

1. On the Verbatim page, open **Tailor**, paste a job description or a
   link, and make a resume and cover letter. Read the notes it gives you;
   they list anything the posting asks for that your master file does
   not cover.
2. Open a job application in Chrome. Click the Verbatim icon and press
   **Open panel**, or use **Alt+Shift+F** to fill the form. Fields it is
   sure of are filled from your profile. Fields it will not answer are
   flagged in amber for you.
3. For longer questions, the panel shows your past answers and can draft a
   new one from your material. You edit it, then insert it.
4. After you submit, press **Log it** in the panel. The application goes
   into your list (the **Jobs** page, Applied) and your answers are saved
   to `notes/Application Answers.md` for next time.

## Set up the job board

The **Jobs** page can watch company job boards for roles that fit you.

The setup page does all of this for you: its job step writes your titles,
cities and level into `jobs/config.json` (your full answers stay in
`data/job_search.json`), its "Where to look" step adds companies by name
or careers link and any RSS job feed, and a new install starts from the
573 company boards in `jobs/starter_boards.json` plus the job lists that
take a search. With `./setup`, the server checks for new jobs about every
four hours in the daytime. The steps below are the same by hand.

1. `cp jobs/config.example.json jobs/config.json` and edit it:
   - `roles`: words a job title must contain, like `"product designer"`,
     `"account executive"` or `"data analyst"`. Any one is enough. The
     careers sites search these words too (Workday boards search the
     first one only).
   - `exclude`: words that rule a title out, like `"intern"`.
   - `cities`: where you would work in person.
   - `countries`: where you look for work (see Outside the US below).
   - `allow_remote`: whether to keep remote jobs you can do from one of
     your countries.
   - `seniority`: your level. Shown to the AI as context, never used as a
     filter.
   - `notify_mac`: a Mac notification for new strong matches.
   - `skip_defense`: `true` hides defense and national security roles.
2. Edit `jobs/seed_companies.json` to list the companies you care about,
   then run `python3 -m jobs.boards` to find their job boards.
3. Run `python3 -m jobs.watch` to fetch jobs. Run it again whenever you
   like, or schedule it hourly with cron. Each new job gets one short AI
   call to rate the fit, so with a paid API the first run on many boards
   costs a little.

### Outside the US

Set `countries` in `jobs/config.json` to where you look for work. One is
fine, two or more search them all:

```json
"countries": ["United States", "Singapore"]
```

The older single `"country": "Singapore"` works too. Once `countries` is
set, `remote_country` is not used. With neither, the search is the US, as
before.

Singapore gets:

- `Singapore` added to your `cities`, and a posting that says `SG` or
  `Singapore` anywhere in its location counts.
- Remote jobs open to Singapore, APAC, Asia Pacific or Southeast Asia
  count. A remote job that names only the US or another country does not.
- Google Jobs (SerpApi) searches Singapore, and Himalayas filters to jobs
  open there.
- The Google, Amazon, Apple and Microsoft careers sites search Singapore
  when `careers_sites` is on.
- Grab's and UOB's own careers sites, read whenever Singapore is on.
- 202 company boards with jobs in Singapore, OCBC's among them, from
  `jobs/seed_companies.sg.json`, polled as they are (no
  `python3 -m jobs.boards` needed).

To add a country, copy the Singapore entry in `jobs/countries.json` and
change the values: the words that mean the country, its regions, cities,
the Google Jobs place, the two-letter code and the careers site places.
To give it known boards, add a seed file in the same shape as
`jobs/seed_companies.sg.json` and name it under `seeds`. A country that is
not in the table still works: its name is matched in the location.

## Practice for interviews

When a job in your list moves to Phone Screen, Interviewing or Onsite, the
**Prep** page can make a practice deck for it in **Cue**, and you can run a
mock interview.

### Mock interview with follow-ups

Open it from **Cue** (the Mock interview row) or from a job's row on
**Prep**. It works like a phone call: press **Start interview**, answer out
loud, and the interviewer replies after you pause for about three seconds.
It follows up on what you actually said (a number, a choice you made, who
else was involved) one to three times, then moves on, the way a real
interviewer does.

- **Round.** Recruiter screen, Hiring manager, Portfolio review or Panel.
  It starts from the job's stage; change it with the Round menu.
- **What the interviewer knows.** The job description, your prep deck
  questions, your Story Bank, and, if you have one, a note about the
  company in `notes/Interviews/` (any Markdown file with the company name
  in its file name). It never puts words in your mouth.
- **The end.** Say or press **I'm finished**. You get three notes (your
  best answer, your weakest, and the follow-up you were least ready for)
  and your numbers: how long you talked, answers over 45 seconds, how long
  your opener ran, and filler words. The numbers are counted from your
  answers, not guessed by the AI.
- **Past runs** stay with the job in `data/practice/` on your computer. You
  can open their notes or delete them.

Hearing you needs speech to text on your computer (`whisper-cli`,
`ffmpeg` and a whisper model, the same as the mic button on answers; see
`dictate.py`). Without it you type your answers. The interviewer's voice is
your browser's built-in voice.

### Coaching

Turn on the **Coaching** switch before you start. After each answer, a
coach gives you short notes on that one answer: what worked, what to cut,
what to lead with, one tip, a better first line to try (built only from
your real stories and numbers), and which story in your Story Bank fits.
Then say **try again** to answer the same question again (the next notes
compare the two tries), or **continue** to send your answer to the
interviewer. The buttons do the same.

The coach keeps a short list of your habits across runs ("You bury the
number at the end"), in `data/practice/coach-memory.json`, and tells you
when one shows up again or when you have fixed it. The list shows on the
page as Your habits so far.

## Ask

The round button at the top right of each page (bottom right on a
computer) opens **Ask**, a chat that answers from your own data with your
own AI: your master file, your application list, and the page you are on.
Ask things like "which interviews do I have coming up?" It only answers;
it never changes anything. The mic in the box turns speech into text when
speech to text is set up. Each time you open it, the chat starts fresh.

## Troubleshooting

- **The extension says it cannot reach the server.** Is `python3 server.py`
  still running? Does the address in the extension's Settings match the
  port? Open http://localhost:5053/api/health in Chrome: it should show
  `"ok": true`.
- **"claude CLI could not start" or "exited 1".** Run `claude` in a
  terminal and sign in again. If Verbatim cannot find it, set `CLAUDE_BIN`
  in `.env` to the output of `which claude` and restart the server.
- **"ANTHROPIC_API_KEY is not set" or "LLM_BASE_URL and LLM_MODEL must be
  set".** Check `.env`, then restart the server. Settings are read when it
  starts.
- **Ollama or LM Studio returns errors or empty drafts.** Make sure the
  model is running and the base URL ends in `/v1`. Try a larger model;
  small ones often fail to return the structured answers Verbatim needs.
- **"The answer note could not be read from the notes folder."** Check
  that `NOTES_DIR` in `.env` (if set) points at a folder that exists.
- **No PDF.** PDFs are printed with Google Chrome. Install it, or set
  `CHROME_PATH` in `.env` to your Chrome or Chromium binary.
- **The extension does nothing on a page.** Reload the page after loading
  or updating the extension. On `chrome://extensions`, press the reload
  arrow on Verbatim after pulling new code.
- **A field was filled wrong.** Fix it in the form. When you press Log it,
  Verbatim learns the field for that site. Anything wrong in
  `profile.json` itself goes onto every form, so fix it there.

`/api/health` also shows which AI is set and where your notes folder is.

## The rules it will not break

- Nothing is ever submitted anywhere.
- Facts are filled verbatim from your profile, never generated.
- Work authorization and sponsorship answers are never written by the AI.
  Only your stored wording is used, and a question it does not clearly fit
  is left empty and flagged.
- EEO and demographic questions fill only from choices you stored, and are
  never written to your notes.
- Salary is your call every time.
- Tailoring reorders and rewords what is true. It never invents.
- Your saved answers keep your words exactly as given.

## Optional extras

- **Obsidian.** Set `OBSIDIAN_VAULT` in `.env` to your vault and the notes
  go in a `Job Search` folder inside it. With `OBSIDIAN_API_KEY` set,
  Verbatim goes through the Local REST API plugin instead of the files.
- **Claims you never want made.** In `profile.json`, `never_claim` lists
  things you worked on but did not build or lead (for example
  `"design system"`). Drafts that say you built, led or owned one are
  refused. `leave_out_skills` lists skills a tailored resume never shows.
- **Your own writing as a style guide.** `notes/Writing in My Voice.md`
  and `notes/Voice Samples.md` teach drafts how you sound. See
  `.env.example` for more sources.
- **Speak an answer.** The mic button appears when `whisper-cli`, `ffmpeg`
  and a whisper model are installed (see `dictate.py`). The same setup lets
  the mock interview hear you and Ask take your voice.
- **Run it in the background on a Mac.** Edit the paths in
  `com.verbatim.server.plist.example`, save it as
  `~/Library/LaunchAgents/com.verbatim.server.plist`, and run
  `launchctl load ~/Library/LaunchAgents/com.verbatim.server.plist`.

## Layout

| Path | What it is |
|---|---|
| `server.py` | the local server, port 5053 |
| `llm.py` | every AI call goes through here |
| `setup`, `update`, `uninstall` | install, update and remove (Mac and Linux) |
| `setup.html`, `setup_routes.py`, `onboard.py` | the setup page: model, resume, job, sources, checklist |
| `profile.json` | your facts, filled verbatim (not in git) |
| `content/master.md` | everything tailoring writes from (not in git) |
| `notes/` | saved answers, story bank, voice notes (not in git) |
| `tailor.py` | resume and cover letter |
| `autofill.py` | which form field is which |
| `answers.py` | saved answers: matching, drafting, recording |
| `applied.py`, `tracker.py` | logging an application, the application list |
| `jobs/` | the job board |
| `practice.py`, `interviewer.py` | the mock interview and Coaching |
| `extension/` | the Chrome extension |
| `tests/` | unit tests plus replica application forms |

## Tests

```bash
pip install pytest
python3 -m pytest tests
```

The tests use stubs, so they need no AI, no network and no notes of your
own. `tests/run_pages.py` is separate: it runs the extension's fill code
on the replica forms in `tests/ats/` in headless Chrome. Start the server
with the invented test person first:

```bash
VERBATIM_PROFILE=tests/fixtures/profile.test.json python3 server.py
python3 tests/run_pages.py
```

## License

MIT
