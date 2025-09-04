CREATE TABLE lecturas_sensores (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    humedad_suelo INTEGER,
    humedad_ambiente REAL,
    temperatura_ambiente REAL,
    distancia_cm INTEGER,
    estado_riego VARCHAR(3)
);