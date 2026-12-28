ALTER TABLE redos_reports ADD COLUMN IF NOT EXISTS current_users TEXT NOT NULL DEFAULT '[]';
ALTER TABLE redos_reports ADD COLUMN IF NOT EXISTS last_users TEXT NOT NULL DEFAULT '[]';

CREATE TABLE IF NOT EXISTS redos_users(
  guid TEXT PRIMARY KEY,
  account_name TEXT NOT NULL DEFAULT '',
  display_name TEXT NOT NULL DEFAULT '',
  upn TEXT NOT NULL DEFAULT ''
);

GRANT SELECT ON redos_users TO slashipam_web;
GRANT SELECT, INSERT, UPDATE, DELETE ON redos_users TO slashipam_exporter;