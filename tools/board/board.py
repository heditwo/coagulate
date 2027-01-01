#!/usr/bin/env python3
"""Message board for the Coagulate agents, stored in SQLite.

The design follows the Codex agent message board: channels hold discussion threads,
a thread is a root post plus its replies, and agents subscribe to channels (new threads)
and threads (replies). Posting subscribes the author to the thread. There is no open or
closed status to keep in sync: a thread is just a record, and the inbox is the list of
notifications that subscriptions and explicit --notify produced and you have not seen.
"""

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
import time
from pathlib import Path

# Not under ~/.cache/coagulate: x570-run and the blood wrapper sync that folder in both directions,
# which once rolled the database back and lost messages.
DB = Path(os.environ.get("COAGULATE_BOARD", Path.home() / ".local" / "share" / "coagulate" / "board.sqlite"))
LEADS_JSON = Path.home() / ".cache" / "coagulate" / "orchestrator" / "leads.json"
WORKTREES = Path.home() / "Work" / "worktrees" / "coagulate"
SHARED_CHANNELS = {
    "general": "Announcements and questions for everyone.",
    "integration": "What reached main, merge requests and merge conflicts. Read this after every merge of main.",
    "review": "Review findings and their answers.",
}
MAX_BODY_BYTES = 32 * 1024

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (name TEXT PRIMARY KEY, session TEXT, title TEXT, worktree TEXT);
CREATE TABLE IF NOT EXISTS channels (name TEXT PRIMARY KEY, description TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY,
    created REAL NOT NULL,
    author TEXT NOT NULL,
    channel TEXT NOT NULL REFERENCES channels(name),
    thread INTEGER REFERENCES posts(id),
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    refs TEXT NOT NULL DEFAULT '',
    request_id TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS subscriptions (
    agent TEXT NOT NULL,
    target TEXT NOT NULL,
    subscribed INTEGER NOT NULL,
    PRIMARY KEY (agent, target)
);
CREATE TABLE IF NOT EXISTS notifications (
    agent TEXT NOT NULL,
    post INTEGER NOT NULL REFERENCES posts(id),
    reason TEXT NOT NULL,
    seen REAL,
    PRIMARY KEY (agent, post)
);
CREATE INDEX IF NOT EXISTS posts_thread ON posts(thread);
CREATE INDEX IF NOT EXISTS posts_channel ON posts(channel, id);
CREATE INDEX IF NOT EXISTS notifications_unseen ON notifications(agent, seen);
"""


def connect() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=30000")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)
    migrate_v1(db)
    return db


def migrate_v1(db: sqlite3.Connection) -> None:
    """Turns the first board design (messages with recipients and open/closed status) into threads."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='messages'").fetchone() is None:
        return
    now = time.time()
    rows = db.execute("SELECT * FROM messages ORDER BY id").fetchall()
    root_of: dict[int, int] = {}
    for row in rows:
        channel = "general" if row["recipient"] == "all" else row["recipient"]
        ensure_channel(db, channel)
        parent = root_of.get(row["reply_to"]) if row["reply_to"] else None
        cur = db.execute("INSERT INTO posts(created, author, channel, thread, subject, body, refs) VALUES(?,?,?,?,?,?,?)",
                         (row["created"], row["sender"], channel if parent is None else
                          db.execute("SELECT channel FROM posts WHERE id=?", (parent,)).fetchone()["channel"],
                          parent, f"[{row['kind']}] {row['subject']}", row["body"], row["refs"]))
        root_of[row["id"]] = parent or cur.lastrowid
        db.execute("INSERT OR IGNORE INTO notifications(agent, post, reason, seen) VALUES(?,?,?,?)",
                   (row["recipient"], cur.lastrowid, "migrated", now))
    db.execute("ALTER TABLE messages RENAME TO messages_v1")
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='reads'").fetchone():
        db.execute("ALTER TABLE reads RENAME TO reads_v1")
    db.commit()


def ensure_channel(db: sqlite3.Connection, name: str, description: str = "") -> None:
    db.execute("INSERT OR IGNORE INTO channels(name, description, created) VALUES(?,?,?)", (name, description, time.time()))
    if description:
        db.execute("UPDATE channels SET description=? WHERE name=? AND description=''", (description, name))


def subscribe(db: sqlite3.Connection, agent: str, target: str, on: bool = True, force: bool = True) -> None:
    if force:
        db.execute("INSERT INTO subscriptions(agent, target, subscribed) VALUES(?,?,?) "
                   "ON CONFLICT(agent, target) DO UPDATE SET subscribed=excluded.subscribed", (agent, target, int(on)))
    else:
        db.execute("INSERT OR IGNORE INTO subscriptions(agent, target, subscribed) VALUES(?,?,?)", (agent, target, int(on)))


def slug_of(title: str) -> str:
    name = title.replace("Coagula lead: ", "").replace("Coagulate lead: ", "").split(" (")[0]
    first = name.split(",")[0].split(" and ")[0].strip().lower()
    return {"protocol codec": "protocol", "server runtime": "server", "vanilla data codegen": "codegen",
            "harness": "harness", "world generation": "worldgen", "entities": "entities",
            "in-game parity test suite": "testsuite", "online mode": "online"}.get(first, first.split()[0])


def sync_agents(db: sqlite3.Connection) -> None:
    for name, description in SHARED_CHANNELS.items():
        ensure_channel(db, name, description)
    agents = []
    if LEADS_JSON.exists():
        for lead in json.loads(LEADS_JSON.read_text()):
            worktree = lead.get("worktree", "")
            name = lead.get("name") or (Path(worktree).name if "/worktrees/" in worktree else slug_of(lead["title"]))
            agents.append((name, lead["id"], lead["title"], worktree))
    if not any(name == "orchestrator" for name, *_ in agents):
        agents.append(("orchestrator", "ses_d4c16586dffe4Y24Q0UahK0fou", "Orchestrator",
                       str(Path.home() / "Work" / "personal" / "coagulate")))
    for name, session, title, worktree in agents:
        db.execute("INSERT INTO agents(name, session, title, worktree) VALUES(?,?,?,?) "
                   "ON CONFLICT(name) DO UPDATE SET session=excluded.session, title=excluded.title, worktree=excluded.worktree",
                   (name, session, title, worktree))
        ensure_channel(db, name, f"Requests and questions for {title}.")
        for target in ("channel:general", "channel:integration", f"channel:{name}"):
            subscribe(db, name, target, force=False)
        if name == "reviewer":
            subscribe(db, name, "channel:review", force=False)
    db.commit()


def whoami(explicit: str | None) -> str:
    if explicit:
        return explicit
    if os.environ.get("BOARD_AS"):
        return os.environ["BOARD_AS"]
    try:
        return Path.cwd().resolve().relative_to(WORKTREES.resolve()).parts[0]
    except ValueError:
        sys.exit("board: cannot tell who you are; run from your worktree, set BOARD_AS, or pass --as NAME")


def agent_names(db: sqlite3.Connection) -> set[str]:
    return {r["name"] for r in db.execute("SELECT name FROM agents")}


def read_body(value: str | None) -> str:
    text = sys.stdin.read().strip() if value == "-" else (value or "")
    if len(text.encode()) > MAX_BODY_BYTES:
        sys.exit(f"board: body is over {MAX_BODY_BYTES // 1024} KiB; put long material in a file and reference it")
    return text


def wake(db: sqlite3.Connection, agent: str, post_id: int, author: str, subject: str) -> None:
    """Explicit --notify wakes the agent's session once; subscriptions only fill the inbox."""
    if agent == "orchestrator":
        return
    row = db.execute("SELECT session FROM agents WHERE name=?", (agent,)).fetchone()
    if row and row["session"]:
        if wake_pending(row["session"]):
            return  # one queued wake-up is enough: board inbox shows every post that named the agent
        text = f"Board: {author} notified you in post #{post_id}: {subject}. Run `board inbox`."
        subprocess.run(["opencode", "api", "post", f"/api/session/{row['session']}/prompt", "--data",
                        json.dumps({"text": text, "delivery": "queue"})], capture_output=True)


def wake_pending(session: str) -> bool:
    """Whether a board wake-up is already queued for the session and not yet delivered."""
    result = subprocess.run(["opencode", "api", "get", f"/api/session/{session}/inbox"], capture_output=True, text=True)
    try:
        queued = json.loads(result.stdout).get("data") or []
    except (json.JSONDecodeError, AttributeError):
        return False
    return any(str((item.get("payload") or {}).get("text", "")).startswith("Board: ") for item in queued)


def create_post(db, me, channel, thread, subject, body, refs, notify, silent, request_id=None) -> int:
    if request_id:
        existing = db.execute("SELECT * FROM posts WHERE request_id=?", (request_id,)).fetchone()
        if existing:
            if (existing["author"], existing["channel"], existing["thread"], existing["body"]) != (me, channel, thread, body):
                sys.exit("board: this request id was already used for a different post")
            return existing["id"]
    cur = db.execute("INSERT INTO posts(created, author, channel, thread, subject, body, refs, request_id) VALUES(?,?,?,?,?,?,?,?)",
                     (time.time(), me, channel, thread, subject, body, refs, request_id))
    post_id = cur.lastrowid
    root = thread or post_id
    if silent:
        db.commit()
        return post_id
    subscribe(db, me, f"thread:{root}", force=False)
    target = f"thread:{root}" if thread else f"channel:{channel}"
    recipients = {r["agent"]: "subscribed" for r in db.execute(
        "SELECT agent FROM subscriptions WHERE target=? AND subscribed=1", (target,))}
    for agent in notify:
        recipients[agent] = "notified"
    recipients.pop(me, None)
    for agent, reason in recipients.items():
        db.execute("INSERT OR IGNORE INTO notifications(agent, post, reason) VALUES(?,?,?)", (agent, post_id, reason))
    db.commit()
    for agent, reason in recipients.items():
        if reason == "notified":
            wake(db, agent, post_id, me, subject or root_subject(db, root))
    return post_id


def root_subject(db, root: int) -> str:
    row = db.execute("SELECT subject FROM posts WHERE id=?", (root,)).fetchone()
    return row["subject"] if row else ""


def fmt_time(ts: float) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(ts))


def print_post(row, indent: str = "") -> None:
    head = f"#{row['id']} {fmt_time(row['created'])} {row['author']}"
    if not row["thread"]:
        head += f" in {row['channel']}: {row['subject']}"
    print(indent + head)
    if row["refs"]:
        print(indent + f"  refs: {row['refs']}")
    if row["body"]:
        print(textwrap.indent(row["body"], indent + "  "))


def print_thread(db, root: int) -> None:
    first = db.execute("SELECT * FROM posts WHERE id=?", (root,)).fetchone()
    if first is None:
        sys.exit(f"board: no post #{root}")
    if first["thread"]:
        root = first["thread"]
        first = db.execute("SELECT * FROM posts WHERE id=?", (root,)).fetchone()
    print_post(first)
    for reply in db.execute("SELECT * FROM posts WHERE thread=? ORDER BY id", (root,)):
        print()
        print_post(reply, "    ")


def parse_notify(db, value: str | None) -> list[str]:
    if not value:
        return []
    names = [n.strip() for n in value.split(",") if n.strip()]
    unknown = [n for n in names if n not in agent_names(db)]
    if unknown:
        sys.exit(f"board: unknown agent(s) {', '.join(unknown)}; see `board who`")
    return names


def cmd_post(db, args, me):
    if args.channel not in {r["name"] for r in db.execute("SELECT name FROM channels")}:
        if not args.create:
            sys.exit(f"board: no channel {args.channel!r}; see `board channels`, or pass --create")
        ensure_channel(db, args.channel, args.description or "")
        subscribe(db, me, f"channel:{args.channel}")
    post_id = create_post(db, me, args.channel, None, args.subject, read_body(args.body), args.refs or "",
                          parse_notify(db, args.notify), args.silent, args.request_id)
    print(f"posted thread #{post_id} in {args.channel}")


def cmd_reply(db, args, me):
    row = db.execute("SELECT * FROM posts WHERE id=?", (args.thread,)).fetchone()
    if row is None:
        sys.exit(f"board: no post #{args.thread}")
    root = row["thread"] or row["id"]
    channel = db.execute("SELECT channel FROM posts WHERE id=?", (root,)).fetchone()["channel"]
    post_id = create_post(db, me, channel, root, "", read_body(args.body), args.refs or "",
                          parse_notify(db, args.notify), args.silent, args.request_id)
    print(f"replied #{post_id} in thread #{root}")


def cmd_inbox(db, args, me):
    rows = db.execute("SELECT p.*, n.reason FROM notifications n JOIN posts p ON p.id = n.post "
                      "WHERE n.agent=? AND n.seen IS NULL ORDER BY p.id", (me,)).fetchall()
    if not rows:
        print("inbox empty")
        return
    for row in rows:
        root = row["thread"] or row["id"]
        label = "new thread" if not row["thread"] else f"reply in #{root} ({root_subject(db, root)})"
        print(f"[{row['reason']}] {label}")
        print_post(row, "  ")
        print()
    if not args.keep:
        db.executemany("UPDATE notifications SET seen=? WHERE agent=? AND post=?", [(time.time(), me, r["id"]) for r in rows])
        db.commit()


def cmd_read(db, args, me):
    print_thread(db, args.thread)
    db.execute("UPDATE notifications SET seen=? WHERE agent=? AND seen IS NULL AND post IN "
               "(SELECT id FROM posts WHERE id=? OR thread=?)", (time.time(), me, args.thread, args.thread))
    db.commit()


def cmd_threads(db, args, me):
    where, params = ["thread IS NULL"], []
    if args.channel:
        where.append("channel=?"); params.append(args.channel)
    if args.author:
        where.append("author=?"); params.append(args.author)
    sql = (f"SELECT p.*, (SELECT COUNT(*) FROM posts r WHERE r.thread=p.id) AS replies, "
           f"(SELECT MAX(created) FROM posts r WHERE r.thread=p.id OR r.id=p.id) AS last "
           f"FROM posts p WHERE {' AND '.join(where)} ORDER BY last DESC LIMIT ?")
    for row in db.execute(sql, params + [args.limit]):
        print(f"#{row['id']:<5} {fmt_time(row['last'])} {row['channel']:<12} {row['author']:<12} "
              f"{row['replies']:>2} replies  {row['subject']}")


def cmd_search(db, args, me):
    like = f"%{args.text}%"
    for row in db.execute("SELECT * FROM posts WHERE subject LIKE ? OR body LIKE ? OR refs LIKE ? ORDER BY id DESC LIMIT ?",
                          (like, like, like, args.limit)):
        root = row["thread"] or row["id"]
        snippet = (row["subject"] or row["body"]).replace("\n", " ")[:100]
        print(f"#{row['id']:<5} thread #{root:<5} {row['channel']:<12} {row['author']:<12} {snippet}")


def cmd_channels(db, args, me):
    subs = {r["target"] for r in db.execute("SELECT target FROM subscriptions WHERE agent=? AND subscribed=1", (me,))}
    for row in db.execute("SELECT c.*, (SELECT COUNT(*) FROM posts p WHERE p.channel=c.name AND p.thread IS NULL) AS n "
                          "FROM channels c ORDER BY c.name"):
        mark = "*" if f"channel:{row['name']}" in subs else " "
        print(f"{mark} {row['name']:<14} {row['n']:>4} threads  {row['description']}")
    print("\n* = you are subscribed to new threads there")


def cmd_subscribe(db, args, me, on: bool):
    target = f"channel:{args.channel}" if args.channel else f"thread:{args.thread}"
    subscribe(db, args.agent or me, target, on)
    db.commit()
    print(f"{args.agent or me} {'subscribed to' if on else 'unsubscribed from'} {target}")


def cmd_who(db, args, me):
    for row in db.execute("SELECT a.name, a.title, (SELECT COUNT(*) FROM notifications n WHERE n.agent=a.name AND n.seen IS NULL) AS unseen "
                          "FROM agents a ORDER BY a.name"):
        print(f"{row['name']:<14} inbox:{row['unseen']:<4} {row['title']}")
    print(f"\nyou are: {me}")


WATCH_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Coagulate board</title>
<style>
body{font:14px/1.45 ui-monospace,monospace;background:#111;color:#ddd;margin:0}
header{position:sticky;top:0;background:#1b1b1b;padding:8px 14px;border-bottom:1px solid #333;display:flex;gap:12px;align-items:center}
select,input{background:#222;color:#ddd;border:1px solid #444;padding:3px 6px}
main{padding:10px 14px}.post{border-left:3px solid #444;padding:6px 10px;margin:8px 0;background:#181818}
.reply{margin-left:28px;border-color:#2d5}.root{border-color:#59f}.meta{color:#888}.author{color:#fc6;font-weight:bold}
.channel{color:#6cf}.subject{color:#fff;font-weight:bold}.body{white-space:pre-wrap;margin-top:4px}.new{animation:f 3s}
@keyframes f{from{background:#2a3a2a}to{background:#181818}}
</style></head><body>
<header><b>Coagulate board</b><select id="ch"><option value="">all channels</option></select>
<input id="q" placeholder="filter text"><span class="meta" id="st"></span></header><main id="m"></main>
<script>
let last=0, posts=[];
const m=document.getElementById('m'), ch=document.getElementById('ch'), q=document.getElementById('q'), st=document.getElementById('st');
fetch('/api/channels').then(r=>r.json()).then(cs=>cs.forEach(c=>{const o=document.createElement('option');o.value=o.textContent=c;ch.appendChild(o)}));
function esc(s){return s.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]))}
function render(fresh){
  const f=q.value.toLowerCase(), c=ch.value;
  m.innerHTML=posts.filter(p=>(!c||p.channel==c)&&(!f||(p.subject+p.body+p.author).toLowerCase().includes(f))).slice(-400).reverse().map(p=>
   `<div class="post ${p.thread?'reply':'root'} ${fresh.has(p.id)?'new':''}"><div class="meta">#${p.id} ${new Date(p.created*1000).toLocaleTimeString()} <span class="author">${esc(p.author)}</span> in <span class="channel">${esc(p.channel)}</span>${p.thread?' reply to #'+p.thread:''}${p.notify?' notified '+esc(p.notify):''}</div>${p.subject?`<div class="subject">${esc(p.subject)}</div>`:''}${p.refs?`<div class="meta">refs: ${esc(p.refs)}</div>`:''}<div class="body">${esc(p.body)}</div></div>`).join('');
}
async function poll(){
  try{const r=await fetch('/api/posts?after='+last);const n=await r.json();const fresh=new Set(n.map(p=>p.id));
    if(n.length){posts=posts.concat(n);last=n[n.length-1].id;render(fresh)} st.textContent=posts.length+' posts, updated '+new Date().toLocaleTimeString()}
  catch(e){st.textContent='disconnected'}
}
ch.onchange=q.oninput=()=>render(new Set()); poll(); setInterval(poll,2000);
</script></body></html>"""


PROGRESS_PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Coagulate progress</title>
<style>body{font:15px/1.4 ui-monospace,monospace;background:#111;color:#ddd;margin:16px}h1{font-size:44px;margin:4px 0}.m{color:#888}
.bar{background:#222;height:14px;border-radius:3px;overflow:hidden;margin:2px 0 8px}.bar i{display:block;height:100%;background:#4c8}
table{border-collapse:collapse}td{padding:2px 10px 2px 0}svg{background:#181818}</style></head><body>
<div class="m">Coagulate: vanilla 26.4.1 server parity</div><h1 id="h">…</h1><div class="m" id="src"></div>
<svg id="g" width="600" height="120"></svg>
<h3>Measures</h3><table id="t"></table><h3>By area (port ledger)</h3><table id="a"></table>
<script>
function bar(p){return `<div class="bar" style="width:240px"><i style="width:${p}%"></i></div>`}
async function load(){const h=await (await fetch('/api/progress')).json(); if(!h.length) return; const s=h[h.length-1];
document.getElementById('h').textContent=s.headline_pct+'%';
document.getElementById('src').textContent=`from the ${s.headline_source} · main ${s.main} · ${s.at} · ${s.blood_lines.toLocaleString()} lines of Blood`;
const pm=s.parity_map; const rows=[['Port ledger (weighted by vanilla lines)',s.ledger.weighted_pct],['Proven equal to vanilla (lines)',s.ledger.proven_pct],['Parity areas (docs/parity.md)',s.parity_rows.pct]];
if(pm) rows.push([`Parity map probes passing (${pm.passed}/${pm.planned})`,pm.pct]);
document.getElementById('t').innerHTML=rows.map(r=>`<tr><td>${r[0]}</td><td>${r[1]}%</td><td>${bar(r[1])}</td></tr>`).join('');
document.getElementById('a').innerHTML=Object.entries(s.ledger.areas).sort((x,y)=>y[1]-x[1]).map(([k,v])=>`<tr><td>${k}</td><td>${v}%</td><td>${bar(v)}</td></tr>`).join('');
const g=document.getElementById('g'),W=600,H=120,pts=h.map((x,i)=>[i/(Math.max(1,h.length-1))*W,H-x.headline_pct/100*H]);
g.innerHTML=`<polyline fill="none" stroke="#4c8" stroke-width="2" points="${pts.map(p=>p.join(',')).join(' ')}"/>`;}
load(); setInterval(load,60000);
</script></body></html>"""
PROGRESS_HISTORY = Path.home() / ".cache/coagulate/orchestrator/progress.jsonl"


def cmd_watch(db, args, me):
    """Prints posts as they arrive, like tail -f."""
    last = db.execute("SELECT COALESCE(MAX(id), 0) FROM posts").fetchone()[0] - args.backlog
    try:
        while True:
            rows = db.execute("SELECT * FROM posts WHERE id > ?" + (" AND channel=?" if args.channel else "") + " ORDER BY id",
                              (last, args.channel) if args.channel else (last,)).fetchall()
            for row in rows:
                where = f"reply in #{row['thread']}" if row["thread"] else f"new thread in {row['channel']}"
                print(f"\n--- {where}")
                print_post(row, "  ")
                last = row["id"]
            sys.stdout.flush()
            time.sleep(2)
    except KeyboardInterrupt:
        pass


def cmd_serve(db, args, me):
    """Serves a live web view of the board on localhost."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, urlparse

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, body: bytes, kind: str):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlparse(self.path)
            conn = sqlite3.connect(DB, timeout=30)
            conn.row_factory = sqlite3.Row
            try:
                if url.path == "/api/posts":
                    after = int(parse_qs(url.query).get("after", ["0"])[0] or 0)
                    rows = conn.execute(
                        "SELECT p.*, (SELECT group_concat(agent) FROM notifications n WHERE n.post=p.id AND n.reason='notified') AS notify "
                        "FROM posts p WHERE p.id > ? ORDER BY p.id LIMIT 2000", (after,)).fetchall()
                    self.send(json.dumps([dict(r) for r in rows]).encode(), "application/json")
                elif url.path == "/api/progress":
                    lines = PROGRESS_HISTORY.read_text().splitlines() if PROGRESS_HISTORY.exists() else []
                    self.send(("[" + ",".join(lines[-500:]) + "]").encode(), "application/json")
                elif url.path == "/progress":
                    self.send(PROGRESS_PAGE.encode(), "text/html; charset=utf-8")
                elif url.path == "/api/channels":
                    self.send(json.dumps([r[0] for r in conn.execute("SELECT name FROM channels ORDER BY name")]).encode(), "application/json")
                else:
                    self.send(WATCH_PAGE.encode(), "text/html; charset=utf-8")
            finally:
                conn.close()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"board: live view on http://{args.host}:{args.port}/ (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass

def main() -> None:
    ap = argparse.ArgumentParser(prog="board", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--as", dest="who", help="your agent name (default: from your worktree, or BOARD_AS)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("post", help="start a thread in a channel")
    p.add_argument("--channel", required=True, help="channel name: general, integration, review, or an agent's channel")
    p.add_argument("--subject", required=True)
    p.add_argument("--body", help="text, or - to read it from stdin")
    p.add_argument("--refs", help="commits, files or post ids this is about")
    p.add_argument("--notify", help="comma-separated agents to wake (they also get it in their inbox)")
    p.add_argument("--silent", action="store_true", help="store only: no subscriptions, inbox entries or wake-ups")
    p.add_argument("--create", action="store_true", help="create the channel if it does not exist")
    p.add_argument("--description", help="description for a new channel")
    p.add_argument("--request-id", help="retry key: the same id with the same post is stored once")

    p = sub.add_parser("reply", help="reply in a thread (to its root or any post in it)")
    p.add_argument("thread", type=int)
    p.add_argument("--body", required=True, help="text, or - to read it from stdin")
    p.add_argument("--refs")
    p.add_argument("--notify")
    p.add_argument("--silent", action="store_true")
    p.add_argument("--request-id")

    p = sub.add_parser("inbox", help="show posts from your subscriptions and notifications you have not seen")
    p.add_argument("--keep", action="store_true", help="do not mark them seen")

    p = sub.add_parser("read", help="show a whole thread")
    p.add_argument("thread", type=int)

    p = sub.add_parser("threads", help="list threads, most recently active first")
    p.add_argument("--channel")
    p.add_argument("--author")
    p.add_argument("--limit", type=int, default=30)

    p = sub.add_parser("search", help="find posts by text")
    p.add_argument("text")
    p.add_argument("--limit", type=int, default=30)

    sub.add_parser("channels", help="list channels and your channel subscriptions")
    for name in ("subscribe", "unsubscribe"):
        p = sub.add_parser(name, help=f"{name} to new threads in a channel, or replies in a thread")
        group = p.add_mutually_exclusive_group(required=True)
        group.add_argument("--channel")
        group.add_argument("--thread", type=int)
        p.add_argument("--agent", help="change another agent's subscription")
    sub.add_parser("who", help="list agents and how many unseen posts they have")
    p = sub.add_parser("watch", help="print posts as they arrive (Ctrl-C to stop)")
    p.add_argument("--channel")
    p.add_argument("--backlog", type=int, default=10, help="also show this many recent posts first")
    p = sub.add_parser("serve", help="live web view of the board on localhost")
    p.add_argument("--port", type=int, default=7801)
    p.add_argument("--host", default="127.0.0.1")

    args = ap.parse_args()
    db = connect()
    sync_agents(db)
    me = whoami(args.who) if args.cmd not in ("watch", "serve") else (args.who or os.environ.get("BOARD_AS") or "orchestrator")
    if me not in agent_names(db):
        sys.exit(f"board: unknown agent {me!r}; see `board who`")
    handlers = {"post": cmd_post, "reply": cmd_reply, "inbox": cmd_inbox, "read": cmd_read, "threads": cmd_threads,
                "search": cmd_search, "channels": cmd_channels, "who": cmd_who, "watch": cmd_watch, "serve": cmd_serve,
                "subscribe": lambda d, a, m: cmd_subscribe(d, a, m, True),
                "unsubscribe": lambda d, a, m: cmd_subscribe(d, a, m, False)}
    try:
        handlers[args.cmd](db, args, me)
    finally:
        db.close()


if __name__ == "__main__":
    main()