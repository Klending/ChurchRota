"""Command line interface: ``rota solve`` and ``rota check``."""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict

from .constraints import build_constraints, check_rota, unfilled_required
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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "solve":
        return cmd_solve(args)
    if args.command == "check":
        return cmd_check(args)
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


def print_fill(problem: Problem, rota) -> None:
    """Required and optional slots filled, and the required slots left empty."""
    required = sum(r.min_people for r in problem.roles for d in problem.dates if problem.active(r.key, d))
    optional = sum(
        r.max_people - r.min_people for r in problem.roles for d in problem.dates if problem.active(r.key, d)
    )
    filled = sum(
        1 for (i, d) in rota.cells if rota.filled(i, d) and problem.active(rota.rows[i].role_key, d)
    )
    unfilled = unfilled_required(problem, rota)
    missing = sum(u.missing for u in unfilled)
    print(f"Required slots filled: {required - missing} of {required}")
    print(f"Optional slots filled: {max(0, filled - (required - missing))} of {optional}")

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
