"""Operator-authorized one-time room deletion. Never expose a reusable credential.
The hash of the expiring grant is stored locally; only Fly SSH can issue a grant.
No upstream session credential is saved or returned.
"""
import argparse
import hashlib
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
import os

@contextmanager
def transaction(path):
    c=sqlite3.connect(path,timeout=10,isolation_level=None)
    c.row_factory=sqlite3.Row
    try:
        c.execute('BEGIN IMMEDIATE')
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:c.close()

def schema(c):
    c.execute("""CREATE TABLE IF NOT EXISTS room_delete_grants(
        room_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL,
        digest TEXT NOT NULL, expires REAL NOT NULL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS room_deletions(
        room_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL,
        state TEXT NOT NULL, updated REAL NOT NULL)""")

def known_cid(c,rid):
    row=c.execute("""SELECT upstream_conversation_id FROM jobs WHERE room_id=?
        AND status='completed' AND source='authorized_web2' AND sent=1 AND observed=1
        AND upstream_conversation_id IS NOT NULL AND upstream_response_id IS NOT NULL
        ORDER BY created DESC,rowid DESC LIMIT 1""",(rid,)).fetchone()
    if row:return row[0]
    row=c.execute("SELECT conversation_id FROM room_bootstrap WHERE room_id=? AND state='complete'",(rid,)).fetchone()
    return row[0] if row else None

def issue(path,task,rid,cid):
    token=secrets.token_urlsafe(32)
    with transaction(path) as c:
        schema(c)
        row=c.execute('SELECT * FROM rooms WHERE task_id=? AND room_id=?',(task,rid)).fetchone()
        if not row or row['lifecycle'] not in ('open','closed') or known_cid(c,rid)!=cid:
            raise ValueError('ROOM_DELETE_ID_MISMATCH')
        if c.execute("SELECT 1 FROM jobs WHERE room_id=? AND status IN ('queued','running')",(rid,)).fetchone():
            raise ValueError('ROOM_DELETE_BUSY')
        if c.execute('SELECT 1 FROM room_deletions WHERE room_id=?',(rid,)).fetchone():
            raise ValueError('ROOM_DELETE_ALREADY_REQUESTED')
        c.execute('INSERT OR REPLACE INTO room_delete_grants VALUES(?,?,?,?)',
                  (rid,cid,hashlib.sha256(token.encode()).hexdigest(),time.time()+300))
    return token

def consume(c,rid,cid,token):
    import hmac
    row=c.execute('SELECT * FROM room_delete_grants WHERE room_id=?',(rid,)).fetchone()
    if not row or row['conversation_id']!=cid or row['expires']<time.time():return False
    if not hmac.compare_digest(row['digest'],hashlib.sha256(token.encode()).hexdigest()):return False
    c.execute('DELETE FROM room_delete_grants WHERE room_id=?',(rid,))
    c.execute("INSERT INTO room_deletions VALUES(?,?,'queued',?)",(rid,cid,time.time()))
    return True

def transition(path,rid,cid,previous,next_state):
    with transaction(path) as c:
        row=c.execute('SELECT lifecycle FROM rooms WHERE room_id=?',(rid,)).fetchone()
        if not row or row['lifecycle']!='deleting' or known_cid(c,rid)!=cid:
            raise RuntimeError('ROOM_DELETE_OWNERSHIP_CHANGED')
        n=c.execute('UPDATE room_deletions SET state=?,updated=? WHERE room_id=? AND conversation_id=? AND state=?',
                    (next_state,time.time(),rid,cid,previous)).rowcount
        if n!=1:raise RuntimeError('ROOM_DELETE_STATE_CHANGED')
        if next_state=='deleted':
            c.execute("UPDATE rooms SET lifecycle='deleted',runtime_state='closed',target_id=NULL,error=NULL,updated=? WHERE room_id=?",(time.time(),rid))
        elif next_state=='uncertain':
            c.execute("UPDATE rooms SET runtime_state='error',error='ROOM_DELETE_UNCERTAIN',updated=? WHERE room_id=?",(time.time(),rid))

def main():
    p=argparse.ArgumentParser(description='Issue a single room-bound deletion authorization valid for five minutes.')
    p.add_argument('--task',required=True);p.add_argument('--room',required=True);p.add_argument('--conversation',required=True)
    args=p.parse_args()
    path=Path(os.environ.get('HITEL_DB','/data/hitel.sqlite3'))
    print(issue(path,args.task,args.room,args.conversation))

if __name__=='__main__':main()
