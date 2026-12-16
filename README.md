# Church Rota

A tool for building Sunday rotas for a church. It handles:

- **Rota template**: the teams, the roles in each team, how many people each role needs, and the rules for filling them. Examples: how often someone serves, no serving two weeks in a row, couples on the same or opposite weeks, and special weeks such as All Age services.
- **Teams list**: who serves, and which roles each person can do.
- **Unavailability**: which Sundays each person can't serve, gathered through a Google Form or uploaded as a CSV.
- **Solving**: generates a rota that respects the rules, using Google OR-Tools. If some slots can't be filled, they are left blank for you to decide.
- **Editing**: adjust the rota by hand, with warnings about any rules an edit breaks, then save it as a CSV.

It runs in your web browser (a local NiceGUI app) or from the command line, and on Windows and Mac it can also be installed as an ordinary program with its own window (see [Installing on Windows](#installing-on-windows) and [Installing on Mac](#installing-on-mac)). Ready-made installers are on the [Releases page](https://github.com/Klending/ChurchRota/releases/latest), and the app has a small website with its [privacy policy](https://klending.github.io/ChurchRota/privacy.html). See [`docs/plan.md`](docs/plan.md) for the full plan and project stages.

Each church needs its own [Google Form setup](#google-form-setup) - this will create a file which is unique to your organisation, and needs to be included in the build. So if this is the first time your church is using this, you'll need to do that and build it to create the installers. Once you've done that you can share the installers with anyone in your church. Unfortunately you'll need a windows pc to make the windows installer and a mac pc to make the mac one, but it only needs doing once. The reason I haven't made one per program, which would mean I could build it once and you could download the installer, is that Google requires it to be linked to an organisation, with a website and a privacy policy. I don't want to make a website and policy etc to maintain. So this way it sits under your organisation's policies.

> **Status:** early development. The command line works: `rota solve` (including starting from a partially filled rota) and `rota check`, with all input files validated. The GUI (`rota gui`) creates, edits and saves the template and teams list, loads the unavailability data, generates the rota and saves it.

## Data files

The app reads and writes four CSV files: template, teams, unavailability and rota. Their formats are described in [`example/README.md`](example/README.md), and the `example/` folder contains sample data. All the names in it are made up.

Keep your church's real files in the `data/` folder. Git ignores it, and the installer and source zip builds leave it out, so real names never end up in the repository or in an installer.

## Installing on Windows

Download `ChurchRotaSetup-<version>.exe` from the [latest release](https://github.com/Klending/ChurchRota/releases/latest) (under **Assets**), or use one someone at your church has given you. You don't need anything else from this page:

1. Double-click the installer.
2. Windows may show a blue box saying **"Windows protected your PC"**. That's because the installer isn't signed by a company Windows knows, not because anything is wrong. Click **More info**, then **Run anyway**.
3. Follow the steps. The app installs just for you, so it doesn't ask for an administrator password. Tick **Create a desktop shortcut** if you'd like one.
4. Start **Church Rota** from the Start menu (or the desktop shortcut). It opens in a window of its own. Close the window to quit.

The app works on your PC: it needs no internet connection, except to sign in to Google and to create or read the unavailability form. Your Google sign-in and the details of your form are kept in `%APPDATA%\ChurchRota` (paste that into the File Explorer address bar to see it). Your rota files are saved wherever you choose.

To uninstall, go to **Settings > Apps > Installed apps**, find **Church Rota**, and choose **Uninstall**. Your settings folder is left in place; delete `%APPDATA%\ChurchRota` too if you want to remove your Google sign-in as well. To upgrade, run a newer installer: it replaces the old version and keeps your settings.

If the window doesn't appear (on an old PC without Microsoft Edge WebView2), the app opens in your web browser instead, and stops a little while after you close its last tab.

## Installing on Mac

Download the Mac disk image (`ChurchRota-<version>-arm64.dmg` or `...-x86_64.dmg`) from the [latest release](https://github.com/Klending/ChurchRota/releases/latest) (under **Assets**), or use one someone at your church has given you. You don't need anything else from this page. The end of the name says which Macs it's for: `arm64` for Macs with Apple silicon (M1, M2 and later; **Apple menu > About This Mac** shows "Chip: Apple M..."), `x86_64` for older Macs with an Intel processor. It needs macOS 11 (Big Sur) or later.

1. Double-click the `.dmg` file. A window opens showing **Church Rota** and an **Applications** folder.
2. Drag **Church Rota** onto **Applications**. Then you can close that window and eject the disk image (the eject button next to "Church Rota" in the Finder sidebar).
3. Open **Church Rota** from your Applications folder (or Launchpad). The first time, macOS says it **can't verify** that "Church Rota" is free of malware (on older macOS: "can't be opened because it is from an unidentified developer"). That's because the app isn't registered with Apple, which costs money, not because anything is wrong. Click **Done** (or **OK**).
4. Open **System Settings > Privacy & Security**, scroll down to **Security**, and click **Open Anyway** next to the message about "Church Rota". Confirm with **Open Anyway** and your password or Touch ID. (On macOS 14 or older you can instead Control-click the app in Applications, choose **Open**, then **Open**.)
5. Church Rota opens in a window of its own. You only need step 4 once; after that it opens normally. Quit it with **Church Rota > Quit** (Cmd+Q) or by closing the window.

If Google shows **"Google hasn't verified this app"** the first time you sign in, see [Signing in with Google](#signing-in-with-google).

The app works on your Mac: it needs no internet connection, except to sign in to Google and to create or read the unavailability form. The Save buttons ask where to save each file. Your Google sign-in, the details of your form and a log file (`churchrota.log`) are kept in `~/Library/Application Support/ChurchRota` (in the Finder, **Go > Go to Folder...** and paste that).

To uninstall, drag **Church Rota** from Applications to the Bin. Delete `~/Library/Application Support/ChurchRota` too if you want to remove your Google sign-in as well. To upgrade, drag a newer version onto Applications and choose **Replace**.

If macOS says the app **"is damaged and can't be opened"**, it isn't really damaged: macOS is being extra cautious about a download. As a last resort, open **Terminal** (in Applications > Utilities), paste this line and press Return, then open the app again:

```
xattr -dr com.apple.quarantine "/Applications/Church Rota.app"
```

## Requirements

- Linux, macOS or Windows.
- An internet connection the first time you run the app.

You don't need to install Python yourself. The app needs Python 3.11 to 3.14. If your computer already has one, the launcher uses it. If not, the launcher downloads one just for this app.

## Installation

This section is for running the app from this repository (the source). To install the program instead, see [Installing on Windows](#installing-on-windows) or [Installing on Mac](#installing-on-mac).

There is nothing to install by hand. Download or clone this repository, then run the launcher from the repository folder:

- Linux/macOS: `./rota`
- Windows: `rota.bat`

On first run, the launcher:

1. gets [uv](https://docs.astral.sh/uv/), a tool that sets up Python environments. It uses `uv` if it's already installed, otherwise it downloads it into the `.uv` folder;
2. uses uv to create a virtual environment in `.venv` with Python 3.11 to 3.14, downloading Python into `.uv/python` if your computer doesn't have a suitable one;
3. installs the app and its dependencies (mainly Google OR-Tools, NiceGUI and Google's API client) into `.venv`.

This takes a minute or so. After that it starts straight away. Nothing is installed outside the repository folder, apart from uv's download cache, and the launcher doesn't change your `PATH` or shell settings. It reinstalls the app automatically if `pyproject.toml` changes.

To use a particular Python, set `ROTA_PYTHON` to its path (or a version such as `3.13`) before the first run. To start again from scratch, delete the `.venv` folder (and `.uv` too, to remove the downloaded uv and Python).

## Usage

### Command line

Generate a rota from a template, a teams list and an unavailability file:

```
./rota solve --template example/template.csv --teams example/teams.csv \
             --unavailability example/unavailability.csv --output rota.csv
```

(On Windows use `rota.bat` and put the command on one line.)

Options:

| Option | Meaning |
|---|---|
| `--template T.csv` | Rota template: teams, roles, week types and constraints |
| `--teams TEAMS.csv` | Teams list: who can do which role |
| `--unavailability U.csv` | Rota dates, unavailable dates and pairing links |
| `--rota PARTIAL.csv` | Optional. A partially filled rota to start from (see below) |
| `--output ROTA.csv` | Where to write the rota |
| `--time-limit SECONDS` | How long the solver may run. Default 60 |
| `--seed N` | Random seed. Default 0 |

The example template's Music team has band roles (Band Lead, Male and Female Vocalist, Rhythm Guitarist, Bass Guitarist, Drummer, and optionally Pianist and Solo / 2nd Guitar). Its `COMBINE` rows let one person lead, sing and play an instrument in the same week, so the same name can appear in several Music rows of one date. Frequency rules count weeks served, so that counts as one week.

The rota CSV has one row per team, role and slot, and one column per date. Empty cells are slots nobody could fill, and `-` marks a role that isn't needed that week because of the week type. You can open it in any spreadsheet program to edit it.

#### Starting from a partially filled rota

To decide some slots yourself, pass a rota CSV with those names already in it using `--rota`. The easiest way to get one is to run `solve` once (or start from `example/rota.csv`, which has just the header), then edit the result in a spreadsheet: clear the cells you want the solver to fill and type the names you want.

```
./rota solve --template example/template.csv --teams example/teams.csv \
             --unavailability example/unavailability.csv \
             --rota my-partial-rota.csv --output rota.csv
```

- Every name in the partial rota is kept in its cell. The solver fills only the empty cells.
- Pre-filled names count towards everything: the number of people in a slot, how often someone serves, consecutive weeks, pairing and fairness. For example, if someone is pre-filled up to their frequency limit, the solver won't give them any more slots.
- If a pre-filled name breaks a hard constraint (the person is unavailable, isn't eligible for the role, serves twice that week, is over a hard limit, or isn't on the teams list at all), it is still kept. The summary lists each one as a warning, and the solver adds nothing that would make it worse.
- Empty cells and `-` cells on weeks the role is needed are both filled by the solver. Rows and date columns left out of the file count as empty.
- It's an error (exit code 2) if the partial rota has a date column that isn't one of the rota dates, or a row whose team, role or slot isn't in the template (or appears twice), because the names there would have nowhere to go. Columns other than `team`, `role` and `slot` must be dates.
- Rows and date columns left out of the partial rota are listed as warnings, in case that wasn't intended.

#### The summary

`solve` then prints a summary:

- with `--rota`, how many pre-filled cells were kept, and any that break hard constraints;
- how many required and optional slots were filled, and every required slot left empty (by date, team and role);
- the soft constraint penalties incurred, and exactly which assignments caused them;
- data warnings, such as people in the unavailability file who aren't on the teams list, or people on the teams list who didn't respond (they are treated as available every week);
- how each phase of the solver went.

The exit code is 0 when a rota was written, even if some slots are empty, and non-zero if an input file can't be read.

How the solver decides: hard constraints are never broken, and slots are left empty rather than break one. Within that, it works through these goals in order, each one fixed before moving on to the next:

1. Fill as many required slots as possible.
2. Keep the weighted soft-constraint penalties as low as possible.
3. Fairness: keep the busiest person on each team as lightly used as possible.
4. Fill optional slots (between `min_people` and `max_people`), as long as that doesn't make anyone busier than step 3 allowed.
5. Fairness: spread the work as evenly as possible within each team.

The solver runs on several threads within the time limit. Running again with the same files and `--seed` gives the same rota when the solver finishes every step before the time limit. If it runs out of time on a step, a second run can give a different rota of the same quality. A longer `--time-limit` makes this less likely.

### Checking a rota

After editing a rota by hand, check it against the same files:

```
./rota check --template example/template.csv --teams example/teams.csv \
             --unavailability example/unavailability.csv --rota rota.csv
```

`check` doesn't change the rota. It prints:

- how many required and optional slots are filled, and every required slot left empty (an empty cell, or a `-` on a week the role is needed);
- every hard constraint broken: someone unavailable, not eligible for the role, not on the teams list, serving twice in a week, in a role switched off that week, or over a hard frequency, consecutive-weeks or pairing limit;
- the soft constraint penalties, and exactly which assignments caused them;
- data warnings.

Here the rota must match the template and dates exactly: one column per rota date and one row per team, role and slot. Anything missing or extra is an error.

The exit code is 0 if no hard constraint is broken, 1 if one is, and 2 if an input file is invalid.

### Input file problems

Both commands check all the input files before doing anything else. Every problem found is listed, with the file and row, so you can fix them all in one go.

Errors stop the command (exit code 2). For example:

- a file that can't be read, or is missing a column;
- an unknown `record_type`, `rule`, `strength`, `link_type` or `enabled` value, or a number or date that isn't valid;
- in the template: a role given twice, a role with `max_people` less than `min_people`, a week type or constraint naming a team or role that isn't in a ROLE row, or a constraint missing what it needs (for example a `TEAM_FREQUENCY` without a team, a frequency rule without `per_weeks`, or a `SOFT` constraint without a `weight`);
- in the teams list: a team or role that isn't in the template;
- in the unavailability file: no DATE rows, the same date twice, a week type the template doesn't define, or an unavailable date that isn't one of the DATE rows.

Warnings are printed with the results, and the command carries on:

- the same name, team and role twice in the teams list;
- a role nobody on the teams list can do;
- people in the unavailability file who aren't on the teams list (ignored until they are added);
- a link to someone not on the teams list, a link without a `link_type`, or a person linked with themselves (the link is ignored);
- someone with more than one response (the last one is used);
- people on the teams list with no response (treated as available every week).

### GUI

Start the app in your web browser:

```
./rota gui
```

(`rota.bat gui` on Windows.) The app runs on your own computer and only accepts connections from it. Your browser opens at `http://127.0.0.1:8080` (or the next free port). Press Ctrl+C in the terminal to stop it.

The page has three tabs, one for each step:

**Opening and saving files.** In the installed app, load each file with its **Open …** button (the usual Windows or Mac dialog). **Save** then overwrites the file you opened, and **Save as…** asks where to save, starting in the same folder; after that, **Save** overwrites the new file. In a web browser (`./rota gui`) the page can't see where a file came from, so files are uploaded instead, and **Save** downloads a copy. The exception is files given on the command line (`--template` etc.), which **Save** overwrites. **Save as…** always downloads a copy. Hover over **Save** to see which file it will overwrite.

**Files in Google Drive.** A team can keep its files in a shared Google Drive folder, with each person using their own copy of the app. Sign in with Google (top right), then:

- **From Google Drive…** (next to each Open or Upload button) opens Google's file picker in your browser. Choose the CSV file; files in folders shared with you are there too. The app can only open files you choose this way (or that it saved), so each person picks each file once.
- **Save** then saves back to that file in Google Drive. If someone else saved it since you opened it, the app asks before replacing their version. Google Drive keeps earlier versions for 30 days (**Manage versions** in Google Drive).
- **Save to Google Drive…** saves a new copy in a Drive folder: choose the folder in the picker the first time; after that the app offers the same folder again.

The downloaded app is ready for this. Run from source, or built with your own Google project, it needs the Google Drive API and the Google Picker API (see [Google Form setup](#google-form-setup), step 2).

1. **Config**: open (or upload) the rota template, or press **New template** to start an empty one. Then edit it:
   - **Teams and roles**: each team is on its own line, with its roles to the right. Click a team or role name to change it. A role needs one person until you press its **+** to give a number (set it to 0 for a role you fill by hand: it stays in the rota but Generate leaves it empty); press **+** again to make it a range (for example `4 - 5`: four needed, a fifth optional), or **-** to go back to a single number. Add roles with the **+** after a team's roles and teams with **Add team**; remove them with the cross or bin buttons.
   - **Roles one person can do in the same week**: normally a person has one role a week. Each pair listed here (for example *Music: Band Lead + Male Vocalist*) may be done by the same person on the same date. A person can do three roles only if all three pairs are listed. Press **Add pair** and choose the two roles; click a pair's cross to remove it. These are the template's `COMBINE` rows.
   - **Special week types**: name each one and choose the teams or roles that aren't needed on it.
   - **Constraints**, grouped as hard and soft: choose the team or role each applies to and its number of weeks, switch it between hard and soft, and set a soft one's weight. Untick a constraint to leave it out without deleting it (it's saved with `enabled` set to `FALSE`). Add constraints with the **Add hard constraint** and **Add soft constraint** menus.
   - Press **Save** or **Save as…** to keep your changes.
2. **Teams**: open (or upload) the teams list, or press **New teams list**. Each person is on one line with the roles they can do, chosen from the template's roles. Add someone by typing their name, choosing their first role and pressing **Add person**. Click a name to change it, use the roles box to add or remove roles, and the bin button to take someone off the list. A search box filters the list. Press **Save** or **Save as…** to keep your changes.
3. **Rota**:
   - get the unavailability data: either open (or upload) an unavailability file, or make a Google Form and fetch its answers (see [Unavailability by Google Form](#unavailability-by-google-form)). This also sets the rota dates;
   - press **Generate empty rota**, or open (or upload) an existing rota whose names should be kept (as with `solve --rota`);
   - set the time limit and press **Generate**. The rota appears as a table, with dates across and one row per role slot. Unfilled required slots are red, empty optional slots are light grey, roles not needed that week show `-`, pinned names (kept when you generate) are bold, and cells that break a hard constraint are outlined in red;
   - below the table, a summary shows the same things as `rota check`: slots filled, unfilled required slots, broken constraints, soft penalties and warnings;
   - click any cell to change it, before or after generating (see below);
   - press **Save** or **Save as…** next to **Generate** to keep the rota, with your changes.

Pressing **Generate** again starts from the pinned names only, not from the last result. Problems in an uploaded file are listed under it, with the file and row. The previous file of that kind stays loaded until a valid one is uploaded.

To load files at start, pass them as for `solve`:

```
./rota gui --template example/template.csv --teams example/teams.csv \
           --unavailability example/unavailability.csv
```

Other options: `--rota PARTIAL.csv` (a starting rota), `--port N` and `--no-browser`.

Changes take effect straight away: the problems found in the template and teams list are listed at the top of their tabs (with the row each will be on in the saved file), and the Rota tab uses the edited versions. Renaming or removing a team or role also renames or removes it in the week types, constraints, role pairs and teams list. A changed template or teams list is marked "changed, not saved yet" until you save it. Text and number fields take effect when you leave them or press Enter.

#### Editing the rota

Click a cell of the rota table to change it. The dialog lists the people eligible for that role, best first; each is marked with any hard constraint they would break there (away that week, already on another role, too often, ...) and any soft penalty they would add. To use someone not on the list (say, a visiting speaker), type their name and press Enter. **Clear** empties the cell.

A name you choose is *pinned* (bold): pressing **Generate** keeps it where it is and fills in everything else around it. Names in an uploaded starting rota are pinned too. Names the solver chose are not: **Generate** chooses them again, unless you pin them with **Pin** in the cell's dialog or **Pin all** above the table. **Unpin** (or **Unpin all**) lets the solver choose a cell again; the name stays on screen until the next Generate. So to fix some people in place and re-solve the rest, pin or enter those names and press **Generate**. You can edit before the first Generate too, to put in names that are already decided.

You are never stopped from breaking a constraint. After each change a message says which constraints it broke, the summary is updated, and cells breaking a hard constraint are outlined in red. Pins aren't saved in the CSV: if you upload a saved rota again, all its names are pinned.

#### Special Sundays

Click a date in the table's header row to mark that Sunday as a special week (one of the week types defined on the Config tab, such as an All-Age service) or back to a normal week. The week type shows in red under the date, and the roles it switches off show `-` and are left out when you generate. Names the solver had put in those cells are removed; pinned names are kept (and flagged as breaking a hard constraint) so you can decide what to do with them. Week types start from the `week_type` column of the unavailability file's DATE rows, and the rota CSV can't hold them, so to keep a change press **Save** (under the unavailability file, where it says the data has changed) and use that file next time.

#### Unavailability by Google Form

The downloaded app is ready for this. Run from source, it needs the one-off [Google Form setup](#google-form-setup) below.

1. On the Rota tab, press **Sign in with Google**. A Google sign-in page opens in your browser; choose your account and allow access (see the note below about the "unverified app" warning). The app then shows who is signed in. You stay signed in between sessions; **Sign out** makes the app forget your sign-in.
2. Press **Create unavailability form**. Choose the rota dates: set the first and last Sunday and press **Every Sunday**, then remove single dates (the cross on each) or add others. If an unavailability file is loaded, its dates are the starting point. Give the form a title and press **Create form**.
3. The app shows two links: **Link to share** (send it to everyone on the rota) and **See the answers / edit the form** (opens the form in Google Forms, which you can change there, for example to stop accepting answers). The form asks for each person's name (a list of everyone on the teams list, or typed if not listed), the Sundays they can't serve, and optionally someone to serve with on the same or different weeks.
4. When the answers are in (days or weeks later: the app remembers the form), press **Get unavailability data**. The answers become the unavailability data, marked "changed, not saved yet": press **Save as…** under it to keep a copy. If someone answered more than once, their latest answer counts. Names typed in are matched to the teams list ignoring case; anyone not on it is listed as a warning and ignored until you add them on the Teams tab. Special Sundays you've marked on the rota are kept. You can fetch again whenever you like.

Pressing **Create unavailability form** again replaces the remembered form with a new one (after asking). The old form stays in your Google Drive, but the app can't fetch its answers any more.

**Getting the answers from a form someone else made.** One person can make the form and another fetch its answers, each with their own copy of the app:

1. Whoever made the form opens it in Google Forms, presses the three dots, then **Add collaborators**, and adds the other person's Google account as an editor. Sending them the link for filling in the form isn't enough: Google only shows the answers to the form's owner and editors.
2. The other person signs in with Google (top right) in their copy of the app, presses **Use a form shared with me…** and chooses the form in Google's file picker, which opens in the browser (this needs the Google Picker API, setup step 2).
3. The app reads the form's dates and questions from Google and remembers it. From then on, **Get unavailability data** works as usual. Choosing a form replaces any form the app remembered, after asking.

It only works with forms made by Church Rota. If someone renamed the questions in Google Forms, the app goes by their order instead.

The sign-in and the form's details are kept in `.rota_settings.json` in the app folder (in the installed Windows app: `%APPDATA%\ChurchRota\.rota_settings.json`). It holds your Google sign-in, so don't share it; git ignores it. Delete it to start afresh.

#### Exporting to Google Sheets

The downloaded app is ready for this. Run from source, it needs the [Google Form setup](#google-form-setup), including the Google Sheets and Google Picker APIs (step 2). Sign in with Google (section 1 of the Rota tab), then press **Export to Google Sheets** next to the rota's Save buttons and choose where it goes:

- **Add to "…" (exported to last time)**: the spreadsheet the app exported to before, so everyone keeps the same link from term to term.
- **Choose a spreadsheet in Google Drive**: Google's file picker opens in your browser. Pick any spreadsheet you can edit, for example one you made by hand or one a colleague shared with you. Choosing it gives Church Rota access to that spreadsheet only.
- **Make a new spreadsheet**: give it a name.

Each export adds two tabs at the front: **Rota Jan–Mar 2027** (named after the months the rota covers) and **Unavailable Jan–Mar 2027** (everyone on the teams list, whether they answered, and an X under each week they can't serve). Other tabs, such as earlier terms, are left alone. If the tabs for the same months are already there, the app asks before replacing them.

The rota tab highlights problems as people edit it: **red** for someone rota'd in a week they're marked unavailable (on that term's Unavailable tab), **amber** for a name that appears twice in one week. Band roles that can be combined show amber too, so check those by eye. The highlighting looks up the same column on the Unavailable tab, so add or remove date columns on both tabs or neither.

The app can only open spreadsheets it created or that you chose in the file picker (Google's `drive.file` permission), so it never sees the rest of your Google Drive. The spreadsheet's link is shown under the Generate button and remembered in `.rota_settings.json`. If the file picker shows an error page, check that the Google Picker API is turned on (setup step 2).

## Signing in with Google

The installers on the [Releases page](https://github.com/Klending/ChurchRota/releases/latest) come with the app's own Google registration, so **Sign in with Google** works straight away. Google's sign-in page names the app and links to its [privacy policy](https://klending.github.io/ChurchRota/privacy.html). In short: the app runs on your computer, has no server, and can only open the Google files it created or that you choose.

**Tick the box for Google Drive access** ("See, edit, create and delete only the specific Google Drive files you use with this app") if Google shows one: without it the app can't create the form, and asks you to sign in again.

If Google shows **"Google hasn't verified this app"**, press **Advanced**, then **Go to Church Rota (unsafe)** / **Continue**, and allow access. That screen appears for apps that Google hasn't reviewed, not because anything is wrong.

## Google Form setup

You only need this if you run the app from source, or want to build installers that use your own Google project instead of the app's. The installers on the Releases page don't need it.

Creating the form uses the Google Forms API, and exporting the rota uses the Google Sheets API. Each church that runs the app from source registers its own copy with Google, once, and keeps the resulting client file to itself: it isn't part of this repository. It's free and takes about 15 minutes. You need a Google account (an ordinary Gmail account is fine) and two web pages your church already has: a home page and a privacy policy.

1. Go to the [Google Cloud console](https://console.cloud.google.com/) and create a project (for example "Church Rota").
2. Under **APIs & Services > Library**, find **Google Forms API** and press **Enable**. Do the same for **Google Sheets API** (for exporting the rota), **Google Drive API** (for opening and saving files in Google Drive) and **Google Picker API** (for choosing files, spreadsheets and forms in Google Drive).
3. Under **APIs & Services > OAuth consent screen** (called **Google Auth Platform** in newer consoles):
   - **Branding:** enter the app name (for example "Church Rota"), a support email, your church's home page as the **application home page**, and your church's privacy policy as the **privacy policy link**. The policy only needs to cover collecting people's unavailability to make the rota, which most church policies already do. **Don't upload a logo**: a logo makes Google ask you to verify the app.
   - **Audience:** choose **External**. (**Internal** is only offered if your church uses Google Workspace, and then only accounts in your church's domain can sign in.)
   - **Data access** (or **Scopes**): add `https://www.googleapis.com/auth/drive.file` ("See, edit, create and delete only the specific Google Drive files you use with this app"). Don't add other Forms or Drive scopes: they are "sensitive" and would need Google's verification. The app also asks for your email address (`openid` and `.../auth/userinfo.email`) to show who is signed in; those need no setup.
   - **Publishing status:** press **Publish app** to put it **In production**. You don't need to submit it for verification. If you'd rather not publish it, you can leave it in **Testing** and add each person who will run the app under **Test users**; everything works the same, except that Google ends the sign-in after 7 days, so you may need to press **Sign in with Google** again before fetching the answers.
4. Under **APIs & Services > Credentials** (or **Clients**), create an **OAuth client ID** of type **Desktop app**, then download its JSON file.
5. Put that file in the app folder (next to `rota` and `rota.bat`). Its name starts `client_secret_`; the app finds it automatically as long as there's only one such file. You can also rename it `google_client.json`. Git ignores both names, so it won't be committed. If you install the app on another computer, copy the file there too, and don't share it outside your church. The Windows installer built by `packaging/windows/build.bat` includes this file, so colleagues who install it need do nothing. The Mac app built by `packaging/mac/build.sh` includes it too. To use a different one with the installed app, put it in `%APPDATA%\ChurchRota` (Windows) or `~/Library/Application Support/ChurchRota` (Mac), which is searched first.

When you first sign in with your own project, Google may show **"Google hasn't verified this app"**. That's expected, because the app is your church's own: press **Advanced**, then **Go to Church Rota (unsafe)** / **Continue**, and allow access. **Tick the box for Google Drive access** ("See, edit, create and delete only the specific Google Drive files you use with this app") if Google shows one: without it the app can't create the form, and asks you to sign in again. The app can only see the forms it created itself, not the rest of your Google Drive. An app that isn't verified can be used by up to 100 Google accounts, which is plenty for one church.

## Building the installer

This is for building your own installer, for example one that uses your church's Google project. The installers on the Releases page are built the same way by GitHub (see [Making a release](#making-a-release)). The Windows installer is built on a Windows PC (Windows 10 or 11, 64-bit) from a copy of this repository, and your Google client file never leaves your PC.

1. Put your church's Google client file in the repository folder (see [Google Form setup](#google-form-setup)). It's bundled into the installer. Without one the build still works, with a warning, but the installed app can't create forms until each user puts a client file in `%APPDATA%\ChurchRota`.
2. Install [Inno Setup 6](https://jrsoftware.org/isdl.php) (free), for example with `winget install JRSoftware.InnoSetup`. It's only needed for the last step.
3. Double-click `packaging\windows\build.bat` (or run it from a command prompt).

The script makes a throwaway build environment in `build\venv` with Python 3.13 (via uv, as the launchers do), installs the app with its `build` extra (PyInstaller and pywebview), builds the program folder `dist\ChurchRota` with PyInstaller (`packaging/ChurchRota.spec`), runs the built program with `--self-test` (it imports everything and solves the example data without opening a window), and compiles `dist\ChurchRotaSetup-<version>.exe` with `packaging/windows/ChurchRota.iss`. If Inno Setup isn't found, it stops after the self-test and says how to install it; `dist\ChurchRota\ChurchRota.exe` already runs on its own. The version comes from `pyproject.toml`: raise it there for each new installer. `build\` and `dist\` are git-ignored.

**An installer you build contains your Google client file, so share it only with people who may use your Google project**, and don't upload it anywhere public.

From WSL, `packaging/windows/build-from-wsl.sh` copies the repository to `%LOCALAPPDATA%\Temp\churchrota-build` (Windows can't build from the WSL filesystem), runs `build.bat` there and copies `dist/` back.

The installer isn't signed, hence the SmartScreen warning above.

## Building the Mac installer

The Mac app is built on a Mac (macOS 11 or later) from a copy of this repository. It needs nothing installed first: no Homebrew, Xcode or Command Line Tools, just an internet connection.

1. Put your church's Google client file in the repository folder, as for Windows (see [Google Form setup](#google-form-setup)). It's bundled into the app.
2. Make a zip of the source, on Linux, WSL or a Mac: `bash packaging/mac/make-source-zip.sh`. It writes `dist/ChurchRota-source.zip`, leaving out `.git`, `.venv`, `.uv`, build outputs, caches, your own CSV files and your Google sign-in, but including the client file (it warns if there's none).
3. Copy the zip to the Mac (USB stick, Google Drive, ...) and double-click it to unzip. It unzips to a `ChurchRota` folder.
4. Open **Terminal** and run `bash ` followed by the path of the build script; typing `bash ` and then dragging `ChurchRota/packaging/mac/build.sh` from the Finder into the Terminal window fills in the path. Press Return.

The script (`packaging/mac/build.sh`) downloads [uv](https://docs.astral.sh/uv/) into `.uv` (unless it's installed), uses it to make a throwaway build environment in `build/venv` with Python 3.13 (downloaded into `.uv/python`), installs the app with its `build` extra (PyInstaller, pywebview and its pyobjc parts, about 300 MB of downloads in all), builds `dist/Church Rota.app` with PyInstaller (`packaging/ChurchRota.spec`), signs it "ad hoc" (no Apple developer account needed), runs its `--self-test`, and wraps it in `dist/ChurchRota-<version>-<arch>.dmg`. The first run takes about 5 to 10 minutes; later runs are quicker. It prints where the `.dmg` is at the end.

The app runs only on the kind of Mac it was built on: build on an Apple silicon Mac for Apple silicon Macs (`arm64` in the name), on an Intel Mac for Intel Macs (`x86_64`). Apple silicon Macs can also run the Intel version through Rosetta, but not the other way round. It isn't notarised by Apple (that needs a paid developer account), hence the **Open Anyway** step above.

**A `.dmg` you build (and the source zip) contain your Google client file, so share them only with people who may use your Google project**, and don't upload them anywhere public.

## Making a release

This is for the repository's maintainer. The installers on the Releases page are built by GitHub Actions (`.github/workflows/release.yml`), which runs the same `build.bat` and `build.sh` as above on GitHub's Windows and Mac machines: Windows, Apple silicon Macs and Intel Macs. The app's Google client file belongs to the public Google Cloud project, is kept as an encrypted repository secret, and is written out only during the build. It's never committed. Anyone can extract it from a downloaded installer, which Google expects for desktop apps: it lets people sign in to this app, not get at anyone's data.

The website in `site/` (home page and privacy policy) is published to GitHub Pages by `.github/workflows/pages.yml` whenever `site/` changes on `main`. It's at <https://klending.github.io/ChurchRota/>.

**One-off setup:**

1. **Google Cloud project.** Create a new project for the public app under your own Google account (separate from any church's project), and follow [Google Form setup](#google-form-setup) steps 1 to 4 with these differences:
   - **Branding:** app name "Church Rota", **application home page** `https://klending.github.io/ChurchRota/`, **privacy policy link** `https://klending.github.io/ChurchRota/privacy.html`, and **authorised domain** `klending.github.io`. No logo.
   - **Data access:** add `openid` and `.../auth/userinfo.email` as well as `.../auth/drive.file`, so that everything the app asks for is listed. Scopes the app asks for that aren't listed here make Google show the "unverified app" screen.
   - **Publish app** (In production). These scopes aren't sensitive, so there's no verification review and no 100-user limit. Check the consent screen after a first sign-in. Google only shows the app's name if its **brand** is verified, which needs the home page's domain verified in [Google Search Console](https://search.google.com/search-console). For `klending.github.io` that means a URL-prefix property `https://klending.github.io/`, verified by an HTML file at the site's root. A project site lives under `/ChurchRota/`, so put the file in a small extra repository named `klending.github.io`. Google has been known to refuse `github.io` homes. If it does, a cheap custom domain pointed at the same Pages site works instead.
2. **Secret.** Add the project's Desktop app client file as the repository secret `GOOGLE_CLIENT_JSON`: **Settings > Secrets and variables > Actions > New repository secret**, or `gh secret set GOOGLE_CLIENT_JSON < client_secret_....json`.
3. **Public repository.** Releases and Pages need a public repository on a free GitHub account. Before making it public, check the whole history (`git log --all --stat`) for real names, client files and anything from `data/`, and rewrite or start a fresh repository if anything turns up.
4. **Pages.** **Settings > Pages > Build and deployment > Source: GitHub Actions**, then run the **Website** workflow (or push a change to `site/`).
5. **Test build.** **Actions > Release > Run workflow** builds and self-tests all three installers without making a release. They're kept as the run's artifacts. Install one on a computer that has never had a client file and sign in with Google.

**Each release:**

1. Raise the version in `pyproject.toml` and `src/churchrota/__init__.py`, and rename the `## Unreleased` heading in `CHANGELOG.md` to `## <version> (<month> <year>)`.
2. Commit, then tag and push: `git tag v<version>` and `git push origin main v<version>`.
3. The **Release** workflow checks that the tag, both version numbers and the changelog agree (`scripts/release_notes.py`), builds the installers, and publishes the release with the changelog entry as its notes. It takes about 20 minutes. If it fails, fix the problem, delete the tag (`git push origin :v<version>` and `git tag -d v<version>`) and tag again.

## Running the tests

Install the test dependencies into the app's virtual environment (run `./rota` once first so that `.venv` exists), then run pytest:

```
.venv/bin/python -m pip install -e ".[test]"
.venv/bin/python -m pytest
```

On Windows, use `.venv\Scripts\python.exe` instead of `.venv/bin/python`. The end-to-end tests solve the example data, so the whole suite takes about a minute. The GUI tests (`tests/test_gui.py`) use NiceGUI's simulated user, so they don't need a browser. The Google tests (`tests/test_gform.py`, `tests/test_gsheets.py`, `tests/test_gdrive.py`) use fake Forms, Sheets and Drive APIs, so they need no Google account or network.
