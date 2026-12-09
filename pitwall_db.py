"""PitWall data access layer.

CSE 111 Fall 2026. Team: Devin Dhami, Shaaz Saleem

Every query and data change the application makes lives in this module. User
input is never pasted into SQL text: it is always passed as a bound parameter
('?'), so SQLite treats it strictly as data.

Changes that touch more than one row run inside ``with self.conn:``, which
commits if every statement succeeds and rolls all of them back otherwise.
"""

import datetime
import sqlite3

# Championship points for finishing positions 1 to 10.
POINTS = (25, 18, 15, 12, 10, 8, 6, 4, 2, 1)

# A top-ten finisher with the fastest lap earned one extra point up to 2024.
LAST_FASTEST_LAP_BONUS_SEASON = 2024


class RuleViolation(Exception):
    """A change that breaks a championship rule. The message is shown as is."""


def points_for(season_year, finish_position, fastest_lap):
    """Return the points earned by one classified finishing position."""
    if finish_position is None or finish_position > len(POINTS):
        return 0
    points = POINTS[finish_position - 1]
    if fastest_lap and season_year <= LAST_FASTEST_LAP_BONUS_SEASON:
        points += 1
    return points


class PitWallDB:
    """One open connection to the PitWall database."""

    def __init__(self, path):
        """Open the database file at ``path``."""
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        # SQLite ignores foreign keys unless each connection turns them on.
        self.conn.execute("PRAGMA foreign_keys = ON")

    def close(self):
        """Close the connection."""
        self.conn.close()

    def run_script(self, path):
        """Run a .sql file (used for the views, triggers and indexes)."""
        with open(path, encoding="utf-8") as handle:
            self.conn.executescript(handle.read())

    def _all(self, sql, params=()):
        """Run a query and return every row."""
        return self.conn.execute(sql, params).fetchall()

    def _one(self, sql, params=()):
        """Run a query and return the first row, or None."""
        return self.conn.execute(sql, params).fetchone()

    # ------------------------------------------------------------ lookups

    def seasons(self):
        """All seasons, each flagged if it has any results."""
        return self._all(
            """
            SELECT s.season_year,
                   EXISTS (SELECT 1 FROM Races r
                           JOIN RaceResults rr ON rr.race_id = r.race_id
                           WHERE r.season_year = s.season_year) AS has_results
            FROM Seasons s
            ORDER BY s.season_year
            """)

    def races(self, season_year):
        """The calendar of one season in round order."""
        return self._all(
            """
            SELECT r.race_id, r.round_number, r.race_name, c.circuit_name,
                   r.race_date, r.status
            FROM Races r
            JOIN Circuits c ON c.circuit_id = r.circuit_id
            WHERE r.season_year = ?
            ORDER BY r.round_number
            """, (season_year,))

    def race(self, season_year, round_number):
        """One race found by season and round, or None."""
        return self._one(
            "SELECT * FROM Races WHERE season_year = ? AND round_number = ?",
            (season_year, round_number))

    def circuits(self):
        """All circuits by name."""
        return self._all(
            "SELECT circuit_id, circuit_name, country FROM Circuits "
            "ORDER BY circuit_name")

    def teams(self):
        """All teams by name, with their active flag."""
        return self._all(
            "SELECT team_id, team_name, is_active FROM Teams ORDER BY team_name")

    def find_drivers(self, text):
        """Drivers whose full name contains ``text`` (case-insensitive)."""
        return self._all(
            """
            SELECT driver_id, driver_number,
                   first_name || ' ' || last_name AS driver_name, nationality
            FROM Drivers
            WHERE first_name || ' ' || last_name LIKE ?
            ORDER BY last_name, first_name
            """, (f"%{text}%",))

    def entry_list(self, race_id):
        """Drivers contracted for the season of a race, one row per driver.

        A driver who changed teams mid-season is listed with the contract that
        started most recently on or before the race date.
        """
        rows = self._all(
            """
            SELECT d.driver_id, d.driver_number, d.last_name,
                   d.first_name || ' ' || d.last_name AS driver_name,
                   t.team_id, t.team_name,
                   c.start_date, r.race_date
            FROM Races r
            JOIN Contracts c ON c.season_year = r.season_year
            JOIN Drivers d   ON d.driver_id = c.driver_id
            JOIN Teams t     ON t.team_id = c.team_id
            WHERE r.race_id = ?
            ORDER BY d.driver_id,
                     (c.start_date IS NULL OR c.start_date <= r.race_date),
                     c.start_date
            """, (race_id,))
        latest = {row["driver_id"]: row for row in rows}  # last row wins
        return sorted(latest.values(),
                      key=lambda row: (row["team_name"], row["driver_name"]))

    def driver(self, driver_id):
        """Every column of one driver."""
        return self._one("SELECT * FROM Drivers WHERE driver_id = ?",
                         (driver_id,))

    def team(self, team_id):
        """Every column of one team."""
        return self._one("SELECT * FROM Teams WHERE team_id = ?", (team_id,))

    def circuit(self, circuit_id):
        """Every column of one circuit."""
        return self._one("SELECT * FROM Circuits WHERE circuit_id = ?",
                         (circuit_id,))

    # ------------------------------------------------------------ reports

    def driver_standings(self, season_year):
        """View query ranked with a window function."""
        return self._all(
            """
            SELECT RANK() OVER (ORDER BY total_points DESC, wins DESC) AS pos,
                   driver_name, wins, total_points,
                   MAX(total_points) OVER () - total_points AS gap
            FROM DriverStandings
            WHERE season_year = ?
            ORDER BY pos, driver_name
            """, (season_year,))

    def constructor_standings(self, season_year):
        """Team standings from the view, ranked."""
        return self._all(
            """
            SELECT RANK() OVER (ORDER BY total_points DESC, wins DESC) AS pos,
                   team_name, wins, total_points,
                   MAX(total_points) OVER () - total_points AS gap
            FROM ConstructorStandings
            WHERE season_year = ?
            ORDER BY pos, team_name
            """, (season_year,))

    def classification(self, race_id):
        """Finishing order of one race (four-table join)."""
        return self._all(
            """
            SELECT rr.finish_position, d.driver_number,
                   d.first_name || ' ' || d.last_name AS driver_name,
                   t.team_name, rr.grid_position,
                   rr.grid_position - rr.finish_position AS gained,
                   rr.points,
                   CASE WHEN rr.fastest_lap THEN 'yes' ELSE '' END AS fastest,
                   rr.status
            FROM RaceResults rr
            JOIN Drivers d ON d.driver_id = rr.driver_id
            JOIN Teams t   ON t.team_id = rr.team_id
            WHERE rr.race_id = ?
            ORDER BY rr.finish_position IS NULL, rr.finish_position, d.last_name
            """, (race_id,))

    def head_to_head(self, driver_a, driver_b, season_year=None):
        """Compare two drivers over the races both entered (CTE, self-join)."""
        return self._all(
            """
            WITH shared AS (
                SELECT r.season_year,
                       a.finish_position AS pos_a, b.finish_position AS pos_b,
                       a.points AS pts_a, b.points AS pts_b
                FROM RaceResults a
                JOIN RaceResults b ON b.race_id = a.race_id
                JOIN Races r       ON r.race_id = a.race_id
                WHERE a.driver_id = ? AND b.driver_id = ?
                  AND r.status = 'COMPLETED'
                  AND (? IS NULL OR r.season_year = ?)
            )
            SELECT season_year,
                   COUNT(*) AS races,
                   SUM(CASE WHEN pos_a IS NOT NULL
                             AND (pos_b IS NULL OR pos_a < pos_b)
                            THEN 1 ELSE 0 END) AS a_ahead,
                   SUM(CASE WHEN pos_b IS NOT NULL
                             AND (pos_a IS NULL OR pos_b < pos_a)
                            THEN 1 ELSE 0 END) AS b_ahead,
                   SUM(pts_a) AS a_points,
                   SUM(pts_b) AS b_points
            FROM shared
            GROUP BY season_year
            ORDER BY season_year
            """, (driver_a, driver_b, season_year, season_year))

    def career(self, driver_id):
        """One line per season and team for a driver (grouped aggregates)."""
        return self._all(
            """
            SELECT r.season_year, t.team_name,
                   COUNT(*) AS races,
                   COUNT(CASE WHEN rr.finish_position = 1 THEN 1 END) AS wins,
                   COUNT(CASE WHEN rr.finish_position <= 3 THEN 1 END) AS podiums,
                   COUNT(CASE WHEN rr.status <> 'FINISHED' THEN 1 END) AS retired,
                   ROUND(AVG(rr.finish_position), 1) AS avg_finish,
                   SUM(rr.points) AS points
            FROM RaceResults rr
            JOIN Races r ON r.race_id = rr.race_id
            JOIN Teams t ON t.team_id = rr.team_id
            WHERE rr.driver_id = ? AND r.status = 'COMPLETED'
            GROUP BY r.season_year, t.team_id, t.team_name
            ORDER BY r.season_year
            """, (driver_id,))

    def circuit_history(self, text):
        """Races and winners per circuit, keeping circuits with no race."""
        pattern = f"%{text}%"
        return self._all(
            """
            SELECT c.circuit_name, c.country, r.season_year, r.race_name,
                   r.status, d.first_name || ' ' || d.last_name AS winner
            FROM Circuits c
            LEFT JOIN Races r        ON r.circuit_id = c.circuit_id
            LEFT JOIN RaceResults rr ON rr.race_id = r.race_id
                                    AND rr.finish_position = 1
            LEFT JOIN Drivers d      ON d.driver_id = rr.driver_id
            WHERE c.circuit_name LIKE ? OR c.country LIKE ? OR c.city LIKE ?
            ORDER BY c.circuit_name, r.season_year
            """, (pattern, pattern, pattern))

    def season_lineup(self, season_year, team_text=""):
        """Contracts of a season, optionally filtered by team name."""
        return self._all(
            """
            SELECT c.contract_id, t.team_name, d.driver_number,
                   d.first_name || ' ' || d.last_name AS driver_name,
                   d.nationality, c.salary_usd
            FROM Contracts c
            JOIN Drivers d ON d.driver_id = c.driver_id
            JOIN Teams t   ON t.team_id = c.team_id
            WHERE c.season_year = ? AND t.team_name LIKE ?
            ORDER BY t.team_name, d.last_name
            """, (season_year, f"%{team_text}%"))

    def audit_log(self, limit):
        """Latest result changes, written by triggers."""
        return self._all(
            """
            SELECT a.logged_at, a.action, r.season_year, r.race_name,
                   d.first_name || ' ' || d.last_name AS driver_name, a.note
            FROM ResultsAudit a
            LEFT JOIN Races r   ON r.race_id = a.race_id
            LEFT JOIN Drivers d ON d.driver_id = a.driver_id
            ORDER BY a.audit_id DESC
            LIMIT ?
            """, (limit,))

    # ------------------------------------------------------------ changes

    def schedule_race(self, season_year, circuit_id, name, round_number,
                      race_date, laps):
        """Insert a race and return its new race_id."""
        with self.conn:
            cursor = self.conn.execute(
                """
                INSERT INTO Races (season_year, circuit_id, race_name,
                                   round_number, race_date, scheduled_laps)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (season_year, circuit_id, name, round_number, race_date, laps))
        return cursor.lastrowid

    def sign_driver(self, driver_id, team_id, season_year, salary):
        """Add a contract that runs for the whole season."""
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO Contracts (driver_id, team_id, season_year,
                                       salary_usd, start_date, end_date)
                SELECT ?, ?, season_year, ?, start_date, end_date
                FROM Seasons
                WHERE season_year = ?
                """, (driver_id, team_id, salary, season_year))

    def check_open_for_results(self, race_id):
        """Raise RuleViolation unless results may be entered for this race."""
        race = self._one(
            "SELECT status, race_date FROM Races WHERE race_id = ?", (race_id,))
        if race["status"] == "CANCELLED":
            raise RuleViolation("That race was cancelled.")
        if race["race_date"] > datetime.date.today().isoformat():
            raise RuleViolation("That race has not been run yet.")
        count = self._one(
            "SELECT COUNT(*) AS n FROM RaceResults WHERE race_id = ?",
            (race_id,))
        if count["n"]:
            raise RuleViolation("That race already has results.")

    def enter_results(self, race_id, finishers, retired, fastest=None,
                      grid=None):
        """Insert a whole classification and mark the race COMPLETED.

        finishers -- driver_ids in finishing order, winner first
        retired   -- driver_ids recorded as DNF
        fastest   -- driver_id with the fastest lap, or None
        grid      -- {driver_id: starting position}, may be empty
        Returns the number of result rows inserted.
        """
        self.check_open_for_results(race_id)
        season = self._one(
            "SELECT season_year FROM Races WHERE race_id = ?",
            (race_id,))["season_year"]
        team_of = {row["driver_id"]: row["team_id"]
                   for row in self.entry_list(race_id)}
        grid = grid or {}

        rows = [(driver, position, "FINISHED")
                for position, driver in enumerate(finishers, start=1)]
        rows += [(driver, None, "DNF") for driver in retired]

        with self.conn:  # all rows and the status change, or nothing
            for driver, position, status in rows:
                quickest = driver == fastest
                self.conn.execute(
                    """
                    INSERT INTO RaceResults (race_id, driver_id, team_id,
                        grid_position, finish_position, points, fastest_lap,
                        status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (race_id, driver, team_of.get(driver), grid.get(driver),
                     position, points_for(season, position, quickest),
                     int(quickest), status))
            self.conn.execute(
                "UPDATE Races SET status = 'COMPLETED' WHERE race_id = ?",
                (race_id,))
        return len(rows)

    def disqualify(self, race_id, driver_id):
        """Disqualify one driver and move everyone behind up a place.

        Returns the number of drivers who gained a position.
        """
        with self.conn:
            target = self._one(
                """
                SELECT rr.finish_position, rr.status, r.season_year
                FROM RaceResults rr
                JOIN Races r ON r.race_id = rr.race_id
                WHERE rr.race_id = ? AND rr.driver_id = ?
                """, (race_id, driver_id))
            if target is None:
                raise RuleViolation("That driver has no result in this race.")
            if target["status"] == "DSQ":
                raise RuleViolation("That driver is already disqualified.")

            self.conn.execute(
                """
                UPDATE RaceResults
                SET status = 'DSQ', finish_position = NULL, points = 0,
                    fastest_lap = 0
                WHERE race_id = ? AND driver_id = ?
                """, (race_id, driver_id))

            if target["finish_position"] is None:
                return 0
            behind = self._all(
                """
                SELECT driver_id, finish_position, fastest_lap, status, points
                FROM RaceResults
                WHERE race_id = ? AND finish_position > ?
                ORDER BY finish_position
                """, (race_id, target["finish_position"]))
            for row in behind:
                position = row["finish_position"] - 1
                points = row["points"]
                if row["status"] == "FINISHED":
                    points = points_for(target["season_year"], position,
                                        row["fastest_lap"])
                self.conn.execute(
                    """
                    UPDATE RaceResults SET finish_position = ?, points = ?
                    WHERE race_id = ? AND driver_id = ?
                    """, (position, points, race_id, row["driver_id"]))
        return len(behind)

    def reschedule_race(self, race_id, new_date):
        """Change the date of a SCHEDULED race."""
        self._change_scheduled(
            "UPDATE Races SET race_date = ? "
            "WHERE race_id = ? AND status = 'SCHEDULED'", (new_date, race_id))

    def cancel_race(self, race_id):
        """Mark a SCHEDULED race as CANCELLED."""
        self._change_scheduled(
            "UPDATE Races SET status = 'CANCELLED' "
            "WHERE race_id = ? AND status = 'SCHEDULED'", (race_id,))

    def _change_scheduled(self, sql, params):
        """Run an UPDATE and refuse if no scheduled race matched."""
        with self.conn:
            if self.conn.execute(sql, params).rowcount == 0:
                raise RuleViolation("Only a SCHEDULED race can be changed.")

    def delete_race(self, race_id):
        """Delete a race. Foreign keys block this if results exist."""
        with self.conn:
            self.conn.execute("DELETE FROM Races WHERE race_id = ?", (race_id,))

    def release_contract(self, contract_id):
        """Delete a contract. A trigger blocks this if the driver has raced."""
        with self.conn:
            self.conn.execute(
                "DELETE FROM Contracts WHERE contract_id = ?", (contract_id,))

    # ------------------------------------------- drivers, teams, circuits

    def _write(self, sql, params):
        """Run one INSERT or UPDATE in its own transaction."""
        with self.conn:
            return self.conn.execute(sql, params).lastrowid

    def add_driver(self, first, last, nationality, born, number):
        """Insert a driver. Birth date and car number may be None."""
        return self._write(
            "INSERT INTO Drivers (first_name, last_name, nationality, "
            "date_of_birth, driver_number) VALUES (?, ?, ?, ?, ?)",
            (first, last, nationality, born, number))

    def update_driver(self, driver_id, number, is_active):
        """Change a driver's car number and active flag."""
        self._write(
            "UPDATE Drivers SET driver_number = ?, is_active = ? "
            "WHERE driver_id = ?", (number, int(is_active), driver_id))

    def check_removable(self, driver_id):
        """Refuse if the driver has raced. Returns their contract count."""
        raced = self.conn.execute(
            "SELECT COUNT(*) FROM RaceResults WHERE driver_id = ?",
            (driver_id,)).fetchone()[0]
        if raced:
            raise RuleViolation(
                "That driver has race results, so the record is kept. "
                "Use 'Add or edit a driver' to mark them inactive.")
        return self.conn.execute(
            "SELECT COUNT(*) FROM Contracts WHERE driver_id = ?",
            (driver_id,)).fetchone()[0]

    def remove_driver(self, driver_id):
        """Delete a driver who has never raced, along with their contracts.

        Both deletes share one transaction, so neither happens alone.
        """
        self.check_removable(driver_id)
        with self.conn:
            self.conn.execute(
                "DELETE FROM Contracts WHERE driver_id = ?", (driver_id,))
            self.conn.execute(
                "DELETE FROM Drivers WHERE driver_id = ?", (driver_id,))

    def add_team(self, name, country, principal, power_unit, founded):
        """Insert a team. The last three values may be None."""
        return self._write(
            "INSERT INTO Teams (team_name, base_country, team_principal, "
            "power_unit, founded_year) VALUES (?, ?, ?, ?, ?)",
            (name, country, principal, power_unit, founded))

    def update_team(self, team_id, principal, power_unit, is_active):
        """Change a team's principal, power unit and active flag."""
        self._write(
            "UPDATE Teams SET team_principal = ?, power_unit = ?, "
            "is_active = ? WHERE team_id = ?",
            (principal, power_unit, int(is_active), team_id))

    def add_circuit(self, name, country, city, length_km, turns):
        """Insert a circuit. The last three values may be None."""
        return self._write(
            "INSERT INTO Circuits (circuit_name, country, city, length_km, "
            "number_of_turns) VALUES (?, ?, ?, ?, ?)",
            (name, country, city, length_km, turns))

    def update_circuit(self, circuit_id, length_km, turns, lap_record):
        """Change a circuit's length, turns and lap record."""
        self._write(
            "UPDATE Circuits SET length_km = ?, number_of_turns = ?, "
            "lap_record_seconds = ? WHERE circuit_id = ?",
            (length_km, turns, lap_record, circuit_id))

    def add_season(self, year, start_date, end_date, rounds):
        """Insert a season after checking its dates are in order."""
        if end_date <= start_date:
            raise RuleViolation("The season must end after it starts.")
        self._write(
            "INSERT INTO Seasons (season_year, start_date, end_date, "
            "number_of_rounds) VALUES (?, ?, ?, ?)",
            (year, start_date, end_date, rounds))