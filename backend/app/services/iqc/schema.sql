CREATE TABLE owners(id TEXT PRIMARY KEY,actor TEXT NOT NULL);
CREATE TABLE records(id TEXT PRIMARY KEY,rev INTEGER,body TEXT,updated TEXT);
CREATE TABLE drafts(id TEXT PRIMARY KEY,rev INTEGER,body TEXT);
CREATE TABLE media(record_id TEXT,id TEXT,digest TEXT,mime TEXT,bytes INTEGER,
    width INTEGER,height INTEGER,PRIMARY KEY(record_id,id));
CREATE TABLE suppliers(id INTEGER PRIMARY KEY,scope TEXT NOT NULL,name_key TEXT NOT NULL,
    name TEXT NOT NULL,UNIQUE(scope,name_key));
CREATE TABLE supplier_arrivals(record_id TEXT PRIMARY KEY,supplier_id INTEGER NOT NULL,used TEXT NOT NULL);
CREATE INDEX arrivals_by_supplier ON supplier_arrivals(supplier_id,used);
