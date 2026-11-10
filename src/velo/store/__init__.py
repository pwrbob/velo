"""SQLite-backed benchmark store.

The store is the only writer of comparison verdicts and decisions. It is
synchronous: a campaign executes rows one at a time, so there is nothing
to gain from an event loop and a lot to lose in clarity.

SQLite has no ``stddev_samp`` aggregation, which the summary view needs,
so the store registers it as a user function on every connection. A
comparison records at most one decision: a second attempt is refused, so
a verdict can never be silently duplicated in the logbook.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any, cast

from velo.model import Comparison, Verdict
from velo.store.migrations import migrate


class _StddevSamp:
    """Sample standard deviation (the ``stddev_samp`` SQL aggregate)."""

    def __init__(self) -> None:
        self.values: list[float] = []

    def step(self, value: Any) -> None:
        if value is not None:
            self.values.append(float(value))

    def finalize(self) -> float | None:
        count = len(self.values)
        if count < 2:
            return None
        mean = sum(self.values) / count
        variance = sum((v - mean) ** 2 for v in self.values) / (count - 1)
        return math.sqrt(variance)


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Store:
    """A handle on one benchmark database file."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA busy_timeout = 5000")
        self.conn.create_aggregate("stddev_samp", 1, cast(Any, _StddevSamp))
        migrate(self.conn)

    def close(self) -> None:
        """Close the connection."""
        self.conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- hardware ---------------------------------------------------
    def hardware_id(
        self,
        hostname: str,
        cpu_model: str,
        cpu_cores: int,
        ram_bytes: int | None = None,
        gpus_json: str = "[]",
    ) -> int:
        """Return the id of a hardware row, inserting it if needed."""
        found = self.conn.execute(
            "SELECT id FROM hardware_identity"
            " WHERE hostname = ? AND cpu_model = ? AND cpu_cores = ?",
            (hostname, cpu_model, cpu_cores),
        ).fetchone()
        if found is not None:
            return int(found["id"])
        cur = self.conn.execute(
            "INSERT INTO hardware_identity"
            " (hostname, cpu_model, cpu_cores, ram_bytes, gpus)"
            " VALUES (?, ?, ?, ?, ?)",
            (hostname, cpu_model, cpu_cores, ram_bytes, gpus_json),
        )
        self.conn.commit()
        return int(cur.lastrowid or 0)

    # -- inputs -----------------------------------------------------
    def upsert_input(
        self,
        *,
        project: str,
        version: str,
        input_id: str,
        payload: dict[str, Any],
        artifact_hash: str,
        params_ref: str | None = None,
    ) -> None:
        """Insert or update one frozen input."""
        self.conn.execute(
            "INSERT INTO benchmark_inputs"
            " (project, input_set_version, input_id, payload, params_ref,"
            "  artifact_hash)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (project, input_set_version, input_id)"
            " DO UPDATE SET payload = excluded.payload,"
            "  params_ref = excluded.params_ref,"
            "  artifact_hash = excluded.artifact_hash",
            (
                project,
                version,
                input_id,
                json.dumps(payload, sort_keys=True),
                params_ref,
                artifact_hash,
            ),
        )
        self.conn.commit()

    def fetch_inputs(self, project: str, version: str) -> list[dict[str, Any]]:
        """Return the registered inputs of one set version."""
        rows = self.conn.execute(
            "SELECT * FROM benchmark_inputs"
            " WHERE project = ? AND input_set_version = ?"
            " ORDER BY input_id",
            (project, version),
        ).fetchall()
        return [dict(r) for r in rows]

    # -- runs -------------------------------------------------------
    def insert_run(
        self,
        *,
        project: str,
        source_commit: str,
        variant: str,
        granularity: str = "micro",
        implementation: str = "",
        params_overrides: dict[str, Any] | None = None,
        bench_image_digest: str = "",
        build_flags: str = "",
        config_hash: str = "",
        hardware_id: int,
        environment: str = "{}",
        input_set_version: str | None = None,
        status: str = "running",
        note: str | None = None,
        commit_authored_at: str | None = None,
    ) -> int:
        """Insert one run row and return its id."""
        cur = self.conn.execute(
            "INSERT INTO benchmark_runs"
            " (project, source_commit, variant, implementation, granularity,"
            "  params_overrides, bench_image_digest, build_flags,"
            "  config_hash, hardware_id, environment, input_set_version,"
            "  status, note, commit_authored_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                project,
                source_commit,
                variant,
                implementation,
                granularity,
                json.dumps(params_overrides or {}, sort_keys=True),
                bench_image_digest,
                build_flags,
                config_hash,
                hardware_id,
                environment,
                input_set_version,
                status,
                note,
                commit_authored_at,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def finish_run(self, run_id: int, status: str = "finished") -> None:
        """Mark a run finished or failed."""
        self.conn.execute(
            "UPDATE benchmark_runs"
            " SET status = ?, finished_at = datetime('now') WHERE id = ?",
            (status, run_id),
        )
        self.conn.commit()

    def fetch_run(self, run_id: int) -> dict[str, Any]:
        """Return one run, raising KeyError when missing."""
        row = self.conn.execute(
            "SELECT * FROM benchmark_runs WHERE id = ?", (run_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"no run {run_id}")
        return dict(row)

    def fetch_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return recent runs, newest first."""
        rows = self.conn.execute(
            "SELECT * FROM benchmark_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    def fetch_run_params(self, run_id: int) -> dict[str, Any]:
        """Return the run's parameter overrides (row tags mapped by stage)."""
        run = self.fetch_run(run_id)
        raw = json.loads(str(run.get("params_overrides") or "{}"))
        return raw if isinstance(raw, dict) else {}

    # -- samples ----------------------------------------------------
    def insert_sample(
        self,
        *,
        run_id: int,
        stage: str,
        binary: str,
        value: float,
        wall_seconds: float | None = None,
        cpu_seconds: float | None = None,
        throughput: float | None = None,
        input_id: str | None = None,
        metric: str = "wall",
        unit: str = "s",
        exit_status: int = 0,
    ) -> None:
        """Append one sample."""
        self.conn.execute(
            "INSERT INTO benchmark_samples"
            ' (run_id, input_id, stage, "binary", value, wall_seconds,'
            "  cpu_seconds, throughput, metric, unit, exit_status)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                input_id,
                stage,
                binary,
                value,
                wall_seconds,
                cpu_seconds,
                throughput,
                metric,
                unit,
                exit_status,
            ),
        )
        self.conn.commit()

    def fetch_samples(self, run_id: int, stage: str) -> list[float]:
        """Return the sample values of one stage, in insertion order.

        Samples whose process exited non-zero are not measurements and
        are excluded: a campaign aborts on a bad exit, so this only
        matters for imported history or for rows recorded before the
        run was marked failed.
        """
        rows = self.conn.execute(
            "SELECT value FROM benchmark_samples"
            " WHERE run_id = ? AND stage = ? AND exit_status = 0 ORDER BY id",
            (run_id, stage),
        ).fetchall()
        return [float(r["value"]) for r in rows]

    def fetch_samples_grouped(
        self, run_id: int, stage: str
    ) -> dict[str | None, list[float]]:
        """Return successful sample values grouped by input id.

        ``None`` is the micro (unpaired) group. Failed samples are
        excluded for the reason given in ``fetch_samples``.
        """
        rows = self.conn.execute(
            "SELECT input_id, value FROM benchmark_samples"
            " WHERE run_id = ? AND stage = ? AND exit_status = 0 ORDER BY id",
            (run_id, stage),
        ).fetchall()
        grouped: dict[str | None, list[float]] = {}
        for row in rows:
            key = row["input_id"]
            grouped.setdefault(
                str(key) if key is not None else None, []
            ).append(float(row["value"]))
        return grouped

    def fetch_stages(self, run_id: int) -> list[str]:
        """Return the distinct stages of a run, sorted."""
        rows = self.conn.execute(
            "SELECT DISTINCT stage FROM benchmark_samples"
            " WHERE run_id = ? ORDER BY stage",
            (run_id,),
        ).fetchall()
        return [str(r["stage"]) for r in rows]

    # -- comparisons ------------------------------------------------
    def insert_comparison(
        self,
        run_a: int,
        run_b: int,
        stage: str,
        comparison: Comparison,
        *,
        regime: str | None = None,
        phase: str | None = None,
    ) -> int:
        """Insert or replace one comparison and return its id."""
        cur = self.conn.execute(
            "INSERT INTO benchmark_comparisons"
            " (run_a, run_b, stage, n_a, n_b, mean_a, mean_b, stddev_a,"
            "  stddev_b, speedup, p_value, cohens_d, alpha, mde_rel,"
            "  powered, regime, phase, verdict)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (run_a, run_b, stage) DO UPDATE SET"
            "  n_a = excluded.n_a, n_b = excluded.n_b,"
            "  mean_a = excluded.mean_a, mean_b = excluded.mean_b,"
            "  stddev_a = excluded.stddev_a, stddev_b = excluded.stddev_b,"
            "  speedup = excluded.speedup, p_value = excluded.p_value,"
            "  cohens_d = excluded.cohens_d, alpha = excluded.alpha,"
            "  mde_rel = excluded.mde_rel, powered = excluded.powered,"
            "  regime = excluded.regime, phase = excluded.phase,"
            "  verdict = excluded.verdict, created_at = datetime('now')"
            " RETURNING id",
            (
                run_a,
                run_b,
                stage,
                comparison.n_a,
                comparison.n_b,
                comparison.mean_a,
                comparison.mean_b,
                comparison.stddev_a,
                comparison.stddev_b,
                comparison.speedup,
                comparison.p_value,
                comparison.cohens_d,
                comparison.alpha,
                comparison.mde_rel,
                int(comparison.powered),
                regime,
                phase,
                str(comparison.verdict),
            ),
        )
        row = cur.fetchone()
        self.conn.commit()
        return int(row["id"]) if row is not None else 0

    def fetch_comparison(
        self, run_a: int, run_b: int, stage: str
    ) -> dict[str, Any] | None:
        """Return one comparison row or None."""
        row = self.conn.execute(
            "SELECT * FROM benchmark_comparisons"
            " WHERE run_a = ? AND run_b = ? AND stage = ?",
            (run_a, run_b, stage),
        ).fetchone()
        return _row(row)

    def fetch_comparisons(self, run_a: int, run_b: int) -> list[dict[str, Any]]:
        """Return all comparisons of a run pair, sorted by stage."""
        rows = self.conn.execute(
            "SELECT * FROM benchmark_comparisons"
            " WHERE run_a = ? AND run_b = ? ORDER BY stage",
            (run_a, run_b),
        ).fetchall()
        return [dict(r) for r in rows]

    # -- projections ------------------------------------------------
    def insert_projection(
        self,
        *,
        method: str,
        target_size: float | None = None,
        projected_speedup: float | None = None,
        lo: float | None = None,
        hi: float | None = None,
        phase_shares: dict[str, float] | None = None,
        details: dict[str, Any] | None = None,
        comparison_id: int | None = None,
    ) -> int:
        """Insert one projection and return its id."""
        cur = self.conn.execute(
            "INSERT INTO benchmark_projections"
            " (comparison_id, target_size, projected_speedup, lo, hi,"
            "  phase_shares, method, details)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                comparison_id,
                target_size,
                projected_speedup,
                lo,
                hi,
                json.dumps(phase_shares or {}, sort_keys=True),
                method,
                json.dumps(details or {}, sort_keys=True),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def fetch_projection(self, projection_id: int) -> dict[str, Any] | None:
        """Return one projection row or None."""
        row = self.conn.execute(
            "SELECT * FROM benchmark_projections WHERE id = ?",
            (projection_id,),
        ).fetchone()
        return _row(row)

    # -- decisions --------------------------------------------------
    def insert_decision(
        self,
        *,
        comparison_id: int,
        decision: str,
        reachability_note: str,
        logbook_file: str,
        projection_id: int | None = None,
    ) -> int:
        """Insert one decision and return its id.

        Raises:
            ValueError: When the comparison already has a decision, so a
                verdict can never be duplicated in a logbook.
        """
        existing = self.fetch_decision(comparison_id)
        if existing is not None:
            raise ValueError(
                f"comparison {comparison_id} already decided"
                f" ({existing['decision']}) in {existing['logbook_file']}"
            )
        cur = self.conn.execute(
            "INSERT INTO benchmark_decisions"
            " (comparison_id, decision, projection_id, reachability_note,"
            "  logbook_file)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                comparison_id,
                decision,
                projection_id,
                reachability_note,
                logbook_file,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def fetch_decision(self, comparison_id: int) -> dict[str, Any] | None:
        """Return the decision recorded for a comparison, or None."""
        row = self.conn.execute(
            "SELECT * FROM benchmark_decisions WHERE comparison_id = ?"
            " ORDER BY id LIMIT 1",
            (comparison_id,),
        ).fetchone()
        return _row(row)

    # -- maintenance ------------------------------------------------
    def fail_orphan_runs(self) -> int:
        """Mark every still-running run failed; return how many."""
        cur = self.conn.execute(
            "UPDATE benchmark_runs"
            " SET status = 'failed', finished_at = datetime('now'),"
            " note = COALESCE(note || ' | ', '')"
            " || 'marked failed by db repair'"
            " WHERE status = 'running'"
        )
        self.conn.commit()
        return int(cur.rowcount or 0)

    def truncate_all(self) -> None:
        """Delete every row; used by tests."""
        for table in (
            "benchmark_decisions",
            "benchmark_projections",
            "benchmark_comparisons",
            "benchmark_samples",
            "benchmark_runs",
            "benchmark_inputs",
            "hardware_identity",
        ):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.commit()

    def dump(self) -> Iterable[dict[str, Any]]:
        """Yield every run with its sample and comparison counts."""
        for run in self.fetch_runs(limit=10_000):
            samples = self.conn.execute(
                "SELECT count(*) AS c FROM benchmark_samples WHERE run_id = ?",
                (run["id"],),
            ).fetchone()
            run["samples"] = int(samples["c"]) if samples else 0
            yield run


def comparison_from_row(row: dict[str, Any]) -> Comparison:
    """Rebuild a Comparison from a stored row."""
    return Comparison(
        n_a=int(row["n_a"]),
        n_b=int(row["n_b"]),
        mean_a=float(row["mean_a"]),
        mean_b=float(row["mean_b"]),
        stddev_a=float(row["stddev_a"]),
        stddev_b=float(row["stddev_b"]),
        speedup=float(row["speedup"]),
        p_value=float(row["p_value"]) if row["p_value"] is not None else None,
        cohens_d=float(row["cohens_d"]),
        alpha=float(row["alpha"]),
        verdict=Verdict(str(row["verdict"])),
        mde_rel=float(row["mde_rel"]) if row["mde_rel"] is not None else None,
        powered=bool(row["powered"]),
    )
