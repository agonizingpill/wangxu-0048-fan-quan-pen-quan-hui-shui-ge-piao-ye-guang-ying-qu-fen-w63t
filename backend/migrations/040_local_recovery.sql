CREATE TABLE local_recoveries(alert_code text PRIMARY KEY REFERENCES grid_alerts(code), cell_code text NOT NULL,
    weighed_grams integer NOT NULL CHECK(weighed_grams>0), after_photo text NOT NULL UNIQUE, removed_by text NOT NULL REFERENCES users(username));
CREATE TABLE grid_closures(alert_code text PRIMARY KEY REFERENCES grid_alerts(code),
    outcome text NOT NULL CHECK(outcome IN ('shadow_false_alarm','leaf_removed')),
    signed_by text NOT NULL REFERENCES users(username), signed_at timestamptz NOT NULL DEFAULT now(), proof jsonb NOT NULL);
