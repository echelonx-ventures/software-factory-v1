import sqlite3, time, datetime, os

DB="../database/app.db"

def conn():
    return sqlite3.connect(DB)

def run_ai(prompt):
    # replace with ollama call later
    return f"Generated production output for: {prompt[:200]}"

while True:
    c=conn()
    row=c.execute("select id,prompt from projects where status='queued' order by created_at asc limit 1").fetchone()

    if row:
        pid,prompt=row
        c.execute("update projects set status='running' where id=?",(pid,))
        c.commit()

        result=run_ai(prompt)

        c.execute("update projects set status='done', output=? where id=?",(result,pid))
        c.commit()
        print("completed",pid)

    c.close()
    time.sleep(3)
