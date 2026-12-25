CREATE TABLE projects (
  id UUID PRIMARY KEY,
  name TEXT NOT NULL,
  prompt TEXT NOT NULL,
  status TEXT NOT NULL,
  graph JSONB,
  created_at TIMESTAMP DEFAULT NOW()
);
