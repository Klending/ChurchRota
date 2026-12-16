# Changelog

Changes that matter to people using Church Rota. The version is the one in the installer's name (`ChurchRotaSetup-<version>.exe`, `ChurchRota-<version>-<arch>.dmg`).

## 0.4.0 (December 2026)

- **Download it from GitHub.** Ready-made installers for Windows and Mac (Apple silicon and Intel) are on the [Releases page](https://github.com/Klending/ChurchRota/releases/latest). They come with the app's own Google registration, so **Sign in with Google** works without setting up a Google Cloud project first. The app has a small website with its [privacy policy](https://klending.github.io/ChurchRota/privacy.html).

- **Export to Google Sheets.** On the Rota tab, **Export to Google Sheets** puts the rota and everyone's unavailability into a Google spreadsheet that team leads can share and tweak. Names are highlighted red if the person is unavailable that week and amber if they appear twice in a week, and the highlighting updates as people edit. Export to the spreadsheet you used last time, a new one, or any spreadsheet you choose in Google Drive (for example one shared with you). Each term adds its own two tabs, so the spreadsheet's link can stay the same from term to term. Whoever set up the app's Google project needs to turn on the Google Sheets API and Google Picker API there once (see the README).

- **Get the answers from a form someone else made.** One person can create the unavailability form and another fetch its answers: the creator adds them as a collaborator in Google Forms, and they press **Use a form shared with me…** on the Rota tab and choose it in Google Drive.

- **Files in Google Drive.** A team can keep its files in a shared Google Drive folder: **From Google Drive…** opens a file there, **Save** saves back to it (asking first if someone else changed it meanwhile), and **Save to Google Drive…** saves a new copy in a Drive folder. **Sign in with Google** is now at the top right of every tab. Needs the Google Drive API turned on (see the README).

## 0.3.1 (November 2026)

- **Google sign-in checks its permission.** Sometimes sign-in seemed to work without giving the app the Google Drive access it needs (for example if a tick box on Google's page was left empty), and creating a form then failed with "Request had insufficient authentication scopes". The app now checks this when you sign in and says what to do. If you've seen that error, press **Sign out**, then sign in again, ticking the Google Drive box if Google shows one.

## 0.3.0 (November 2026)

- **Save overwrites your file.** In the installed app, files are loaded with **Open …** (the usual Windows or Mac dialog). **Save** writes back to the file you opened, and **Save as…** asks where, starting in the same folder. Previously every save made a new copy in Downloads.
- **Tidier buttons.** In the web browser version, the Upload boxes are now ordinary buttons like the rest, and a role's number range reads clearly as `1 - 2`.
- **Roles filled by hand.** Set a role's number of people to 0 and it stays in the rota with one row, but Generate leaves it empty and it isn't counted as a gap. Fill it yourself on the Rota tab; the name is still checked against the rules.

## 0.2.0 (November 2026)

- **Band roles.** The example template's Music team now has band roles: Band Lead, Male Vocalist, Female Vocalist, Rhythm Guitarist, Bass Guitarist and Drummer must be filled. Pianist and Solo / 2nd Guitar are filled if possible.
- **One person, several roles in a week.** The template can list pairs of roles that the same person may do on the same Sunday (for example Band Lead with Male Vocalist and Rhythm Guitarist). Two instruments, or two vocal roles, are never put together. Edit the pairs on the Config tab under "Roles one person can do in the same week". In the template CSV these are `COMBINE` rows with a new `with_role` column. Older templates still load.
- **Weeks, not roles, are counted.** "At most once every N weeks", "no two weeks in a row", pairing preferences and fairness all count the Sundays someone serves. Leading, singing and playing on the same Sunday counts once.
- **Pinned names and combined roles.** Someone pinned in one role can still be given a role that combines with it when you press Generate.
- **Music frequency.** In the example template, Band Lead and Rhythm Guitarist can each be done once every 2 weeks, and the other band roles once every 4.
- Your church's real files go in the `data/` folder, which git and the installer builds leave out.
- For developers: `scripts/legacy_teams.py` and `scripts/legacy_unavailability.py` make a teams list and an unavailability file from the old MasterRota sheets.

## 0.1.0 (November 2026)

First release.

- Build a rota from three CSV files (template, teams list, unavailability) with the OR-Tools solver. It fills the required slots first, then avoids soft-rule penalties, then spreads the work fairly, and leaves a slot empty rather than break a hard rule.
- Rules: how often someone serves (per team, per role or overall), no two weeks in a row, couples on the same or opposite weeks, and special weeks (such as All Age) that switch teams off.
- Command line: `rota solve` (including starting from a partly filled rota) and `rota check`, with clear messages about problems in the input files.
- The app in your browser or its own window: create and edit the template and teams list, generate the rota, edit cells with warnings about broken rules, pin names before generating again, mark special Sundays, and save everything as CSV.
- Unavailability by Google Form: create the form from the app, share the link, and fetch the answers.
- Windows installer and Mac app.
