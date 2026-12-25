REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO
  slashipam_web, slashipam_scanner, slashipam_gateway,
  slashipam_pinger, slashipam_controller, slashipam_exporter;

GRANT SELECT, INSERT, UPDATE, DELETE ON subnets, devices, addresses TO slashipam_web;
GRANT SELECT, DELETE ON sightings TO slashipam_web;
GRANT SELECT, DELETE ON runs TO slashipam_web;
GRANT SELECT ON redos_devices, redos_heartbeats, redos_reports, redos_reachability TO slashipam_web;
GRANT USAGE, SELECT ON SEQUENCE subnets_id_seq, devices_id_seq TO slashipam_web;

GRANT SELECT ON subnets, runs TO slashipam_scanner;
GRANT INSERT ON runs TO slashipam_scanner;
GRANT SELECT, INSERT, UPDATE, DELETE ON sightings TO slashipam_scanner;

GRANT SELECT, INSERT, DELETE ON redos_heartbeats TO slashipam_gateway;
GRANT SELECT, INSERT ON redos_reports TO slashipam_gateway;
GRANT USAGE, SELECT ON SEQUENCE redos_heartbeats_id_seq, redos_reports_id_seq TO slashipam_gateway;

GRANT SELECT ON redos_devices TO slashipam_pinger;
GRANT SELECT, INSERT, UPDATE, DELETE ON redos_reachability TO slashipam_pinger;

GRANT SELECT ON redos_devices, redos_heartbeats, redos_reports TO slashipam_controller;

GRANT SELECT, INSERT, UPDATE, DELETE ON redos_devices, redos_export_status TO slashipam_exporter;
