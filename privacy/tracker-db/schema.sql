PRAGMA user_version = 3;

CREATE TABLE db_meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE provenance (
  name TEXT PRIMARY KEY,
  version TEXT NOT NULL,
  url TEXT NOT NULL,
  retrieved_at TEXT NOT NULL,
  license TEXT NOT NULL
);

CREATE TABLE owner (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  cert_sha256 TEXT,
  cert_status TEXT NOT NULL CHECK (cert_status IN ('verified', 'unknown'))
);

CREATE TABLE tracker (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  owner_id INTEGER NOT NULL REFERENCES owner(id),
  source TEXT NOT NULL REFERENCES provenance(name)
);

CREATE TABLE signature (
  host TEXT PRIMARY KEY,
  match_type TEXT NOT NULL CHECK (match_type IN ('EXACT', 'SUFFIX')),
  categories INTEGER NOT NULL CHECK (categories > 0),
  owner_id INTEGER NOT NULL REFERENCES owner(id),
  tracker_id INTEGER NOT NULL REFERENCES tracker(id),
  source TEXT NOT NULL REFERENCES provenance(name)
);

CREATE TABLE manifest_marker (
  kind TEXT NOT NULL CHECK (kind IN ('META_DATA', 'COMPONENT_PREFIX')),
  value TEXT NOT NULL,
  tracker_id INTEGER NOT NULL REFERENCES tracker(id),
  source TEXT NOT NULL REFERENCES provenance(name),
  PRIMARY KEY (kind, value)
);

CREATE INDEX signature_owner ON signature(owner_id);
CREATE INDEX manifest_marker_tracker ON manifest_marker(tracker_id);

CREATE TABLE dex_marker (
  prefix TEXT PRIMARY KEY,
  tracker_id INTEGER NOT NULL REFERENCES tracker(id),
  source TEXT NOT NULL REFERENCES provenance(name)
);

CREATE INDEX dex_marker_tracker ON dex_marker(tracker_id);
CREATE INDEX signature_tracker ON signature(tracker_id);
