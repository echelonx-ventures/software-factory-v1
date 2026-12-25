CREATE TABLE leads (
  id UUID PRIMARY KEY,
  name TEXT,
  email TEXT,
  company TEXT,
  source TEXT,
  status TEXT,
  budget NUMERIC(12,2),
  notes TEXT,
  created_at TIMESTAMP DEFAULT NOW()
);

CREATE TABLE deals (
  id UUID PRIMARY KEY,
  lead_id UUID,
  offer_name TEXT,
  amount NUMERIC(12,2),
  status TEXT,
  created_at TIMESTAMP DEFAULT NOW()
);
