# Church Rota App

## Introduction

The purpose of this app is to simplify creation of rotas for our church. It will handle:
* Creation of a rota template, including teams, roles and constraints
* Collection of availability to serve from individuals
* Solving a valid rota
* Editing of a rota before publishing

## User experience
The process for making a rota will be:
1. Import the template, or create a new one. The template contains what teams exist, what roles exist in each team, and what constraints must be applied.
2. Import the teams list, or create a new one. This is a list of all the people who serve, and which teams and roles they serve on.
3. Edit each of the above as necessary, for example to create a new role, add a person to the teams list, or edit which roles they can do.
4. Decide which dates the next rota can cover. This may also include setting special dates, for example an All-Age service, in which no children's groups are required.
5. Create an unavailabilities form, which can be shared with people in the church to state which weeks they are unavailable. This stage may be done automatically through the generation of a Google form through the google form cli, or it may be done by the user manually, using whatever process they wish, and uploaded as a completed .csv file in the correct format.
6. An optional step will be to upload a partially completed rota. For example there may be certain teams which the user would like to fill themselves, or they may have received new information meaning an existing rota needs significant changes.
7. When unavailabilites have been uploaded, the app will be able to generate a valid rota using the information provided. It may be the case that it is not possible to fill all the gaps, in which case the app will fill as many as it can, and leave the remaining blank to allow the user to decide how best to proceed.
8. It will then be possible for the user to manually edit the rota, either to put in people into gaps, or to swap people around for whatever reasons they need. They will not be constrained by the solver constraints, though they may be warned about what constraints they are breaking, if any, to help them make a judgement. 
9. They will be able to save the final rota as a .csv.

In order to make it as user friendly as possible, the app will have a gui that will walk the user through the process, in a way that is as intuitive as possible.
To enable a midway stage in this project, it will also be possible to just use the backend with a command line interface. The command line interface will only perform stage 6 of the stages above. It will be provided 3 properly formed .csv files: template, teams and unavailabilites, and will create the rota for the user to manually edit in the editor of their choice.

## Project stages
The project will be completed in stages. I will provide example data to test with, the format of which should be considered normative. A modest number of unit tests should be created through out to ensure functionality.
1. Create a SAT solver using the OR-SAT library, which can solve for the example data provided. Assume data is all correct, with no inconsistencies. This shall be usable through the CLI and only achieve stage 6 of the user experience.
2. Add the ability to upload a partially completed rota, and solve without over-writing cells already filled.
3. Complete CLI version, by adding checks for uploaded data for error or inconsistencies. (E.g. a person who appears twice in the team list) 
4. Create the basic GUI, with ability to load in the template, teams list and unavailability data, run the solver to create the rota, and save the result.
5. Add features to the GUI to create a new template and teams list, and edit the template and teams list (whether a new one just created, or one uploaded).
6. Add features to manually edit the rota, including automatic warning of constraints an edit breaks. It should be possible to fix in certain people and then re-run the solver.
7. Add ability to create unavailability form through Google Forms CLI.

## Constraints
Please see section 1 of the GUI design for a list of constraints.

## GUI design
The GUI will be created using NiceGUI, and visible in the browser using a local server, to enable portability.

It will be organised through a series of tabs, representing stages of the process:
1. Config: Upload, create, or edit a rota template. This will first show a list of teams vertically, with roles to the right of each one. Each role will have the option to add a number of people next to it by clicking a plus symbol (not adding a number assumes only one person is needed to do the role. Clicking it again will add the option to create a range. So it would look something like:
"Explorers : Lead +  Helpers 2 +"
"Welcomers : Lead +  Helpers 4 - 5"
Each field (team, role, number) will be editable. It will also be possible to add or remove teams, and add or remove roles.

Underneath the teams information will be the constraints. There will be standard constraints which can be adjusted:
* Average frequency someone should be on the rota per team (e.g. 1ce every 4 weeks: the 4 should be editable)
* Average frequency someone should do a particular role (e.g. Only lead in explorers 1ce every 12 weeks)
* Total frequency someone should be on the rota in any role (e.g. 1ce every 2 weeks (implies a person is on multiple teams).
* People who have indicated they would prefer to be rota'd on same weeks as someone else. The context for this is that some couples prefer to serve on the same weeks as each other as it prevents them being unable to go away because one of them is always serving. On the other hand some couples to serve on opposite weeks, because they have children to look after and so, for example, one cannot be setting up the kitchen while the other is in band practice. 
* Define special week types. For example "All age Sunday" in which certain teams can be switched off.

It should be possible to add more of these constraints, or remove or disable them. The form of the constraints will be one of the above, with just which team/role and the numbers which are adjustable. They should be grouped as Hard constraints and soft constraints.The soft constraints should come with a weighting number which can be adjusted up or down.

Not specified constraints will exist, such as:
* A person can only serve on a week they are available.
* A person cannot serve in two roles on a given week.
* A person can only solve in roles the teams list says they are eligible for.

The resulting template can then be saved as a .csv file.

2. Teams: Upload, create or edit a teams list. This will be a list of people shown vertically, with which roles they are eligible for shown horizontally:
"Kristian Lending: Explorers (Lead, Helper), Welcomer (Helper)"

It will be possible to add new people, or add or remove roles for a person. teams and roles available will be determined by the rota template in the config tab.

3. Rota: Get unavailability data and generate rota.
Initially this tab will be empty, with two options, either "Create unavailability form" or "Upload unavailability data".

If "create unavailability form" is chosen then the user will be asked to input dates for the rota, and indicate if any of these are special sundays as defined in the config tab. When this is ready, the google form will be created and a link provided - one to share with others to fill in, one to view the resulting sheet. There will then be a "get unavailability data" button, which will retrieve the data. It must be somehow possible for knowledge of where to get this data from to persist between sessions, as it may be a few weeks between creating the form and grabbing the final data.

"Upload unavailability data" simply allows the loading of a pre-filled .csv file. In this case, dates for the rota will be determined by the unavailability .csv.

When unavailability data has been obtained, there will be a "generate empty rota" button and an "upload existing rota" button. Generate empty rota will create the rota but without allocating any names. "Upload existing rota" will allow a partially filled rota to be uploaded and displayed. 

There will then be a Generate button, which will attempt to solve the rota, and present the user with a table of the result, with dates across the columns, roles down the rows, and one individual's name per cell. Where multiple people do a role this will fill multiple roles - i.e. if there are 4 welcomer helpers, then this will have 4 roles. Any cells which could not be filled will be flagged to the user.

This table will be editable, with the ability to check its validity, however the user will not be prevented from breaking the constraints if they choose. It may be edited before the generate button is clicked to add in predecided allocations.

The final rota will be saveable as a .csv file.

## Data collection
Data collection will involve a form asking for the following data:
* Name: This will be a dropdown of all the names currently on the teams list. It will include the option to add their name if it is not listed.
* Unavailable dates: This will be a list of dates with the ability to tick those they are not available.
* Link with another: This will be optional - if ticked, the person will be able to select another person from a dropdown (or specify a name, if not in the list) and click that they either want to be on the same week, or not on the same week.

All this data will be stored in the unavailabilities csv file.
