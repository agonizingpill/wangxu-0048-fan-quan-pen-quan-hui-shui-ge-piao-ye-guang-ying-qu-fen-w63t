CREATE TABLE fountain_circuits(code text PRIMARY KEY, name text NOT NULL);
CREATE TABLE return_cells(circuit_code text REFERENCES fountain_circuits(code), cell_code text NOT NULL,
    marker text NOT NULL UNIQUE, recovery_cap_g integer NOT NULL CHECK(recovery_cap_g BETWEEN 1 AND 4000),
    PRIMARY KEY(circuit_code,cell_code));
