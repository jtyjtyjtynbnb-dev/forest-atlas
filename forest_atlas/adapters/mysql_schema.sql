-- Forest Atlas MySQL schema (schema version 2). Optional backend; the default is SQLite.
-- Execute this file in DBeaver after selecting the target database, or let the application apply it on first connect.

CREATE TABLE IF NOT EXISTS projects (
  project_id VARCHAR(255) NOT NULL PRIMARY KEY,
  root TEXT NOT NULL,
  name VARCHAR(255) NOT NULL,
  active_analysis_id VARCHAR(255) NULL,
  created_at VARCHAR(64) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS analysis_runs (
  analysis_id VARCHAR(255) NOT NULL,
  project_id VARCHAR(255) NOT NULL,
  status VARCHAR(32) NOT NULL,
  started_at VARCHAR(64) NOT NULL,
  ended_at VARCHAR(64) NULL,
  error_code VARCHAR(255) NULL,
  progress VARCHAR(64) NULL,
  parser_version VARCHAR(255) NULL,
  rules_version VARCHAR(255) NULL,
  config_digest VARCHAR(255) NULL,
  running_project_id VARCHAR(255) GENERATED ALWAYS AS (IF(status='running', project_id, NULL)) STORED,
  PRIMARY KEY (project_id, analysis_id),
  UNIQUE KEY uq_analysis_running (running_project_id),
  CONSTRAINT fk_analysis_project FOREIGN KEY (project_id) REFERENCES projects(project_id),
  CONSTRAINT ck_analysis_status CHECK (status IN ('running','succeeded','failed','interrupted'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS snapshots (
  project_id VARCHAR(255) NOT NULL,
  analysis_id VARCHAR(255) NOT NULL PRIMARY KEY,
  payload LONGBLOB NOT NULL,
  created_at VARCHAR(64) NOT NULL,
  UNIQUE KEY uq_snapshot_project_analysis (project_id, analysis_id),
  CONSTRAINT fk_snapshot_run FOREIGN KEY (project_id, analysis_id) REFERENCES analysis_runs(project_id, analysis_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS annotations (
  annotation_id VARCHAR(255) NOT NULL PRIMARY KEY,
  project_id VARCHAR(255) NOT NULL,
  node_key VARCHAR(255) NOT NULL,
  origin_analysis_id VARCHAR(255) NOT NULL,
  origin_node_key VARCHAR(255) NOT NULL,
  source_fingerprint VARCHAR(255) NOT NULL,
  markdown LONGTEXT NOT NULL,
  tags LONGTEXT NOT NULL,
  status VARCHAR(32) NOT NULL,
  revision INT NOT NULL,
  actor VARCHAR(255) NOT NULL,
  updated_at VARCHAR(64) NOT NULL,
  KEY ix_annotation_project (project_id),
  CONSTRAINT fk_annotation_snapshot FOREIGN KEY (project_id, origin_analysis_id)
    REFERENCES snapshots(project_id, analysis_id),
  CONSTRAINT ck_annotation_status CHECK (status IN ('current','stale','orphaned','unknown_missing'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS mapping_decisions (
  decision_id VARCHAR(255) NOT NULL PRIMARY KEY,
  project_id VARCHAR(255) NOT NULL,
  node_key VARCHAR(255) NOT NULL,
  origin_analysis_id VARCHAR(255) NOT NULL,
  knowledge_id VARCHAR(255) NOT NULL,
  source_fingerprint VARCHAR(255) NOT NULL,
  decision VARCHAR(32) NOT NULL,
  reason LONGTEXT NOT NULL,
  revision INT NOT NULL,
  actor VARCHAR(255) NOT NULL,
  updated_at VARCHAR(64) NOT NULL,
  KEY ix_decision_project (project_id),
  CONSTRAINT fk_decision_snapshot FOREIGN KEY (project_id, origin_analysis_id)
    REFERENCES snapshots(project_id, analysis_id),
  CONSTRAINT ck_decision_value CHECK (decision IN ('confirmed','rejected'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS annotation_history (
  history_id VARCHAR(255) NOT NULL PRIMARY KEY,
  annotation_id VARCHAR(255) NOT NULL,
  old_node_key VARCHAR(255) NOT NULL,
  new_node_key VARCHAR(255) NOT NULL,
  actor VARCHAR(255) NOT NULL,
  reason LONGTEXT NOT NULL,
  created_at VARCHAR(64) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS decision_history (
  history_id VARCHAR(255) NOT NULL PRIMARY KEY,
  decision_id VARCHAR(255) NOT NULL,
  old_node_key VARCHAR(255) NOT NULL,
  new_node_key VARCHAR(255) NOT NULL,
  old_knowledge_id VARCHAR(255) NOT NULL,
  new_knowledge_id VARCHAR(255) NOT NULL,
  actor VARCHAR(255) NOT NULL,
  reason LONGTEXT NOT NULL,
  created_at VARCHAR(64) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS workspaces (
  project_id VARCHAR(255) NOT NULL PRIMARY KEY,
  payload LONGTEXT NOT NULL,
  updated_at VARCHAR(64) NOT NULL,
  revision INT NOT NULL,
  CONSTRAINT fk_workspace_project FOREIGN KEY (project_id) REFERENCES projects(project_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
