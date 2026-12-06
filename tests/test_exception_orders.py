r"""Run in the installed CampusErrand root:
    .\.venv\Scripts\python.exe -m unittest discover -s tests -p test_exception_orders.py -v
No changes to your real DB; tests use TemporaryDirectory and SQLite.
"""
from __future__ import annotations
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from app import db, course_features as cf, exception_orders as eo


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dbfile = Path(self.temp.name) / 'test.db'
        self.original_dbpath = db.DB_PATH
        db.DB_PATH = str(self.dbfile)
        db.init_db()
        self.conn = db.get_conn()
        self.conn.execute("INSERT INTO users(id,name,student_id,balance) VALUES(1,'A','A1',100)")
        self.conn.execute("INSERT INTO users(id,name,student_id,balance) VALUES(2,'B','B2',100)")
        self.conn.commit()
        self.conn.close()

    def tearDown(self):
        db.DB_PATH = self.original_dbpath
        self.temp.cleanup()

    def make_order(self, status='open', bounty=8, runner_id=None, escrow='held', reason=None, due='2000-01-01 00:00:00'):
        c=db.get_conn()
        c.execute("UPDATE users SET balance=92 WHERE id=1")
        cur = c.execute('''INSERT INTO errands(title,description,category,size,pickup,delivery,bounty,
            requester_id,runner_id,pickup_code,content,audit_status,audit_note,status,tags,item_number,
            open_expires_at,exception_reason)
            VALUES ('Test','desc','parcel','medium','Hengqin','Dorm',?,1,?,'OLD_CODE','books',
                    'approved','',?, '', 'P100', ?, ?)''', (bounty, runner_id, status, due, reason))
        eid=cur.lastrowid
        c.execute('INSERT INTO course_escrows(errand_id,bounty_cents,bounty_state) VALUES(?,?,?)', (eid,int(bounty*100),escrow))
        c.commit();c.close()
        return eid

    def test_expiry_refunds_only_once(self):
        eid=self.make_order()
        self.assertEqual(eo.expire_due(), [eid])
        self.assertEqual(eo.expire_due(), [])
        c=db.get_conn()
        self.assertEqual(c.execute('SELECT balance FROM users WHERE id=1').fetchone()[0],100.0)
        self.assertEqual(c.execute('SELECT status FROM errands WHERE id=?',(eid,)).fetchone()[0],'cancelled')
        self.assertEqual(c.execute('SELECT COUNT(*) FROM course_exception_events WHERE errand_id=?',(eid,)).fetchone()[0],1)
        c.close()

    def test_accepted_never_auto_expired(self):
        eid=self.make_order(status='accepted',runner_id=2)
        self.assertEqual(eo.expire_due(), [])
        c=db.get_conn()
        self.assertEqual(c.execute('SELECT status FROM errands WHERE id=?',(eid,)).fetchone()[0],'accepted')
        c.close()

    def test_relist_new_order_and_one_hold(self):
        eid=self.make_order()
        eo.expire_due()
        with patch.object(eo.audit_rules, 'review', return_value={'status':'approved','note':'OK'}):
            result=eo.relist(eid, eo.RelistInput(user_id=1,pickup_code='NEW_CODE',open_hours=24))
            with self.assertRaises(HTTPException) as cm:
                eo.relist(eid, eo.RelistInput(user_id=1,pickup_code='NEW_CODE2',open_hours=24))
        self.assertEqual(cm.exception.status_code,409)
        c=db.get_conn()
        new=c.execute('SELECT * FROM errands WHERE id=?',(result['id'],)).fetchone()
        self.assertEqual(new['relisted_from'],eid)
        self.assertEqual(new['pickup_code'],'NEW_CODE')
        self.assertEqual(new['status'],'open')
        self.assertEqual(c.execute('SELECT balance FROM users WHERE id=1').fetchone()[0],92.0)
        c.close()

    def test_other_person_cannot_relist(self):
        eid=self.make_order()
        eo.expire_due()
        with self.assertRaises(HTTPException) as cm:
            eo.relist(eid, eo.RelistInput(user_id=2,pickup_code='NEW'))
        self.assertEqual(cm.exception.status_code,403)

    def test_no_show_requires_verified_case(self):
        eid=self.make_order(status='cancelled', runner_id=2, reason='verified_no_show')
        with self.assertRaises(HTTPException):
            eo.relist(eid,eo.RelistInput(user_id=1,pickup_code='NEW'))
        c=db.get_conn()
        c.execute("INSERT INTO course_cases(errand_id,claimant_id,runner_id,kind,evidence_note,status) VALUES(?,1,2,'no_show','confirmed missing delivery','confirmed')",(eid,))
        c.commit();c.close()
        with patch.object(eo.audit_rules, 'review',return_value={'status':'approved','note':'OK'}):
            self.assertEqual(eo.relist(eid,eo.RelistInput(user_id=1,pickup_code='NEW'))['status'],'open')


if __name__=='__main__':
    unittest.main()
