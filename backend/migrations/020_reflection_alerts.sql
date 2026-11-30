CREATE TABLE spectral_examples(code text PRIMARY KEY, vertical float NOT NULL, horizontal float NOT NULL,
    red float NOT NULL, nir float NOT NULL, roughness float NOT NULL,
    class text NOT NULL CHECK(class IN ('leaf','shadow')));
CREATE TABLE grid_alerts(code text PRIMARY KEY, circuit_code text NOT NULL, cell_code text NOT NULL,
    frame_ref text NOT NULL UNIQUE, vertical float NOT NULL, horizontal float NOT NULL, red float NOT NULL,
    nir float NOT NULL, roughness float NOT NULL, glare float NOT NULL CHECK(glare BETWEEN 0 AND 1), recorded_by text NOT NULL,
    FOREIGN KEY(circuit_code,cell_code) REFERENCES return_cells(circuit_code,cell_code));
CREATE TABLE spectral_diagnoses(alert_code text PRIMARY KEY REFERENCES grid_alerts(code), label text NOT NULL,
    probabilities jsonb NOT NULL, needs_dry_view boolean NOT NULL, training_digest text NOT NULL CHECK(length(training_digest)=64),
    training_rows integer NOT NULL CHECK(training_rows>=24));
