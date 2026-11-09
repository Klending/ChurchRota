"""Command line interface: ``rota solve``, ``rota check`` and ``rota gui``."""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict

from .constraints import build_constraints, check_rota, fill_counts, unfilled_required
from .csvio import read_rota, write_rota
from .issues import DataError, Issue
from .problem import Problem
from .solver import solve
from .validation import load_problem


def _add_inputs(p: argparse.ArgumentParser) -> None:
    p.add_argument("--template", required=True, metavar="T.csv", help="rota template (teams, roles, constraints)")
    p.add_argument("--teams", required=True, metavar="TEAMS.csv", help="teams list (who can do which role)")
    p.add_argument("--unavailability", required=True, metavar="U.csv", help="rota dates and unavailability")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rota", description="Build church service rotas.")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    p = sub.add_parser("solve", help="generate a rota from a template, teams list and unavailability data")
    _add_inputs(p)
    p.add_argument(
        "--rota",
        metavar="PARTIAL.csv",
        help="partially filled rota: its names are kept and only empty cells are filled",
    )
    p.add_argument("--output", required=True, metavar="ROTA.csv", help="where to write the rota")
    p.add_argument("--time-limit", type=float, default=60.0, metavar="SECONDS", help="solver time limit (default 60)")
    p.add_argument("--seed", type=int, default=0, metavar="N", help="random seed (default 0)")

    p = sub.add_parser("check", help="list the constraints a rota breaks, without changing it")
    _add_inputs(p)
    p.add_argument("--rota", required=True, metavar="ROTA.csv", help="the rota to check")

    p = sub.add_parser("gui", help="start the app in your web browser")
    p.add_argument("--template", metavar="T.csv", help="rota template to load at start")
    p.add_argument("--teams", metavar="TEAMS.csv", help="teams list to load at start")
    p.add_argument("--unavailability", metavar="U.csv", help="unavailability data to load at start")
    p.add_argument("--rota", metavar="ROTA.csv", help="rota to load at start (needs the other three)")
    p.add_argument("--port", type=int, metavar="N", help="port to serve on (default: the first free from 8080)")
    p.add_argument("--no-browser", action="store_true", help="don't open the browser")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "solve":
        return cmd_solve(args)
    if args.command == "check":
        return cmd_check(args)
    if args.command == "gui":
        return cmd_gui(args)
    return 2  # pragma: no cover - argparse rejects unknown commands


def print_errors(e: DataError) -> None:
    n = len(e.issues)
    if n == 1:
        print(f"Error: {e.issues[0]}", file=sys.stderr)
        return
    print(f"Error: {n} problems in the input files:", file=sys.stderr)
    for issue in e.issues:
        print(f"  {issue}", file=sys.stderr)


def _load(args: argparse.Namespace, complete: bool) -> tuple[Problem, object, list[Issue]] | int:
    """Read and validate the inputs (and ``--rota``). Returns an exit code on error."""
    try:
        problem = load_problem(args.template, args.teams, args.unavailability)
    except DataError as e:
        print_errors(e)
        return 2
    rota_warnings: list[Issue] = []
    rota = None
    if args.rota:
        try:
            rota = problem.align_rota(read_rota(args.rota), complete=complete, warnings=rota_warnings)
        except DataError as e:
            print_errors(e)
            return 2
    return problem, rota, rota_warnings


def cmd_solve(args: argparse.Namespace) -> int:
    loaded = _load(args, complete=False)
    if isinstance(loaded, int):
        return loaded
    problem, partial, rota_warnings = loaded

    constraints = build_constraints(problem)
    print(f"Solving a rota for {len(problem.dates)} dates and {len(problem.people)} people "
          f"(time limit {args.time_limit:g} s)...")
    result = solve(problem, time_limit=args.time_limit, seed=args.seed, constraints=constraints, partial=partial)

    try:
        write_rota(result.rota, args.output)
    except OSError as e:
        print(f"Error: can't write {args.output}: {e.strerror}", file=sys.stderr)
        return 1

    print(f"Rota written to {args.output}\n")
    print_summary(problem, result, constraints, partial, rota_warnings)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Exit code 0 if no hard constraint is broken, 1 if one is, 2 for invalid input."""
    loaded = _load(args, complete=True)
    if isinstance(loaded, int):
        return loaded
    problem, rota, rota_warnings = loaded

    constraints = build_constraints(problem)
    print(f"Checking {args.rota}: {len(problem.dates)} dates, {len(rota.rows)} rows\n")
    print_fill(problem, rota)
    violations = check_rota(problem, rota, constraints)
    hard = [v for v in violations if v.hard]
    print(f"\nHard constraints broken: {len(hard) if hard else 'none'}")
    for v in hard:
        print(f"  {v.constraint.description}: {v.message}")
    print_soft(violations)
    print_warnings(problem.warnings + rota_warnings)
    return 1 if hard else 0


def cmd_gui(args: argparse.Namespace) -> int:
    """Start the GUI, loading any files given. Problems with them are shown in the GUI too."""
    from .gui.app import start  # imported here so solve/check don't load NiceGUI
    from .gui.state import TEAMS, TEMPLATE, UNAVAILABILITY, Session

    session = Session()
    for kind, path in ((TEMPLATE, args.template), (TEAMS, args.teams), (UNAVAILABILITY, args.unavailability)):
        if path:
            try:
                session.load(kind, path=path)
            except DataError as e:
                print_errors(e)
    if args.rota:
        try:
            session.load_rota(path=args.rota)
        except DataError as e:
            print_errors(e)
    start(session, port=args.port, show=not args.no_browser)
    return 0


def print_fill(problem: Problem, rota) -> None:
    """Required and optional slots filled, and the required slots left empty."""
    counts = fill_counts(problem, rota)
    unfilled = unfilled_required(problem, rota)
    missing = sum(u.missing for u in unfilled)
    print(f"Required slots filled: {counts.required_filled} of {counts.required_total}")
    print(f"Optional slots filled: {counts.optional_filled} of {counts.optional_total}")

    print(f"\nUnfilled required slots: {missing if missing else 'none'}")
    for u in unfilled:
        print(f"  {u.date}  {u.team} / {u.role}: {u.missing} of {u.required} missing")


def print_soft(violations) -> None:
    soft = [v for v in violations if not v.hard]
    total = sum(v.penalty for v in soft)
    print(f"\nSoft constraint penalties: {total if soft else 'none'}")
    by_constraint = defaultdict(list)
    for v in soft:
        by_constraint[id(v.constraint)].append(v)
    for vs in by_constraint.values():
        c = vs[0].constraint
        print(f"  {c.description}: penalty {sum(v.penalty for v in vs)}")
        for v in vs:
            print(f"    {v.message}")


def print_warnings(warnings: list[Issue]) -> None:
    print(f"\nWarnings: {len(warnings) if warnings else 'none'}")
    for w in warnings:
        print(f"  {w}")


def print_summary(problem, result, constraints, partial=None, rota_warnings=()) -> None:
    rota = result.rota
    if partial is not None:
        kept = sum(1 for (i, d) in partial.cells if partial.filled(i, d))
        print(f"Pre-filled cells kept: {kept}")
    print_fill(problem, rota)

    violations = check_rota(problem, rota, constraints)
    hard = [v for v in violations if v.hard]
    if hard:
        # The solver never breaks a hard constraint, so these come from pre-filled cells.
        if partial is not None:
            print(f"\nWarning: pre-filled cells break hard constraints ({len(hard)}); kept as given:")
        else:  # pragma: no cover - would be a solver bug
            print(f"\nHard constraints broken: {len(hard)}")
        for v in hard:
            print(f"  {v.constraint.description}: {v.message}")

    print_soft(violations)
    print_warnings(problem.warnings + list(rota_warnings))

    print("\nSolver phases:")
    for ph in result.phases:
        value = "-" if ph.value is None else ph.value
        print(f"  {ph.name}: {value} ({ph.status}, {ph.seconds:.1f} s)")


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
