-- slashipam v0 schema
-- Apply against the database configured in .env (POSTGRES_DB).

CREATE SCHEMA IF NOT EXISTS netmap;
SET search_path = netmap;

-- One row per MAC. Manual columns (label, owner, location) are never
-- overwritten by scans; last_seen is the only liveness signal.
CREATE TABLE IF NOT EXISTS devices (
  mac        MACADDR PRIMARY KEY,
  ip         INET,
  vendor     TEXT,
  label      TEXT,                -- manual name
  owner      TEXT,                -- manual
  location   TEXT,                -- manual
  first_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS devices_last_seen_idx ON devices (last_seen DESC);
CREATE INDEX IF NOT EXISTS devices_ip_idx ON devices (ip);

-- One row per collector attempt. A failed run is logged and never
-- changes device rows, so a broken scan cannot mark anything missing.
CREATE TABLE IF NOT EXISTS runs (
  id          BIGSERIAL PRIMARY KEY,
  source      TEXT NOT NULL DEFAULT 'arp-scan',
  iface       TEXT,
  cidr        CIDR,
  started_at  TIMESTAMPTZ NOT NULL,
  finished_at TIMESTAMPTZ,
  ok          BOOLEAN NOT NULL DEFAULT false,
  seen_count  INT,
  error       TEXT
);

CREATE INDEX IF NOT EXISTS runs_started_at_idx ON runs (started_at DESC);

-- Liveness is derived, never stored. Matches the scan interval (5-10 min)
-- with room for one missed sweep.
CREATE OR REPLACE VIEW devices_online AS
  SELECT * FROM devices
  WHERE last_seen > now() - interval '15 minutes';

-- Make the app schema the default for new connections (app, Adminer, psql).
DO $$
BEGIN
  EXECUTE format(
    'ALTER DATABASE %I SET search_path TO netmap, public',
    current_database()
  );
END $$;
