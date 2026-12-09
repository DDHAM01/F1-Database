-- PitWall: SQL added after Checkpoint 2.
-- CSE 111 Fall 2026. Team: Devin Dhami, Shaaz Saleem
--
-- No table changes. This script adds two views, five rule triggers, two audit
-- triggers and three indexes. Every statement uses IF NOT EXISTS, so it is safe to run again;
-- the application runs it each time it starts.

-- ---------------------------------------------------------------- views
-- Same definition as in Checkpoint 2.
CREATE VIEW IF NOT EXISTS DriverStandings AS
SELECT r.season_year, d.driver_id,
       d.first_name || ' ' || d.last_name AS driver_name,
       COUNT(CASE WHEN rr.finish_position = 1 THEN 1 END) AS wins,
       SUM(rr.points) AS total_points
FROM RaceResults rr
JOIN Races   r ON rr.race_id   = r.race_id
JOIN Drivers d ON rr.driver_id = d.driver_id
WHERE r.status = 'COMPLETED'
GROUP BY r.season_year, d.driver_id, driver_name
ORDER BY r.season_year, total_points DESC;

-- Team championship, computed from the same results.
CREATE VIEW IF NOT EXISTS ConstructorStandings AS
SELECT r.season_year, t.team_id, t.team_name,
       COUNT(CASE WHEN rr.finish_position = 1 THEN 1 END) AS wins,
       SUM(rr.points) AS total_points
FROM RaceResults rr
JOIN Races r ON rr.race_id = r.race_id
JOIN Teams t ON rr.team_id = t.team_id
WHERE r.status = 'COMPLETED'
GROUP BY r.season_year, t.team_id, t.team_name;

-- ---------------------------------------------------------------- triggers
CREATE TRIGGER IF NOT EXISTS trg_cp3_no_results_if_cancelled
BEFORE INSERT ON RaceResults
WHEN (SELECT status FROM Races WHERE race_id = NEW.race_id) = 'CANCELLED'
BEGIN
    SELECT RAISE(ABORT, 'Results cannot be entered for a cancelled race');
END;

CREATE TRIGGER IF NOT EXISTS trg_cp3_result_needs_contract
BEFORE INSERT ON RaceResults
WHEN NOT EXISTS (
    SELECT 1
    FROM Contracts c
    JOIN Races r ON r.season_year = c.season_year
    WHERE r.race_id = NEW.race_id
      AND c.driver_id = NEW.driver_id
      AND c.team_id = NEW.team_id
)
BEGIN
    SELECT RAISE(ABORT, 'Driver has no contract with that team for this season');
END;

CREATE TRIGGER IF NOT EXISTS trg_cp3_one_driver_per_position
BEFORE INSERT ON RaceResults
WHEN NEW.finish_position IS NOT NULL AND EXISTS (
    SELECT 1 FROM RaceResults
    WHERE race_id = NEW.race_id AND finish_position = NEW.finish_position
)
BEGIN
    SELECT RAISE(ABORT, 'Two drivers cannot share a finishing position');
END;

CREATE TRIGGER IF NOT EXISTS trg_cp3_no_signing_inactive_team
BEFORE INSERT ON Contracts
WHEN (SELECT is_active FROM Teams WHERE team_id = NEW.team_id) = 0
BEGIN
    SELECT RAISE(ABORT, 'Cannot sign a driver to an inactive team');
END;

CREATE TRIGGER IF NOT EXISTS trg_cp3_keep_raced_contract
BEFORE DELETE ON Contracts
WHEN EXISTS (
    SELECT 1
    FROM RaceResults rr
    JOIN Races r ON r.race_id = rr.race_id
    WHERE rr.driver_id = OLD.driver_id
      AND rr.team_id = OLD.team_id
      AND r.season_year = OLD.season_year
)
BEGIN
    SELECT RAISE(ABORT, 'This contract has race results and cannot be released');
END;

-- ---------------------------------------------------------------- audit trail
CREATE TRIGGER IF NOT EXISTS trg_cp3_audit_result_insert
AFTER INSERT ON RaceResults
BEGIN
    INSERT INTO ResultsAudit (action, race_id, driver_id, note)
    VALUES ('INSERT', NEW.race_id, NEW.driver_id,
            'place ' || COALESCE(NEW.finish_position, NEW.status)
            || ', ' || NEW.points || ' pts');
END;

CREATE TRIGGER IF NOT EXISTS trg_cp3_audit_result_update
AFTER UPDATE ON RaceResults
WHEN OLD.status <> NEW.status
  OR OLD.finish_position IS NOT NEW.finish_position
  OR OLD.points <> NEW.points
BEGIN
    INSERT INTO ResultsAudit (action, race_id, driver_id, note)
    VALUES ('UPDATE', NEW.race_id, NEW.driver_id,
            'place ' || COALESCE(OLD.finish_position, OLD.status)
            || ' to ' || COALESCE(NEW.finish_position, NEW.status)
            || ', ' || OLD.points || ' to ' || NEW.points || ' pts');
END;

-- ---------------------------------------------------------------- indexes
CREATE INDEX IF NOT EXISTS idx_cp3_results_driver ON RaceResults (driver_id);
CREATE INDEX IF NOT EXISTS idx_cp3_results_team   ON RaceResults (team_id);
CREATE INDEX IF NOT EXISTS idx_cp3_contracts_year ON Contracts (season_year, team_id);
