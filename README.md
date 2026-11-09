# Church Rota

A tool for building Sunday rotas for a church. It handles:

- **Rota template**: the teams, the roles in each team, how many people each role needs, and the rules for filling them. Examples: how often someone serves, no serving two weeks in a row, couples on the same or opposite weeks, and special weeks such as All Age services.
- **Teams list**: who serves, and which roles each person can do.
- **Unavailability**: which Sundays each person can't serve, gathered through a Google Form or uploaded as a CSV.
- **Solving**: generates a rota that respects the rules, using Google OR-Tools. If some slots can't be filled, they are left blank for you to decide.
- **Editing**: adjust the rota by hand, with warnings about any rules an edit breaks, then save it as a CSV.

At first it will run from the command line. A browser-based interface built with NiceGUI will follow. See [`docs/plan.md`](docs/plan.md) for the full plan and project stages.

> **Status:** early development. Nothing is runnable yet.

## Data files

The app reads and writes four CSV files: template, teams, unavailability and rota. Their formats are described in [`example/README.md`](example/README.md), and the `example/` folder contains sample data. All the names in it are made up.

## Requirements

_To be added._

## Installation

_To be added._

## Usage

### Command line

_To be added._

### GUI

_To be added._

## Running the tests

_To be added._
