CREATE TABLE dry_views(alert_code text PRIMARY KEY REFERENCES grid_alerts(code), physical_marker text NOT NULL,
    no_flow_ref text NOT NULL UNIQUE, photograph_ref text NOT NULL UNIQUE, leaves_visible boolean NOT NULL,
    recorded_by text NOT NULL REFERENCES users(username), recorded_at timestamptz NOT NULL DEFAULT now());
