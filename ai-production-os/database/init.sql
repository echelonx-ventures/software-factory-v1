CREATE TABLE IF NOT EXISTS projects(
 id TEXT PRIMARY KEY,
 name TEXT NOT NULL,
 prompt TEXT NOT NULL,
 status TEXT NOT NULL,
 output TEXT,
 created_at TEXT NOT NULL
);
