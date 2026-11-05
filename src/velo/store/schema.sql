-- velo benchmark store (SQLite).
--
-- One file per project workspace. Written only by the velo engine.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS hardware_identity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hostname TEXT NOT NULL,
    cpu_model TEXT NOT NULL,
    cpu_cores INTEGER NOT NULL,
    ram_bytes INTEGER,
    gpus TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (hostname, cpu_model, cpu_cores)
);

CREATE TABLE IF NOT EXISTS benchmark_inputs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project TEXT NOT NULL,
    input_set_version TEXT NOT NULL,
    input_id TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    params_ref TEXT,
    artifact_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (project, input_set_version, input_id)
);

CREATE TABLE IF NOT EXISTS benchmark_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project TEXT NOT NULL,
    source_commit TEXT NOT NULL,
    variant TEXT NOT NULL,
    implementation TEXT NOT NULL DEFAULT '',
    granularity TEXT NOT NULL
        CHECK (granularity IN ('micro', 'pipeline', 'imported')),
    params_overrides TEXT NOT NULL DEFAULT '{}',
    bench_image_digest TEXT NOT NULL DEFAULT '',
    build_flags TEXT NOT NULL DEFAULT '',
    config_hash TEXT NOT NULL DEFAULT '',
    hardware_id INTEGER NOT NULL
        REFERENCES hardware_identity (id),
    environment TEXT NOT NULL DEFAULT '{}',
    input_set_version TEXT,
    status TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'finished', 'failed', 'imported')),
    note TEXT,
    started_at TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at TEXT,
    commit_authored_at TEXT
);

CREATE INDEX IF NOT EXISTS benchmark_runs_lookup
    ON benchmark_runs (project, source_commit, hardware_id,
                       implementation, granularity);

CREATE TABLE IF NOT EXISTS benchmark_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL
        REFERENCES benchmark_runs (id) ON DELETE CASCADE,
    input_id TEXT,
    stage TEXT NOT NULL,
    "binary" TEXT NOT NULL,
    value REAL NOT NULL,
    wall_seconds REAL,
    cpu_seconds REAL,
    throughput REAL,
    metric TEXT NOT NULL DEFAULT 'wall',
    unit TEXT NOT NULL DEFAULT 's',
    exit_status INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS benchmark_samples_run_stage
    ON benchmark_samples (run_id, stage);

CREATE TABLE IF NOT EXISTS benchmark_comparisons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_a INTEGER NOT NULL REFERENCES benchmark_runs (id),
    run_b INTEGER NOT NULL REFERENCES benchmark_runs (id),
    stage TEXT NOT NULL,
    n_a INTEGER NOT NULL,
    n_b INTEGER NOT NULL,
    mean_a REAL NOT NULL,
    mean_b REAL NOT NULL,
    stddev_a REAL NOT NULL,
    stddev_b REAL NOT NULL,
    speedup REAL NOT NULL,
    p_value REAL,
    cohens_d REAL NOT NULL,
    alpha REAL NOT NULL DEFAULT 0.05,
    mde_rel REAL,
    powered INTEGER,
    regime TEXT,
    phase TEXT,
    verdict TEXT NOT NULL
        CHECK (verdict IN ('b_faster', 'b_slower', 'no_diff',
                           'insufficient_data', 'underpowered')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (run_a, run_b, stage)
);

CREATE TABLE IF NOT EXISTS benchmark_projections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    comparison_id INTEGER REFERENCES benchmark_comparisons (id),
    target_size REAL,
    projected_speedup REAL,
    lo REAL,
    hi REAL,
    phase_shares TEXT NOT NULL DEFAULT '{}',
    method TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS benchmark_projections_comparison
    ON benchmark_projections (comparison_id);

CREATE TABLE IF NOT EXISTS benchmark_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    comparison_id INTEGER NOT NULL
        REFERENCES benchmark_comparisons (id),
    decision TEXT NOT NULL
        CHECK (decision IN ('accept', 'reject', 'unresolved')),
    projection_id INTEGER REFERENCES benchmark_projections (id),
    reachability_note TEXT NOT NULL,
    logbook_file TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS benchmark_decisions_comparison
    ON benchmark_decisions (comparison_id);

CREATE VIEW IF NOT EXISTS v_benchmark_summary AS
SELECT
    r.project,
    r.source_commit,
    r.variant,
    h.hostname,
    r.implementation,
    r.granularity,
    s.stage,
    count(*)                    AS n,
    avg(s.value)                AS mean_value,
    stddev_samp(s.value)        AS stddev_value,
    avg(s.wall_seconds)         AS mean_wall_seconds,
    avg(s.cpu_seconds)          AS mean_cpu_seconds,
    min(r.started_at)           AS first_run_at,
    max(r.started_at)           AS last_run_at
FROM benchmark_samples s
JOIN benchmark_runs r ON r.id = s.run_id
JOIN hardware_identity h ON h.id = r.hardware_id
GROUP BY
    r.project, r.source_commit, r.variant, h.hostname,
    r.implementation, r.granularity, s.stage;
