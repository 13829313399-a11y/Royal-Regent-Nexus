CREATE TABLE owners(id TEXT PRIMARY KEY,actor TEXT NOT NULL);
CREATE TABLE records(id TEXT PRIMARY KEY,rev INTEGER,body TEXT,updated TEXT);
CREATE TABLE drafts(id TEXT PRIMARY KEY,rev INTEGER,body TEXT);
CREATE TABLE media(record_id TEXT,id TEXT,digest TEXT,mime TEXT,bytes INTEGER,
    width INTEGER,height INTEGER,PRIMARY KEY(record_id,id));
CREATE TABLE suppliers(id INTEGER PRIMARY KEY,scope TEXT NOT NULL,name_key TEXT NOT NULL,
    name TEXT NOT NULL,UNIQUE(scope,name_key));
CREATE TABLE supplier_arrivals(record_id TEXT PRIMARY KEY,supplier_id INTEGER NOT NULL,used TEXT NOT NULL);
CREATE INDEX arrivals_by_supplier ON supplier_arrivals(supplier_id,used);
-- schema v2
CREATE TABLE record_revisions(
    record_id TEXT NOT NULL, rev INTEGER NOT NULL, previous_rev INTEGER, body TEXT NOT NULL,
    supplier_id INTEGER NOT NULL, action TEXT NOT NULL, actor TEXT, occurred TEXT, reason TEXT,
    PRIMARY KEY(record_id,rev));
CREATE TABLE revision_media(
    record_id TEXT NOT NULL,rev INTEGER NOT NULL,position INTEGER NOT NULL,photo_id TEXT NOT NULL,
    digest TEXT NOT NULL,issue_id TEXT,marks TEXT NOT NULL,PRIMARY KEY(record_id,rev,position));
CREATE TABLE sync_changes(
    seq INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT NOT NULL,object_id TEXT NOT NULL,
    rev INTEGER NOT NULL,private_actor TEXT,supplier_id INTEGER,prior_supplier_id INTEGER);
CREATE INDEX changes_by_actor ON sync_changes(private_actor,seq);
