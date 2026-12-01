-- Grouped reference-sample acceptance and candidate model promotion.
--
-- Reference spectra are grouped by the physical source they were collected
-- from (source_group). The acceptance split assigns whole source groups to
-- either the training side or the acceptance side, so one physical source can
-- never leak into both scores. A candidate is enabled only after both the
-- leaf and shadow recognition rates reach the gate (0.90). Corrections post
-- to the model ledger in booking order; a correction invalidates and
-- recomputes the acceptance of every candidate that has not been enabled
-- yet. Enabled candidates keep their frozen training snapshot and keep
-- serving until a newer enabled candidate takes over.

ALTER TABLE spectral_examples ADD COLUMN source_group text;
UPDATE spectral_examples SET source_group = code WHERE source_group IS NULL;
ALTER TABLE spectral_examples ALTER COLUMN source_group SET NOT NULL;
ALTER TABLE spectral_examples
    ADD CONSTRAINT spectral_examples_source_group_check
    CHECK (source_group ~ '^[A-Za-z0-9_.-]{2,64}$');
CREATE INDEX spectral_examples_source_group ON spectral_examples(source_group);

-- Candidate model under evaluation. One row per promoted candidate version.
CREATE TABLE model_candidates (
    code text PRIMARY KEY CHECK (code ~ '^[A-Z0-9-]{3,36}$'),
    name text NOT NULL DEFAULT 'RBF-SVM candidate',
    status text NOT NULL DEFAULT 'evaluating'
        CHECK (status IN ('evaluating', 'ready', 'enabled')),
    split_seed integer NOT NULL DEFAULT 4807,
    split_strategy text NOT NULL DEFAULT 'group-stratified'
        CHECK (split_strategy IN ('group-stratified', 'explicit-groups')),
    -- Populated by the first acceptance run in the same transaction.
    train_groups text[],
    validation_groups text[],
    train_digest text CHECK (train_digest IS NULL OR length(train_digest) = 64),
    train_rows integer CHECK (train_rows IS NULL OR train_rows >= 2),
    created_by text REFERENCES users(username),
    created_at timestamptz NOT NULL DEFAULT now(),
    enabled_at timestamptz,
    enabled_by text REFERENCES users(username),
    current_acceptance_id bigint
);

-- One acceptance (验收) result per run. A correction marks the previous run of
-- a non-enabled candidate as 'invalid' and a fresh 'current' run is written.
CREATE TABLE acceptance_runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    candidate_code text NOT NULL REFERENCES model_candidates(code),
    attempt integer NOT NULL DEFAULT 1 CHECK (attempt >= 1),
    status text NOT NULL DEFAULT 'current' CHECK (status IN ('current', 'invalid')),
    split jsonb NOT NULL,
    train_digest text NOT NULL CHECK (length(train_digest) = 64),
    train_rows integer NOT NULL CHECK (train_rows >= 2),
    validation_rows integer NOT NULL CHECK (validation_rows >= 1),
    leaf_total integer NOT NULL DEFAULT 0 CHECK (leaf_total >= 0),
    leaf_hits integer NOT NULL DEFAULT 0 CHECK (leaf_hits >= 0),
    shadow_total integer NOT NULL DEFAULT 0 CHECK (shadow_total >= 0),
    shadow_hits integer NOT NULL DEFAULT 0 CHECK (shadow_hits >= 0),
    leaf_recall double precision,
    shadow_recall double precision,
    overall_accuracy double precision,
    passed boolean NOT NULL DEFAULT false,
    report jsonb NOT NULL,
    created_by text REFERENCES users(username),
    created_at timestamptz NOT NULL DEFAULT now(),
    invalidated_at timestamptz,
    invalid_reason text
);
CREATE INDEX acceptance_runs_candidate ON acceptance_runs(candidate_code, id DESC);

-- Frozen training rows of each candidate. The on-duty candidate scores from
-- this snapshot so later sample corrections never rewrite an enabled model.
CREATE TABLE candidate_reference_examples (
    candidate_code text NOT NULL REFERENCES model_candidates(code) ON DELETE CASCADE,
    code text NOT NULL,
    source_group text NOT NULL,
    vertical float NOT NULL,
    horizontal float NOT NULL,
    red float NOT NULL,
    nir float NOT NULL,
    roughness float NOT NULL,
    class text NOT NULL CHECK (class IN ('leaf', 'shadow')),
    PRIMARY KEY (candidate_code, code)
);

-- Append-only posting ledger. `seq` is the booking order (入账顺序) used when
-- a correction and an enablement are submitted together.
CREATE TABLE model_ledger (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN (
        'sample_correction', 'candidate_acceptance', 'candidate_enable', 'submission')),
    candidate_code text REFERENCES model_candidates(code),
    sample_code text,
    payload jsonb NOT NULL,
    actor text REFERENCES users(username),
    posted_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX model_ledger_kind_seq ON model_ledger(kind, seq);

-- Row-level history of reference sample corrections.
CREATE TABLE sample_corrections (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL REFERENCES spectral_examples(code),
    changes jsonb NOT NULL,
    corrected_by text REFERENCES users(username),
    corrected_at timestamptz NOT NULL DEFAULT now(),
    ledger_seq bigint REFERENCES model_ledger(seq)
);
CREATE INDEX sample_corrections_code ON sample_corrections(code, id DESC);

-- On-duty diagnoses record which model produced the score. Before a
-- candidate is enabled every diagnosis stays on the original all-sample
-- model ('original').
ALTER TABLE spectral_diagnoses ADD COLUMN model_source text NOT NULL DEFAULT 'original'
    CHECK (model_source IN ('original', 'candidate'));
ALTER TABLE spectral_diagnoses ADD COLUMN candidate_code text REFERENCES model_candidates(code);
ALTER TABLE spectral_diagnoses ADD COLUMN acceptance_id bigint REFERENCES acceptance_runs(id);
