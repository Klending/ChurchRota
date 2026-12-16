# Church Rota App

## Introduction

The purpose of this app is to simplify creation of rotas for our church. It will handle:
* Creation of a rota template, including teams, roles and constraints
* Collection of availability to serve from individuals
* Solving a valid rota
* Editing of a rota before publishing

## Reference documents
* **`example/README.md`** defines the four CSV file formats (template, teams, unavailability, rota) and records the decisions made about them. It is **normative**: where this plan and that file disagree, that file wins, and the plan should be corrected.
* **`example/*.csv`** holds realistic example data (names are made up). Use it for development and tests.
* **`CLAUDE.md`** holds coding conventions and the current project status.

## User experience
The process for making a rota has these steps:
1. Import the template, or create a new one. The template contains what teams exist, what roles exist in each team, and what constraints must be applied.
2. Import the teams list, or create a new one. This is a list of all the people who serve, and which teams and roles they serve on.
3. Edit each of the above as necessary, for example to create a new role, add a person to the teams list, or edit which roles they can do.
4. Decide which dates the next rota can cover. This may also include setting special dates, for example an All-Age service, in which no children's groups are required.
5. Create an unavailabilities form, which can be shared with people in the church to state which weeks they are unavailable. This may be done automatically by generating a Google Form, or the user may collect the data manually, using whatever process they wish, and upload it as a completed .csv file in the correct format.
6. An optional step will be to upload a partially completed rota. For example there may be certain teams which the user would like to fill themselves, or they may have received new information meaning an existing rota needs significant changes.
7. When unavailabilities have been uploaded, the app will be able to generate a valid rota using the information provided. It may be the case that it is not possible to fill all the gaps, in which case the app will fill as many as it can, and leave the remaining blank to allow the user to decide how best to proceed.
8. It will then be possible for the user to manually edit the rota, either to put people into gaps, or to swap people around for whatever reasons they need. They will not be constrained by the solver constraints, though they will be warned about what constraints they are breaking, if any, to help them make a judgement.
9. They will be able to save the final rota as a .csv.

In order to make it as user friendly as possible, the app will have a GUI that will walk the user through the process, in a way that is as intuitive as possible.

To enable a midway stage in this project, it will also be possible to use the backend through a command line interface (CLI). The CLI covers steps 6 and 7 above: it is given three properly formed .csv files (template, teams and unavailability), optionally a partially filled rota, and creates the rota for the user to edit manually in the editor of their choice.

## Architecture and running the app
* Python 3.11 or later. Dependencies are declared in `pyproject.toml` and installed into a local virtual environment (`.venv`).
* The solver uses **Google OR-Tools (the CP-SAT solver)**. The GUI uses **NiceGUI**.
* The user should not need to know about Python environments. The repo provides a launcher script, `rota` (bash, for Linux/macOS) and `rota.bat` (Windows). On first run it uses [uv](https://docs.astral.sh/uv/) (downloaded into the repo if not installed) to create `.venv` with a supported Python, downloading Python too if the machine has no suitable one, and installs dependencies; after that it just runs the app. There are no prerequisites beyond an internet connection on first run.
* The code is a package (`churchrota`) split into a **core** (data models, CSV reading and writing, validation, constraint checking, solver) and **front ends** (CLI, GUI). The core must never import from a front end, so the GUI stages reuse the core unchanged.
* Constraint definitions live in one place and are used both by the solver and by the rota checker (which reports which constraints a given rota breaks).

### Command line interface
```
rota solve --template T.csv --teams TEAMS.csv --unavailability U.csv
           [--rota PARTIAL.csv] --output ROTA.csv [--time-limit SECONDS] [--seed N]
rota check --template T.csv --teams TEAMS.csv --unavailability U.csv --rota ROTA.csv
rota gui
```
* `solve` writes the rota CSV and prints a summary: unfilled required slots (by date, team and role), soft constraint penalties incurred, and any data warnings. Default time limit: 60 seconds. With the same inputs and the same `--seed`, results should be repeatable.
* `check` (stage 3) prints every constraint the given rota breaks, without changing it.
* `gui` (stage 4) starts the local NiceGUI server and opens the browser.
* Exit code 0 on success (even if some slots are unfilled), non-zero for invalid input or errors.

## Constraints
The constraint types and their CSV representation are defined in `example/README.md`. In summary:

Built-in (always hard, not listed in the template):
* A person can only serve on a week they are available.
* A person cannot serve in two roles in a given week, unless the template's `COMBINE` rows list that pair of roles (stage 9, e.g. band lead with vocals and an instrument). Frequency, consecutive, pairing and fairness count weeks served, not roles.
* A person can only serve in roles the teams list says they are eligible for.
* A team or role switched off by a special week type is not filled that week.

Configurable (each can be hard or soft, enabled or disabled, and there may be several of each):
* **Team frequency**: on average at most once every N weeks on a given team.
* **Role frequency**: on average at most once every N weeks in a given role.
* **Total frequency**: on average at most once every N weeks in any role.
* **No consecutive weeks**: discourages serving in two consecutive rota dates (consecutive in the rota's date list, regardless of the gap between them), optionally scoped to a team or role.
* **Pairing**: people who asked to serve on the same weeks as, or opposite weeks to, one other person.

"On average at most once every N weeks" means: with W rota dates on which that team/role is needed, at most ceil(W / N) assignments over the whole rota.

### What the solver optimises
* **Hard constraints are never violated.** Leaving a slot empty is always allowed, so the solver always produces a rota, even when the data makes a complete one impossible.
* Objectives, in strict priority order:
  1. **Fill required slots** (slots up to each role's `min_people`). Filling one more required slot always outweighs any amount of the lower priorities.
  2. **Minimise soft constraint penalties**, using each constraint's weight. Pairing: for SAME, one penalty per week in which exactly one of the pair serves; for OPPOSITE, one penalty per week in which both serve. Consecutive: one penalty per back-to-back pair. Soft frequency: one penalty per assignment over the limit.
  3. **Fairness**: spread assignments as evenly as possible among the people eligible for each team, taking their availability into account, so that nobody is used up to their limit while others are rarely used. (A suggested approach is to minimise the sum of squared assignment counts per person per team; the implementer may choose another if it works better.)
  4. **Fill optional slots** (between `min_people` and `max_people`) only where this doesn't worsen the priorities above.

### Partially filled rotas (stage 2 onwards)
Names already in a rota passed to the solver are kept as they are. The solver fills only empty cells. Pre-filled assignments count towards that person's frequency limits and the other constraints. If a pre-filled name breaks a hard constraint (unavailable, not eligible, serving twice that week) or is not on the teams list, it is still kept, and a warning is printed.

### Out of scope
The following are known needs from real rotas but will **not** be implemented. Don't add workarounds for them:
* Role-specific clashes between people (e.g. "not on music when their spouse is on PA").
* A mix of men and women on a team.
* Teams that rotate as fixed groups (e.g. Practicalities "team 1" to "team 5").
* More than one pairing link per person, or preferences involving several people.
* Per-person frequency overrides.

## Project stages
The project will be completed in stages, each by a fresh Claude instance. A modest number of unit tests should be created throughout to ensure functionality. At the end of every stage, all tests pass, the README's build and usage sections describe how to run what exists so far, and the status table in `CLAUDE.md` is updated.

1. **Solver and CLI.** Create the package skeleton, launcher scripts, CSV loading for template, teams and unavailability, the CP-SAT model covering all constraints and objectives above, rota CSV output, and `rota solve`. Assume the input data is correct and consistent. Also build the shared constraint checker used by the solver summary.
   *Done when:* `rota solve` on the example data produces a valid rota CSV within the default time limit, with no hard constraint broken. The summary is printed, and tests cover CSV loading, each constraint type on small hand-made cases, and an end-to-end solve of the example data.
2. **Partial rotas.** Accept `--rota` with a partially filled rota and solve without overwriting filled cells, following the rules above.
   *Done when:* tests show pre-filled cells are preserved, counted towards constraints, and that hard-constraint-breaking pre-fills produce warnings rather than errors.
3. **Validation and `check`.** Validate all input files and report problems clearly, with file and row where possible. Add `rota check`. Checks include at least:
   * Errors (stop): unreadable file or missing columns; unknown `record_type`, rule or strength values; a ROLE row with `max_people` < `min_people`; a CONSTRAINT referring to an unknown team or role; a teams row with an unknown team or role; a date that isn't valid; an unavailable date that isn't one of the rota dates; a DATE row with a week type not defined in the template; a rota CSV whose date columns or team/role/slot rows don't match the template and dates.
   * Warnings (continue): duplicate rows in the teams list; a person in the unavailability file who isn't on the teams list (ignored until added); a link to someone not on the teams list (ignored); a link with a missing `link_type`; people on the teams list with no unavailability response (treated as always available); a role nobody is eligible for.
   *Done when:* each check has a test, and `rota check` reports the constraints broken by a hand-edited rota.
4. **Basic GUI.** `rota gui` with the tab layout below: load the template, teams list and unavailability data, run the solver, show the rota table, flag unfilled cells, and save the result.
5. **Template and teams editing.** GUI features to create a new template and teams list, and edit them (whether newly created or uploaded), and save them as CSV.
6. **Rota editing.** Edit the rota table in the GUI, with automatic warnings of the constraints an edit breaks (using the shared checker). It should be possible to fix certain people in place and then re-run the solver.
7. **Google Form.** Create the unavailability form using the **Google Forms API**, and fetch its responses into the unavailability format. This needs a Google Cloud project and OAuth credentials, set up once by the user; document how. Store the form's ID and related details in a local settings file so the responses can be fetched in a later session, weeks after the form was created.
8. **Packaging.** A Windows installer (`ChurchRotaSetup.exe`) that installs Church Rota like a normal program: Start menu shortcut, runs in its own window, uninstallable. Built locally on a Windows PC by a build script (no CI, so the church's Google client file, which is bundled into the installer, never leaves the builder's PC). Unsigned. Also a Mac app (`Church Rota.app` in a `.dmg`), built on a Mac by `packaging/mac/build.sh`, signed ad hoc only (no paid Apple account, no notarisation).
   *Done when:* `packaging/windows/build.bat` makes a throwaway build environment, builds the app with PyInstaller, starts the packaged app in a self-test mode (imports everything and solves the example data without opening a window), and compiles `ChurchRotaSetup-<version>.exe` with Inno Setup when it's installed. On a Mac, `packaging/mac/build.sh` does the same, signs the app ad hoc and makes `ChurchRota-<version>-<arch>.dmg` with `hdiutil`. `rota gui` from source works as before, settings go in a per-user folder when installed, all tests pass, and the README tells colleagues how to install, run and uninstall it, and developers how to build it.
9. **Band roles.** The Music team is rota'd by band role (Band Lead, Male Vocalist, Female Vocalist, Rhythm Guitarist, Bass Guitarist, Drummer; optionally Pianist and Solo / 2nd Guitar). A new template record, `COMBINE`, lists pairs of roles one person may fill in the same week (band lead with a voice and an instrument; a voice with an instrument; never two instruments). Constraints and fairness count weeks served. The GUI edits the pairs. This replaces the earlier out-of-scope item "specific instruments within the music team".
   *Done when:* the solver and checker allow exactly the listed pairs, a week in several combined roles counts once, the example has a made-up band, the GUI can add and remove pairs, and all tests pass.
10. **Export to Google Sheets.** Export the rota on screen to a Google Sheet that team leads can share and tweak, using the **Google Sheets API** and the existing sign-in (`drive.file` scope, so no new permissions). Each export adds two tabs at the front of the spreadsheet, named after the months covered (e.g. "Rota Jan–Mar 2027" and "Unavailable Jan–Mar 2027"); other tabs are left alone, so the spreadsheet's link can stay the same from term to term. The rota tab has team bands, frozen headers, special weeks under their dates and switched-off cells greyed. The unavailability tab lists everyone on the teams list (and anyone else who answered), whether they answered, and an X for each week they can't serve. Conditional formatting on the rota tab, which keeps working as people edit: red for a name in a week the person is marked unavailable on that term's unavailability tab, amber for a name appearing twice in a week (combinable band roles are flagged too, on purpose, to keep it simple). The user chooses: the spreadsheet exported to last time (remembered in the settings file), a spreadsheet chosen in **Google's file picker for desktop apps**, or a new spreadsheet. Tabs for the same months are replaced after asking. With `drive.file`, the app can open only spreadsheets it created or that were picked. The picker is a separate OAuth request with only the `drive.file` scope plus `prompt=consent`, `trigger_onepick=true` and `mimetypes=application/vnd.google-apps.spreadsheet`, opened in the user's browser with a loopback redirect that brings back `picked_file_ids`. Picking grants this app access to the file for that Google account, so the saved sign-in can use it; the picker's own token is thrown away. It needs the Google Picker API enabled but no API key. (The embedded web Picker isn't an option: Google says it can no longer be shown in an embedded webview, and it needs an API key and a Web-application OAuth client.)
   *Done when:* tests with a fake Sheets service cover the tab contents, the formatting rules, adding to a new and an existing spreadsheet (other tabs kept, same-named tabs replaced) and the access error; the picker's request and redirect handling are tested; the GUI dialog offers the three choices and asks before replacing; the README says how to set up and use it; and all tests pass.
11. **Shared forms.** One person creates the unavailability form; another, with their own copy of the app and Google account, fetches its answers. The creator adds them as a collaborator (editor) in Google Forms, as only owners and editors can read responses. The second person presses **Use a form shared with me…**, which opens Google's desktop file picker limited to forms (`mimetypes=application/vnd.google-apps.form`); picking grants the app `drive.file` access to it. The app then reads the form with `forms.get` and works out what the creator's settings file holds: question IDs by matching Church Rota's question titles (or, failing that, by order when there are exactly six questions), and the dates from the Sundays question's choice labels ("Sunday 4 October 2026"). A form that doesn't look like Church Rota's is refused with a plain message. The form is then remembered as if created here, so **Get unavailability data** works unchanged.
   *Done when:* tests cover working out the form's details (matching titles, falling back to order, refusing other forms), choosing a form with a fake picker and Forms service, the no-access message, and the GUI button (asking before replacing a remembered form); the README explains the collaborator step; and all tests pass.
12. **Files in Google Drive.** A team keeps its files (template, teams list, unavailability, rotas) in a shared Google Drive folder, and each person uses their own copy of the app without installing Google Drive for desktop. Each file type gets **From Google Drive…** beside its Open/Upload button: Google's desktop file picker (CSV files only), then the file is downloaded through the **Google Drive API** and loaded like an upload. **Save** then overwrites that Drive file, first checking its `modifiedTime`: if someone else saved it since, the app asks before replacing it. **Save to Google Drive…** saves a new copy in a folder chosen in the picker (with folder selection), remembered in the settings file and offered again. Sign-in moves to the page header so it's available on every tab. Still `drive.file`: each person picks each file once (files in a folder shared with them appear in the picker); no wider Drive access, which Google classes as restricted. Choosing a whole folder to get at its files isn't relied on.
   *Done when:* tests with a fake Drive service cover downloading, saving (including the changed-by-someone-else check and replacing anyway), creating in a folder, the session remembering a Drive file instead of a path, and the GUI flows; the README explains it; and all tests pass.
13. **Public builds and website.** Anyone can download a ready-made Windows installer or Mac app from the repository's GitHub Releases and sign in with Google straight away, with no Cloud project of their own. This replaces stage 8's "built locally only" rule. The pieces:
   * **A new Google Cloud project** for the public app, owned by the maintainer's own Google account and kept separate from the church's project (which stays as it is for the church's own builds). Its setup matches the README's (Forms, Sheets, Drive and Picker APIs; External; In production; only `drive.file`, plus `openid` and `userinfo.email`; a Desktop app OAuth client), with the website's URLs on the Branding page.
   * **A website on GitHub Pages** at `https://<owner>.github.io/ChurchRota/`, built from a folder in the repository (`site/`) by a Pages workflow. It has plain static HTML with no trackers, cookies or analytics. The **home page** says what the app does, links to the latest release and the README, and links to the privacy policy. The **privacy policy** is on the same site. It says the app runs on the user's own computer with no server, so the maintainer receives nothing. It also covers what the app stores locally (the settings file with the Google sign-in token, remembered form, spreadsheet and Drive folder, and the user's CSV files), what it does with Google (creates and reads the forms, spreadsheets and Drive files the user creates or picks, through `drive.file`, and reads the user's email address to show who is signed in), that nothing is shared with anyone else, how to remove access (sign out, delete the settings file, or revoke it in the Google account's security settings), the statement that the app's use of Google user data follows the Google API Services User Data Policy, including the Limited Use requirements, and a contact (the GitHub issues page). The Search Console verification file sits in the same folder.
   * **Release builds by GitHub Actions**, started by pushing a version tag (`v*`). Jobs on `windows-latest` and `macos-15` (Apple silicon) run the existing `packaging/windows/build.bat` and `packaging/mac/build.sh` unchanged, apart from what CI needs (for example installing Inno Setup with Chocolatey), including their self-tests. The client file comes from an encrypted Actions secret, written into the project root only for the build and never committed. The job then attaches `ChurchRotaSetup-<version>.exe` and `ChurchRota-<version>-arm64.dmg` to a GitHub Release whose notes come from that version's `CHANGELOG.md` entry. A build on an Intel Mac runner is optional. Builds stay unsigned (SmartScreen, and "Open Anyway" on a Mac).
   * **Docs:** the README's Installation starts with "download from Releases". "Google Form setup" becomes optional, for people building from source or wanting their own project (the source still ships no client file, and `client_secret_*.json`/`google_client.json` stay git-ignored). The README also covers how a maintainer makes a release (secret, tag) and drops "share the installer only within your church" for the public builds. `packaging/README.md` and CLAUDE.md change to match.
   * **Before the repository goes public**, which Releases and Pages on a free account need, check its whole git history for real names, client files and anything from `data/`.
   * **Google's rules (checked Dec 2026, to confirm while doing the stage):** an app that asks only for non-sensitive scopes shouldn't show the "Google hasn't verified this app" screen or have the 100-user cap. Both are tied to sensitive and restricted scopes, or to scopes in the code that aren't listed on the consent screen, so `openid` and `userinfo.email` must be listed too. Brand verification is only needed to show the app's name or logo on the consent screen. It needs the home page and privacy policy on the same domain, with that domain's "top private domain" verified in Search Console. `github.io` is a public suffix, so `<owner>.github.io` should be its own top private domain, but forum reports say Google sometimes rejects github.io homes. If it does, the fallback is a cheap custom domain pointed at the same Pages site. Check whether the unverified screen still appears with the new project, and update the README's sign-in paragraph to match. *Result (Dec 2026):* with the new project in production, the Mac installer from a test build signed in with no unverified screen, Google's page showed "Church Rota", and creating a form worked, so brand verification isn't needed.

   *Done when:* the Pages site is live with the home page and privacy policy and is linked from the new project's Branding page; pushing a tag builds both installers on GitHub, passes their self-tests and publishes a Release with them attached; an installer from that Release signs in to Google on a PC that has never had a client file; the README, `packaging/README.md`, CLAUDE.md and `CHANGELOG.md` describe it; and all tests pass. Steps only the maintainer can take (creating the Cloud project, adding the secret, making the repository public, turning on Pages, Search Console) are listed in the README's maintainer section, and the stage is marked "done, partly tested" until they've been done.

## GUI design
The GUI will be created using NiceGUI, and visible in the browser using a local server, to enable portability.

It will be organised through a series of tabs, representing steps of the process:

1. **Config**: Upload, create, or edit a rota template. This will first show a list of teams vertically, with roles to the right of each one. Each role will have the option to add a number of people next to it by clicking a plus symbol (not adding a number assumes only one person is needed to do the role). Clicking it again will add the option to create a range. So it would look something like:
"Explorers : Lead +  Helpers 2 +"
"Welcomers : Lead +  Helpers 4 - 5"
Each field (team, role, number) will be editable. It will also be possible to add or remove teams, and add or remove roles.

   Underneath the teams information will be the constraints listed in the Constraints section above, plus the definition of special week types (e.g. "All Age Sunday", and which teams or roles are switched off in it). Each constraint shows which team/role it applies to and its adjustable numbers. It should be possible to add more constraints, or remove or disable them. They should be grouped as hard constraints and soft constraints. The soft constraints should come with a weighting number which can be adjusted up or down.

   The resulting template can then be saved as a .csv file.

2. **Teams**: Upload, create or edit a teams list. This will be a list of people shown vertically, with which roles they are eligible for shown horizontally:
"Kristian Lending: Explorers (Lead, Helper), Welcomer (Helper)"

   It will be possible to add new people, or add or remove roles for a person. Teams and roles available will be determined by the rota template in the Config tab.

3. **Rota**: Get unavailability data and generate rota.
Initially this tab will be empty, with two options, either "Create unavailability form" or "Upload unavailability data".

   If "Create unavailability form" is chosen then the user will be asked to input dates for the rota. Special Sundays aren't needed for gathering unavailability, so they aren't marked here: that is done on the rota grid (see below). When this is ready, the Google Form will be created and two links provided: one to share with others to fill in, one to view the responses. There will then be a "Get unavailability data" button, which will retrieve the data. The location of the form must persist between sessions (see stage 7), as it may be a few weeks between creating the form and fetching the final data.

   "Upload unavailability data" simply allows the loading of a pre-filled .csv file. In this case, dates for the rota will be determined by the unavailability .csv.

   When unavailability data has been obtained, there will be a "Generate empty rota" button and an "Upload existing rota" button. "Generate empty rota" will create the rota but without allocating any names. "Upload existing rota" will allow a partially filled rota to be uploaded and displayed.

   There will then be a "Generate" button, which will attempt to solve the rota, and present the user with a table of the result, with dates across the columns, roles down the rows, and one individual's name per cell. Where multiple people do a role this will take multiple rows, i.e. if there are 4 welcomer helpers, then there will be 4 rows. Any cells which could not be filled will be flagged to the user.

   This table will be editable, with the ability to check its validity, however the user will not be prevented from breaking the constraints if they choose. It may be edited before the Generate button is clicked to add in predecided allocations.

   Special Sundays (week types defined in the Config tab, e.g. "All Age Sunday") are marked by clicking a date in the header row of the rota grid, once an empty or uploaded rota is showing, before or after Generate. The chosen week type shows in red under the date, and the roles it switches off show `-`. The week type is stored in the DATE rows of the unavailability data (its `week_type` column), so an uploaded file's week types are the starting point, and the updated file can be saved with "Save unavailability CSV".

   The final rota will be saveable as a .csv file.

## Data collection
Data collection will involve a form asking for the following data:
* Name: This will be a dropdown of all the names currently on the teams list. It will include the option to add their name if it is not listed. (Such names are reported as a warning and ignored until the user adds them to the teams list.)
* Unavailable dates: This will be a list of dates with the ability to tick those they are not available.
* Link with another: This will be optional. If ticked, the person will be able to select one other person from a dropdown (or specify a name, if not in the list) and choose whether they want to be on the same weeks or on opposite weeks.

All this data will be stored in the unavailability CSV file, in the format given in `example/README.md`.
