"""Command line interface: ``rota solve``."""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict

from .constraints import build_constraints, check_rota, unfilled_required
from .csvio import DataError, read_rota, read_teams, read_template, read_unavailability, write_rota
from .problem import Problem
from .solver import solve


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rota", description="Build church service rotas.")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    p = sub.add_parser("solve", help="generate a rota from a template, teams list and unavailability data")
    p.add_argument("--template", required=True, metavar="T.csv", help="rota template (teams, roles, constraints)")
    p.add_argument("--teams", required=True, metavar="TEAMS.csv", help="teams list (who can do which role)")
    p.add_argument("--unavailability", required=True, metavar="U.csv", help="rota dates and unavailability")
    p.add_argument(
        "--rota",
        metavar="PARTIAL.csv",
        help="partially filled rota: its names are kept and only empty cells are filled",
    )
    p.add_argument("--output", required=True, metavar="ROTA.csv", help="where to write the rota")
    p.add_argument("--time-limit", type=float, default=60.0, metavar="SECONDS", help="solver time limit (default 60)")
    p.add_argument("--seed", type=int, default=0, metavar="N", help="random seed (default 0)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "solve":
        return cmd_solve(args)
    return 2  # pragma: no cover - argparse rejects unknown commands


def cmd_solve(args: argparse.Namespace) -> int:
    try:
        template = read_template(args.template)
        teams = read_teams(args.teams)
        unavailability = read_unavailability(args.unavailability)
    except DataError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2

    problem = Problem(template, teams, unavailability)
    if not problem.dates:
        print(f"Error: {args.unavailability}: no DATE rows, so the rota has no dates", file=sys.stderr)
        return 2

    partial = None
    if args.rota:
        try:
            partial = problem.align_rota(read_rota(args.rota))
        except DataError as e:
            msg = str(e)
            if not msg.startswith(str(args.rota)):
                msg = f"{args.rota}: {msg}"
            print(f"Error: {msg}", file=sys.stderr)
            return 2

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
    print_summary(problem, result, constraints, partial)
    return 0


def print_summary(problem, result, constraints, partial=None) -> None:
    rota = result.rota
    if partial is not None:
        kept = sum(1 for (i, d) in partial.cells if partial.filled(i, d))
        print(f"Pre-filled cells kept: {kept}")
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
    print(f"Optional slots filled: {filled - (required - missing)} of {optional}")

    print(f"\nUnfilled required slots: {missing if missing else 'none'}")
    for u in unfilled:
        print(f"  {u.date}  {u.team} / {u.role}: {u.missing} of {u.required} missing")

    violations = check_rota(problem, rota, constraints)
    hard = [v for v in violations if v.hard]
    soft = [v for v in violations if not v.hard]

    if hard:
        # The solver never breaks a hard constraint, so these come from pre-filled cells.
        if partial is not None:
            print(f"\nWarning: pre-filled cells break hard constraints ({len(hard)}); kept as given:")
        else:  # pragma: no cover - would be a solver bug
            print(f"\nHard constraints broken: {len(hard)}")
        for v in hard:
            print(f"  {v.constraint.description}: {v.message}")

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

    print(f"\nWarnings: {len(problem.warnings) if problem.warnings else 'none'}")
    for w in problem.warnings:
        print(f"  {w}")

    print("\nSolver phases:")
    for ph in result.phases:
        value = "-" if ph.value is None else ph.value
        print(f"  {ph.name}: {value} ({ph.status}, {ph.seconds:.1f} s)")


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
