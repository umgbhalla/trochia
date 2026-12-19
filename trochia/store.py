"""SQLite storage: one file <state>/bus.db in WAL mode.

The daemon is the only writer. Clients open read-only connections when the daemon is down
(history, offline read/wait); their writes go to the spool and the daemon applies them.
"""
import glob, json, os, sqlite3

SCHEMA_VERSION = 1
MSG_COLS = ("id", "ts", "from", "to", "kind", "body", "ref", "client", "sid", "agent_pid", "verified", "flag")
SESSION_COLS = ("key", "name", "client", "sid", "agent_pid", "agent_start", "cwd", "first_seen", "last_seen",
                "pane", "nudge")
RUN_COLS = ("id", "who", "cmd", "label", "cwd", "pid", "start", "end", "code", "log", "client", "sid", "agent_pid", "block")

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, "from" TEXT NOT NULL, "to" TEXT NOT NULL, kind TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '', ref TEXT, client TEXT, sid TEXT, agent_pid INTEGER, verified INTEGER, flag TEXT);
CREATE INDEX IF NOT EXISTS messages_to ON messages("to", id);
CREATE INDEX IF NOT EXISTS messages_from ON messages("from", id);
CREATE INDEX IF NOT EXISTS messages_kind ON messages(kind, id);
CREATE TABLE IF NOT EXISTS cursors (who TEXT PRIMARY KEY, last_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS claims (path TEXT PRIMARY KEY, owner TEXT NOT NULL, ts TEXT);
CREATE TABLE IF NOT EXISTS sessions (
  key TEXT PRIMARY KEY, name TEXT NOT NULL, client TEXT, sid TEXT, agent_pid INTEGER, agent_start TEXT,
  cwd TEXT, first_seen TEXT, last_seen TEXT);
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, who TEXT, cmd TEXT, label TEXT, cwd TEXT, pid INTEGER, start TEXT, "end" TEXT,
  code INTEGER, log TEXT, client TEXT, sid TEXT, agent_pid INTEGER);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""

# columns added after v0.3 (created by ALTER TABLE on older databases)
ADDED_COLS = {"sessions": (("pane", "TEXT"), ("nudge", "INTEGER")), "runs": (("block", "TEXT"),)}


def q(col):
    return '"%s"' % col


def open_rw(path):
    """Writer connection (daemon only)."""
    db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute("PRAGMA busy_timeout=5000")
    db.executescript(SCHEMA)
    for table, cols in ADDED_COLS.items():  # v0.4 columns on a v0.3 database
        have = {r[1] for r in db.execute("PRAGMA table_info(%s)" % table)}
        for c, typ in cols:
            if c not in have:
                db.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, c, typ))
    db.execute("INSERT OR IGNORE INTO meta VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
    return db


def open_ro(path):
    """Read-only connection, or None if there is no database yet."""
    if not os.path.exists(path):
        return None
    try:
        db = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("SELECT 1 FROM messages LIMIT 1")
        return db
    except sqlite3.Error:
        return None


def msg(row):
    """Row -> message dict without empty fields; verified as bool."""
    m = {k: row[k] for k in row.keys() if row[k] is not None}
    if "verified" in m:
        m["verified"] = bool(m["verified"])
    return m


def insert_msg(db, m):
    cols = [c for c in MSG_COLS if m.get(c) is not None]
    vals = [int(m[c]) if c == "verified" else m[c] for c in cols]
    db.execute("INSERT OR IGNORE INTO messages (%s) VALUES (%s)" % (",".join(map(q, cols)), ",".join("?" * len(cols))), vals)


def last_id(db):
    return db.execute("SELECT COALESCE(MAX(id), 0) FROM messages").fetchone()[0]


def get_cursor(db, who):
    r = db.execute("SELECT last_id FROM cursors WHERE who=?", (who,)).fetchone()
    return r[0] if r else 0


def set_cursor(db, who, n):
    db.execute("INSERT INTO cursors VALUES (?, ?) ON CONFLICT(who) DO UPDATE SET last_id=MAX(last_id, excluded.last_id)",
               (who, n))


def unread(db, who, after, include_self=False):
    sql = 'SELECT * FROM messages WHERE id > ? AND "to" IN (?, \'all\')'
    args = [after, who]
    if not include_self:
        sql += ' AND "from" != ?'
        args.append(who)
    return [msg(r) for r in db.execute(sql + " ORDER BY id", args)]


def hist(db, n=30, frm=None, to=None, kinds=None, grep=None, after=None):
    """Last n messages matching every given filter, oldest first. grep is a case-insensitive substring."""
    where, args = [], []
    if frm:
        where.append('"from" = ?'); args.append(frm)
    if to:
        where.append('"to" = ?'); args.append(to)
    if kinds:
        where.append("kind IN (%s)" % ",".join("?" * len(kinds))); args += list(kinds)
    if grep:
        esc = grep.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("body LIKE ? ESCAPE '\\'"); args.append("%" + esc + "%")
    if after:
        where.append("id > ?"); args.append(after)
    sql = "SELECT * FROM messages" + (" WHERE " + " AND ".join(where) if where else "")
    rows = db.execute(sql + " ORDER BY id DESC LIMIT ?", args + [int(n)]).fetchall()
    return [msg(r) for r in reversed(rows)]


def load_jsonl(path):
    out = []
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def import_legacy(db, state):
    """One-shot import of v0.1/v0.2 state files (log.jsonl, cursors/, claims.json, sessions.json).
    Imported files are renamed to *.imported so they are never read twice. Returns a summary or None."""
    log = os.path.join(state, "log.jsonl")
    cur = os.path.join(state, "cursors")
    claims = os.path.join(state, "claims.json")
    sessions = os.path.join(state, "sessions.json")
    if not any(os.path.exists(p) for p in (log, cur, claims, sessions)):
        return None
    out = {}
    db.execute("BEGIN")
    try:
        msgs = load_jsonl(log)
        for m in msgs:
            if isinstance(m, dict) and isinstance(m.get("id"), int):
                insert_msg(db, m)
        out["messages"] = len(msgs)
        n = 0
        for p in glob.glob(os.path.join(cur, "*")):
            if p.endswith(".tmp"):
                continue
            try:
                set_cursor(db, os.path.basename(p), int(open(p).read().strip() or 0))
                n += 1
            except (OSError, ValueError):
                pass
        out["cursors"] = n
        try:
            cl = json.load(open(claims))
        except (OSError, ValueError):
            cl = {}
        for path, owner in cl.items():
            db.execute("INSERT OR IGNORE INTO claims (path, owner) VALUES (?, ?)", (path, owner))
        out["claims"] = len(cl)
        try:
            ss = json.load(open(sessions))
        except (OSError, ValueError):
            ss = {}
        for key, e in ss.items():
            db.execute("INSERT OR IGNORE INTO sessions (key, name, client, sid, agent_pid, cwd, first_seen, last_seen) "
                       "VALUES (?,?,?,?,?,?,?,?)", (key, e.get("name"), e.get("client"), e.get("sid"),
                                                     e.get("agent_pid"), e.get("cwd"), e.get("first_seen"), e.get("last_seen")))
        out["sessions"] = len(ss)
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
    for p in (log, cur, claims, sessions):
        if os.path.exists(p):
            os.replace(p, p + ".imported")
    return out
