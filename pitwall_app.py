#!/usr/bin/env python3
"""PitWall: interactive menu for a Formula One championship database.

CSE 111 Fall 2026. Team: Devin Dhami, Shaaz Saleem

Run:    python3 pitwall_app.py            (uses Checkpoint3-dbase.sqlite3)
        python3 pitwall_app.py --reset    (start again from the Checkpoint 2 data)
        python3 pitwall_app.py --plain    (no colours, if the terminal shows odd symbols)

This module only handles the menu, input checking and printing. All database
work is in pitwall_db.py. Needs Python 3.8+ and nothing else.
"""

import argparse
import datetime
import os
import shutil
import sqlite3
import sys
from pathlib import Path

from pitwall_db import PitWallDB, RuleViolation

HERE = Path(__file__).resolve().parent
SOURCE_DB = HERE / "Checkpoint2-dbase.sqlite3"   # never modified
DEFAULT_DB = HERE / "Checkpoint3-dbase.sqlite3"  # working copy
SQL_SCRIPT = HERE / "Checkpoint3-script.sql"


# ---------------------------------------------------------------- style

# Colours use ANSI codes, which Windows Terminal, VS Code and macOS or Linux
# terminals understand. Run with --plain to turn colours and box lines off.
CODES = {"red": "31", "green": "32", "yellow": "33", "cyan": "36",
         "bold": "1", "dim": "2"}
STATUS_COLORS = {"COMPLETED": "green", "SCHEDULED": "cyan",
                 "CANCELLED": "red", "FINISHED": "green", "DNF": "yellow",
                 "DSQ": "red", "DNS": "yellow"}
STYLE = {"color": False, "fancy": False}


def configure_style(plain):
    """Decide whether to use colours and line drawing characters."""
    use_color = (not plain and sys.stdout.isatty()
                 and "NO_COLOR" not in os.environ)
    if use_color and os.name == "nt":
        os.system("")  # switches on ANSI colours in the Windows console
    try:
        "\u2500\u2588\u2580\u2584".encode(sys.stdout.encoding or "ascii")
        fancy = not plain
    except (UnicodeEncodeError, LookupError):
        fancy = False
    STYLE.update(color=use_color, fancy=fancy)


def paint(text, *styles):
    """Wrap ``text`` in colour codes when colours are switched on."""
    if not STYLE["color"] or not styles:
        return text
    return f"\033[{';'.join(CODES[name] for name in styles)}m{text}\033[0m"


def rule(width):
    """A horizontal line of ``width`` characters."""
    return ("\u2500" if STYLE["fancy"] else "-") * width


def good(text):
    """Print a success message in green."""
    print(paint("  " + text, "green"))


def warn(text, indent="  "):
    """Print a refusal or problem in yellow."""
    print(paint(indent + text, "yellow"))


def banner():
    """Print the title once when the program starts."""
    flag = "\u2580\u2584" if STYLE["fancy"] else "#."
    print()
    print("  " + paint(flag * 20, "dim"))
    print("  " + paint("PIT", "bold", "red") + paint("WALL", "bold")
          + paint("   Formula One championship manager", "dim"))
    print("  " + paint(flag * 20, "dim"))


class Cancelled(Exception):
    """The user pressed Enter on a required prompt to go back to the menu."""


# ---------------------------------------------------------------- input

def ask(prompt, default=None):
    """Read one line. Empty input returns the default, or cancels."""
    suffix = f" [{default}]" if default is not None else ""
    text = input(f"  {prompt}{suffix}: ").strip()
    if text:
        return text
    if default is not None:
        return str(default)
    raise Cancelled


def ask_int(prompt, default=None, minimum=0):
    """Ask until the user types a whole number of at least ``minimum``."""
    while True:
        text = ask(prompt, default)
        try:
            value = int(text)
        except ValueError:
            warn("Please type a whole number.", '    ')
            continue
        if minimum <= value < 10**12:
            return value
        warn(f"Please type a number of at least {minimum}.", "    ")


def ask_date(prompt):
    """Ask until the user types a real date; return it as YYYY-MM-DD."""
    while True:
        text = ask(f"{prompt} (YYYY-MM-DD)")
        try:
            return datetime.datetime.strptime(text, "%Y-%m-%d").date().isoformat()
        except ValueError:
            warn("That is not a valid date.", '    ')


def confirm(prompt):
    """Ask a yes or no question. Anything but yes means no."""
    return input(f"  {prompt} (y/N): ").strip().lower() in ("y", "yes")


def ask_choice(prompt, rows, key):
    """Ask for the ``key`` value of one of ``rows`` and return that row."""
    by_key = {row[key]: row for row in rows}
    while True:
        value = ask_int(prompt)
        if value in by_key:
            return by_key[value]
        warn("That value is not in the list above.", '    ')


# ---------------------------------------------------------------- output

def cell(value, header):
    """Format one table value for printing."""
    if value is None:
        return "-"
    if header.startswith("Salary"):
        return f"{value:,.0f}"
    if isinstance(value, float) and value.is_integer() and header != "Avg finish":
        return str(int(value))
    return str(value)


def show(rows, columns):
    """Print rows as a table. ``columns`` is a list of (key, header)."""
    if not rows:
        print(paint("\n  (nothing to show)", "dim"))
        return
    table = [[cell(row[key], header) for key, header in columns]
             for row in rows]
    headers = [header for _, header in columns]
    widths = [max(len(line[i]) for line in table + [headers])
              for i in range(len(headers))]

    def line(values, style=False):
        """Pad one row to the column widths, then colour known statuses."""
        parts = []
        for value, width in zip(values, widths):
            padded = value.ljust(width)
            if style and value in STATUS_COLORS:
                padded = paint(padded, STATUS_COLORS[value])
            parts.append(padded)
        return "  " + "  ".join(parts)

    print()
    print(paint(line(headers), "bold"))
    print(paint(line([rule(w) for w in widths]), "dim"))
    for values in table:
        print(line(values, style=True))
    count = len(table)
    print(paint(f"  {count} row{'s' if count != 1 else ''}", "dim"))


# ---------------------------------------------------------------- pickers

def pick_season(db):
    """Ask for an existing season and return its year."""
    seasons = db.seasons()
    years = [row["season_year"] for row in seasons]
    print(paint("  Seasons: ", "dim") + ", ".join(map(str, years)))
    # Offer the latest season that actually has results.
    raced = [row["season_year"] for row in seasons if row["has_results"]]
    while True:
        year = ask_int("Season", default=(raced or years)[-1])
        if year in years:
            return year
        warn("No such season.", '    ')


def pick_race(db):
    """Ask for a season and round; return that race's row."""
    season = pick_season(db)
    races = db.races(season)
    if not races:
        raise RuleViolation("That season has no races.")
    show(races, [("round_number", "Round"), ("race_name", "Race"),
                 ("race_date", "Date"), ("status", "Status")])
    row = ask_choice("Round", races, "round_number")
    return db.race(season, row["round_number"])


def pick_driver(db, label="Driver"):
    """Search drivers by name until the user has chosen one."""
    while True:
        matches = db.find_drivers(ask(f"{label} name (or part of it)"))
        if len(matches) == 1:
            print(f"    -> {matches[0]['driver_name']}")
            return matches[0]
        if matches:
            show(matches, [("driver_id", "ID"), ("driver_name", "Driver"),
                           ("nationality", "Nationality")])
            return ask_choice("Driver ID", matches, "driver_id")
        warn("No driver matches that.", '    ')


# ---------------------------------------------------------------- reports

def driver_standings(db):
    """Option 1: drivers' championship table for a season."""
    season = pick_season(db)
    show(db.driver_standings(season),
         [("pos", "Pos"), ("driver_name", "Driver"), ("wins", "Wins"),
          ("total_points", "Points"), ("gap", "Gap")])


def constructor_standings(db):
    """Option 2: teams' championship table for a season."""
    season = pick_season(db)
    show(db.constructor_standings(season),
         [("pos", "Pos"), ("team_name", "Team"), ("wins", "Wins"),
          ("total_points", "Points"), ("gap", "Gap")])


def print_classification(db, race_id):
    """Print the finishing order of one race."""
    show(db.classification(race_id),
         [("finish_position", "Pos"), ("driver_number", "No."),
          ("driver_name", "Driver"), ("team_name", "Team"),
          ("grid_position", "Grid"), ("gained", "Gained"),
          ("points", "Points"), ("fastest", "Fastest lap"),
          ("status", "Status")])


def race_classification(db):
    """Option 3: choose a race and show its results."""
    race = pick_race(db)
    print("\n  " + paint(f"{race['season_year']} {race['race_name']}", "bold")
          + " (" + paint(race["status"], STATUS_COLORS.get(race["status"], "dim")) + ")")
    print_classification(db, race["race_id"])


def head_to_head(db):
    """Option 4: compare two drivers over shared races."""
    first = pick_driver(db, "First driver")
    second = pick_driver(db, "Second driver")
    if first["driver_id"] == second["driver_id"]:
        raise RuleViolation("Choose two different drivers.")
    season = ask_int("Season (0 for all)", default=0)
    a, b = first["driver_name"], second["driver_name"]
    print("\n  " + paint(f"{a} against {b}", "bold")
          + paint(", races both entered", "dim"))
    show(db.head_to_head(first["driver_id"], second["driver_id"],
                         season or None),
         [("season_year", "Season"), ("races", "Races"),
          ("a_ahead", f"{a.split()[-1]} ahead"),
          ("b_ahead", f"{b.split()[-1]} ahead"),
          ("a_points", f"{a.split()[-1]} pts"),
          ("b_points", f"{b.split()[-1]} pts")])


def driver_career(db):
    """Option 5: one driver's record by season and team."""
    driver = pick_driver(db)
    show(db.career(driver["driver_id"]),
         [("season_year", "Season"), ("team_name", "Team"), ("races", "Races"),
          ("wins", "Wins"), ("podiums", "Podiums"), ("retired", "Not finished"),
          ("avg_finish", "Avg finish"), ("points", "Points")])


def circuit_history(db):
    """Option 6: races and winners at matching circuits."""
    text = ask("Circuit, city or country (% for all)")
    show(db.circuit_history(text),
         [("circuit_name", "Circuit"), ("country", "Country"),
          ("season_year", "Season"), ("race_name", "Race"),
          ("status", "Status"), ("winner", "Winner")])


LINEUP_COLUMNS = [("contract_id", "Contract"), ("team_name", "Team"),
                  ("driver_number", "No."), ("driver_name", "Driver"),
                  ("nationality", "Nationality"), ("salary_usd", "Salary (USD)")]


def season_lineup(db):
    """Option 7: who drives for which team in a season."""
    season = pick_season(db)
    team = ask("Team name or part of it (% for all)", default="%")
    show(db.season_lineup(season, team), LINEUP_COLUMNS)


# ---------------------------------------------------------------- changes

def schedule_race(db):
    """Option 8: add a race to a season's calendar."""
    season = pick_season(db)
    show(db.races(season), [("round_number", "Round"), ("race_name", "Race"),
                            ("race_date", "Date")])
    circuits = db.circuits()
    show(circuits, [("circuit_id", "ID"), ("circuit_name", "Circuit"),
                    ("country", "Country")])
    circuit = ask_choice("Circuit ID", circuits, "circuit_id")
    name = ask("Race name")
    round_number = ask_int("Round number", minimum=1)
    date = ask_date("Race date")
    laps = ask_int("Scheduled laps", minimum=1)
    if confirm(f"Add {name}, round {round_number} of {season}?"):
        db.schedule_race(season, circuit["circuit_id"], name, round_number,
                         date, laps)
        good("Race scheduled.")


def sign_driver(db):
    """Option 9: give a driver a contract with a team."""
    season = pick_season(db)
    driver = pick_driver(db)
    current = [row for row in db.season_lineup(season)
               if row["driver_name"] == driver["driver_name"]]
    for row in current:
        warn(f"Note: already contracted to {row['team_name']} in {season}.", "    ")
    teams = db.teams()
    show(teams, [("team_id", "ID"), ("team_name", "Team"),
                 ("is_active", "Active")])
    team = ask_choice("Team ID", teams, "team_id")
    salary = ask_int("Salary in USD")
    if confirm(f"Sign {driver['driver_name']} to {team['team_name']} "
               f"for {season}?"):
        db.sign_driver(driver["driver_id"], team["team_id"], season, salary)
        good("Contract added.")


def driver_codes(entries):
    """Map timing-screen codes such as LEC or VER to driver IDs."""
    codes = {}
    for row in entries:
        code = row["last_name"][:3].upper()
        if code in codes:  # two drivers share three letters
            code = f"{code}{row['driver_id']}"
        codes[code] = row["driver_id"]
    return codes


def read_order(prompt, codes, taken, required):
    """Read a list of driver codes, rejecting unknown or repeated ones."""
    while True:
        words = input(f"  {prompt}: ").upper().replace(",", " ").split()
        if not words:
            if required:
                raise Cancelled
            return []
        unknown = [w for w in words if w not in codes]
        repeated = sorted({w for w in words
                           if words.count(w) > 1 or codes.get(w) in taken})
        if unknown:
            warn(f"Not in the entry list: {', '.join(unknown)}", "    ")
        elif repeated:
            warn(f"Listed twice: {', '.join(repeated)}", "    ")
        else:
            return [codes[w] for w in words]


def enter_results(db):
    """Option 10: type a finishing order and save it."""
    race = pick_race(db)
    db.check_open_for_results(race["race_id"])  # fail before any typing
    entries = db.entry_list(race["race_id"])
    codes = driver_codes(entries)
    code_of = {driver: code for code, driver in codes.items()}
    show([dict(row, code=code_of[row["driver_id"]]) for row in entries],
         [("code", "Code"), ("driver_number", "No."),
          ("driver_name", "Driver"), ("team_name", "Team")])
    names = {row["driver_id"]: row["driver_name"] for row in entries}

    print("\n  Type driver codes separated by spaces.")
    finishers = read_order("Finishing order, winner first", codes,
                           set(), required=True)
    retired = read_order("Did not finish (Enter for none)", codes,
                         set(finishers), required=False)
    starters = finishers + retired
    quickest = read_order("Fastest lap (Enter for none)", codes,
                          set(), required=False)
    fastest = quickest[0] if quickest else None
    if fastest is not None and fastest not in starters:
        raise RuleViolation("The fastest lap must belong to a listed driver.")
    order = read_order("Starting grid, pole first (Enter to skip)", codes,
                       set(), required=False)
    grid = {driver: position for position, driver in enumerate(order, start=1)}

    print(f"\n  Winner: {names[finishers[0]]}; {len(finishers)} finished, "
          f"{len(retired)} did not.")
    if confirm("Save these results?"):
        count = db.enter_results(race["race_id"], finishers, retired,
                                 fastest, grid)
        good(f"Saved {count} results. The race is now COMPLETED.")
        print_classification(db, race["race_id"])


def disqualify_driver(db):
    """Option 11: disqualify a driver and re-rank the race."""
    race = pick_race(db)
    if race["status"] != "COMPLETED" or not db.classification(race["race_id"]):
        raise RuleViolation("That race has no official results.")
    print_classification(db, race["race_id"])
    driver = pick_driver(db, "Driver to disqualify")
    if confirm(f"Disqualify {driver['driver_name']} and re-rank?"):
        moved = db.disqualify(race["race_id"], driver["driver_id"])
        good(f"Done. {moved} drivers moved up a place.")
        print_classification(db, race["race_id"])


def change_race(db):
    """Option 12: move a scheduled race or cancel it."""
    race = pick_race(db)
    print("  1. New date    2. Cancel the race")
    action = ask_int("Action", minimum=1)
    if action == 1:
        date = ask_date("New date")
        db.reschedule_race(race["race_id"], date)
        good(f"{race['race_name']} moved to {date}.")
    elif action == 2:
        if confirm(f"Cancel {race['race_name']}?"):
            db.cancel_race(race["race_id"])
            good("Race cancelled.")
    else:
        warn("Unknown action.")


def delete_race(db):
    """Option 13: remove a race that has no results."""
    race = pick_race(db)
    if confirm(f"Permanently delete {race['season_year']} {race['race_name']}?"):
        db.delete_race(race["race_id"])
        good("Race deleted.")


def release_contract(db):
    """Option 14: remove a contract that has not been raced."""
    season = pick_season(db)
    team = ask("Team name or part of it (% for all)", default="%")
    rows = db.season_lineup(season, team)
    if not rows:
        raise RuleViolation("No contracts match.")
    show(rows, LINEUP_COLUMNS)
    row = ask_choice("Contract number", rows, "contract_id")
    if confirm(f"Release {row['driver_name']} from {row['team_name']}?"):
        db.release_contract(row["contract_id"])
        good("Contract released.")


def audit_log(db):
    """Option 15: recent result changes recorded by triggers."""
    count = ask_int("How many entries", default=15, minimum=1)
    show(db.audit_log(count),
         [("logged_at", "Logged (UTC)"), ("action", "Action"),
          ("season_year", "Season"), ("race_name", "Race"),
          ("driver_name", "Driver"), ("note", "Change")])


# ------------------------------------------- drivers, teams, circuits

def ask_optional(prompt, convert=str, current=None):
    """Read a value that may be left out.

    Enter keeps ``current`` (None when adding). A single '-' clears it.
    """
    while True:
        shown = f" [{current}]" if current is not None else " (optional)"
        text = input(f"  {prompt}{shown}: ").strip()
        if not text:
            return current
        if text == "-":
            return None
        try:
            value = convert(text)
        except ValueError:
            warn("That is not a valid value.", '    ')
            continue
        if isinstance(value, (int, float)) and not 0 < value < 10**6:
            warn("Please type a positive number.", '    ')
            continue
        return value


def iso_date(text):
    """Convert text to YYYY-MM-DD, raising ValueError if invalid."""
    return datetime.datetime.strptime(text, "%Y-%m-%d").date().isoformat()


def ask_active(current):
    """Ask whether a record is active, defaulting to its current value."""
    answer = ask("Active? (y/n)", default="y" if current else "n")
    return answer.lower().startswith("y")


def add_or_edit(thing):
    """Ask whether to add (1) or edit (2) a record."""
    print(f"  1. Add a {thing}    2. Edit a {thing}")
    action = ask_int("Action", minimum=1)
    if action not in (1, 2):
        raise RuleViolation("Choose 1 or 2.")
    return action


def manage_drivers(db):
    """Option 16: add a driver, or edit car number and status."""
    if add_or_edit("driver") == 1:
        first, last = ask("First name"), ask("Last name")
        nationality = ask("Nationality")
        born = ask_optional("Date of birth (YYYY-MM-DD)", iso_date)
        number = ask_optional("Car number", int)
        db.add_driver(first, last, nationality, born, number)
        good(f"Added {first} {last}.")
        return
    row = db.driver(pick_driver(db)["driver_id"])
    print("  Enter keeps a value, '-' clears it.")
    number = ask_optional("Car number", int, row["driver_number"])
    db.update_driver(row["driver_id"], number, ask_active(row["is_active"]))
    good("Driver updated.")


def remove_driver(db):
    """Option 17: delete a driver who has never raced."""
    row = pick_driver(db)
    contracts = db.check_removable(row["driver_id"])
    if confirm(f"Remove {row['driver_name']} and {contracts} contract(s)?"):
        db.remove_driver(row["driver_id"])
        good("Driver removed.")


def manage_teams(db):
    """Option 18: add a team, or edit its details and status."""
    if add_or_edit("team") == 1:
        name, country = ask("Team name"), ask("Base country")
        principal = ask_optional("Team principal")
        power_unit = ask_optional("Power unit")
        founded = ask_optional("Founded (year)", int)
        db.add_team(name, country, principal, power_unit, founded)
        good(f"Added {name}.")
        return
    teams = db.teams()
    show(teams, [("team_id", "ID"), ("team_name", "Team"),
                 ("is_active", "Active")])
    row = db.team(ask_choice("Team ID", teams, "team_id")["team_id"])
    print("  Enter keeps a value, '-' clears it.")
    principal = ask_optional("Team principal", str, row["team_principal"])
    power_unit = ask_optional("Power unit", str, row["power_unit"])
    db.update_team(row["team_id"], principal, power_unit,
                   ask_active(row["is_active"]))
    good("Team updated.")


def manage_circuits(db):
    """Option 19: add a circuit, or edit its measurements."""
    if add_or_edit("circuit") == 1:
        name, country = ask("Circuit name"), ask("Country")
        city = ask_optional("City")
        length = ask_optional("Length in km", float)
        turns = ask_optional("Number of turns", int)
        db.add_circuit(name, country, city, length, turns)
        good(f"Added {name}.")
        return
    circuits = db.circuits()
    show(circuits, [("circuit_id", "ID"), ("circuit_name", "Circuit"),
                    ("country", "Country")])
    row = db.circuit(
        ask_choice("Circuit ID", circuits, "circuit_id")["circuit_id"])
    print("  Enter keeps a value, '-' clears it.")
    length = ask_optional("Length in km", float, row["length_km"])
    turns = ask_optional("Number of turns", int, row["number_of_turns"])
    record = ask_optional("Lap record in seconds", float,
                          row["lap_record_seconds"])
    db.update_circuit(row["circuit_id"], length, turns, record)
    good("Circuit updated.")


def add_season(db):
    """Option 20: create a new season."""
    year = ask_int("Season year", minimum=1950)
    start = ask_date("Start date")
    end = ask_date("End date")
    rounds = ask_int("Number of rounds", minimum=1)
    db.add_season(year, start, end, rounds)
    good(f"Season {year} added.")


# ---------------------------------------------------------------- menu

MENU = [
    ("Reports", [
        ("Driver standings", driver_standings),
        ("Constructor standings", constructor_standings),
        ("Race classification", race_classification),
        ("Head-to-head comparison", head_to_head),
        ("Driver career summary", driver_career),
        ("Circuit history", circuit_history),
        ("Season line-up", season_lineup),
    ]),
    ("Race control (changes data)", [
        ("Schedule a race", schedule_race),
        ("Sign a driver", sign_driver),
        ("Enter race results", enter_results),
        ("Disqualify a driver and re-rank", disqualify_driver),
        ("Move or cancel a race", change_race),
        ("Delete a race", delete_race),
        ("Release a contract", release_contract),
        ("Results audit log", audit_log),
    ]),
    ("Records", [
        ("Add or edit a driver", manage_drivers),
        ("Remove a driver", remove_driver),
        ("Add or edit a team", manage_teams),
        ("Add or edit a circuit", manage_circuits),
        ("Add a season", add_season),
    ]),
]
ACTIONS = [item for _, items in MENU for item in items]


def explain(error):
    """Turn a constraint error into a sentence a user can act on."""
    text = str(error)
    if "FOREIGN KEY" in text:
        return "Other records still depend on this one (foreign key)."
    if "UNIQUE" in text and "round_number" in text:
        return "That season already has a race in that round."
    taken = {"Drivers.driver_number": "That car number is already taken.",
             "Teams.team_name": "A team with that name already exists.",
             "Circuits.circuit_name": "A circuit with that name already exists.",
             "Seasons.season_year": "That season already exists."}
    for column, message in taken.items():
        if text.endswith(column):
            return message
    if "UNIQUE" in text and "Contracts" in text:
        return "That driver already has this contract."
    return text + "."


def print_menu():
    """Print the numbered menu, grouped by section."""
    print()
    number = 1
    for section, items in MENU:
        print("  " + paint(section.upper(), "bold", "red"))
        for label, _ in items:
            print("   " + paint(f"{number:>2}", "bold") + "  " + label)
            number += 1
        print()
    print("   " + paint(" 0", "bold") + "  " + paint("Quit", "dim"))


def run_menu(db):
    """Main loop: run the chosen option and report any refusal."""
    while True:
        print_menu()
        try:
            choice = input(paint("  Choose", "bold", "red") + " > ").strip()
            if choice == "0":
                return
            if not (choice.isdecimal() and 1 <= int(choice) <= len(ACTIONS)):
                warn(f"Type a number from 0 to {len(ACTIONS)}.")
                continue
            label, action = ACTIONS[int(choice) - 1]
            print("\n  " + paint(label, "bold", "red") + "  "
                  + paint("(press Enter on an empty prompt to go back)", "dim"))
            print("  " + paint(rule(len(label)), "red"))
            action(db)
        except Cancelled:
            print(paint("  Back to the menu.", "dim"))
        except RuleViolation as error:
            warn(f"Not done: {error}")
        except sqlite3.IntegrityError as error:
            print(paint("  The database refused the change: ", "bold", "red")
                  + explain(error))
        except sqlite3.OperationalError as error:
            print(paint(f"  Database error: {error}", "red"))
        except (EOFError, KeyboardInterrupt):
            print()
            return


def open_database(path, reset):
    """Create the working copy if needed, then apply the SQL script."""
    path = Path(path).resolve()
    if reset and path == SOURCE_DB:
        sys.exit("--reset will not overwrite the Checkpoint 2 database.")
    if reset or not path.exists():
        if not SOURCE_DB.exists():
            sys.exit(f"Put {SOURCE_DB.name} in {HERE} and run again.")
        shutil.copyfile(SOURCE_DB, path)
        print(paint(f"  Created {path.name} from {SOURCE_DB.name}.", "dim"))
    db = PitWallDB(path)
    db.run_script(SQL_SCRIPT)
    return db


def main():
    """Read the command line, open the database and start the menu."""
    parser = argparse.ArgumentParser(description="PitWall menu application")
    parser.add_argument("--db", default=DEFAULT_DB, help="database file to use")
    parser.add_argument("--plain", action="store_true",
                        help="no colours or line drawing")
    parser.add_argument("--reset", action="store_true",
                        help="recopy the Checkpoint 2 data before starting")
    args = parser.parse_args()
    configure_style(args.plain)
    banner()
    db = open_database(args.db, args.reset)
    try:
        run_menu(db)
    finally:
        db.close()
    print(paint("\n  Goodbye.", "dim"))


if __name__ == "__main__":
    main()