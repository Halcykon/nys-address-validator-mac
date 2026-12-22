"""Stand-in for duckdb, backed by sqlite3. Local verification only."""
import sqlite3
class Error(Exception): pass
class ResourceInUseException(Error): pass
class _Res:
    def __init__(self, con, cur): self.con, self.cur = con, cur
    def fetchall(self):
        self.con.pending = False; return self.cur.fetchall()
    def fetchone(self):
        r = self.cur.fetchone()
        if r is None: self.con.pending = False
        return r
class _Con:
    def __init__(self, path):
        self.c = sqlite3.connect(path); self.pending = False
    def execute(self, sql, params=None):
        if "information_schema.tables" in sql:
            sql = "SELECT name AS table_name FROM sqlite_master WHERE type='table'"
        sql = sql.replace("left(zip, 3)", "substr(zip, 1, 3)")
        import re as _re
        m = _re.match(r"\s*CREATE OR REPLACE TABLE (\w+) AS (.*)", sql, _re.S)
        if m:
            self.c.execute(f"DROP TABLE IF EXISTS {m.group(1)}")
            sql = f"CREATE TABLE {m.group(1)} AS {m.group(2)}"
        cur = self.c.execute(sql, list(params or []))
        self.pending = cur.description is not None
        return _Res(self, cur)
    def executemany(self, sql, rows):
        self.c.executemany(sql, [list(r) for r in rows]); self.pending = False
    def register(self, name, df):
        if self.pending: raise ResourceInUseException("connection has an unfinished result")
        df.to_sql(name, self.c, index=False, if_exists="replace")
    def unregister(self, name):
        self.c.execute(f"DROP TABLE IF EXISTS {name}")
    def close(self):
        self.c.commit(); self.c.close()
def connect(path, read_only=False):
    return _Con(path)
