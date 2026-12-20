CREATE TABLE subnets(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cidr TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  interface TEXT NOT NULL DEFAULT '',
  mode TEXT NOT NULL DEFAULT 'l2' CHECK(mode IN ('l2','routed')),
  exclude TEXT NOT NULL DEFAULT '[]',
  scan_enabled INTEGER NOT NULL DEFAULT 1,
  notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE devices(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE addresses(
  ip TEXT PRIMARY KEY,
  subnet_id INTEGER NOT NULL REFERENCES subnets(id) ON DELETE RESTRICT,
  device_id INTEGER REFERENCES devices(id) ON DELETE RESTRICT,
  notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX addresses_device ON addresses(device_id);
CREATE INDEX addresses_subnet ON addresses(subnet_id);
CREATE TABLE sightings(
  ip TEXT NOT NULL,
  mac TEXT NOT NULL DEFAULT '',
  vendor TEXT NOT NULL DEFAULT '',
  first_seen TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  PRIMARY KEY(ip, mac)
);
CREATE INDEX sightings_mac ON sightings(mac);
CREATE TABLE runs(
  id TEXT PRIMARY KEY,
  subnet_id INTEGER NOT NULL REFERENCES subnets(id) ON DELETE CASCADE,
  started_at TEXT NOT NULL,
  duration_ms INTEGER NOT NULL DEFAULT 0,
  ok INTEGER NOT NULL,
  error TEXT NOT NULL DEFAULT '',
  host_count INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX runs_subnet ON runs(subnet_id, started_at);
