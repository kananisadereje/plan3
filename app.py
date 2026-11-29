import os, io, psycopg2, psycopg2.extras
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import uuid
from functools import wraps
from flask import Flask, g, render_template, request, redirect, url_for, session, send_file, send_from_directory, jsonify, abort, flash
import re
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from i18n import T

app = Flask(__name__)
app.config.update(SECRET_KEY=os.environ.get('SECRET_KEY', 'change-me'), MAX_CONTENT_LENGTH=10*1024*1024,
                  SESSION_COOKIE_SECURE=bool(os.environ.get('PROD')), SESSION_COOKIE_HTTPONLY=True)
DSN = os.environ.get('DATABASE_URL', 'postgresql://postgres:postgres@localhost/itpms')
UP = os.path.join(os.path.dirname(__file__), 'uploads')
lm = LoginManager(app); lm.login_view = 'login'

def db():
    if 'db' not in g: g.db = psycopg2.connect(DSN, cursor_factory=psycopg2.extras.RealDictCursor)
    return g.db
@app.teardown_appcontext
def close(_):
    c = g.pop('db', None)
    if c: c.close()
def q(sql, a=(), one=False, w=False):
    with db().cursor() as c:
        c.execute(sql, a)
        r = (c.fetchone() if one else c.fetchall()) if c.description else None
    if w: db().commit()
    return r

AREA_SEED = [
    ('Federal', 'federal', None),
    ('Oromia', 'region', 'Federal'),
    ('Finfinnee / Addis Ababa', 'city', 'Federal'),
    ('Dire Dawa', 'city', 'Federal'),
    ('Shaggar City', 'city', 'Oromia'),
    ('Jima City', 'city', 'Oromia'),
    ('Adama City', 'city', 'Oromia'),
    ('Nekemte City', 'city', 'Oromia'),
    ('Centeral Zone', 'zone', 'Oromia'),
    ('West Zone', 'zone', 'Oromia'),
    ('North Zone', 'zone', 'Oromia'),
    ('Burayu Subcity', 'subcity', 'Shaggar City'),
    ('Gafarsa Guje Subcity', 'subcity', 'Shaggar City'),
    ('Malka Nono Subcity', 'subcity', 'Shaggar City'),
    ('Gafarsa Egdu Woreda', 'woreda', 'Gafarsa Guje Subcity'),
    ('Guje Woreda', 'woreda', 'Gafarsa Guje Subcity'),
    ('Walmera Woreda', 'woreda', 'Centeral Zone'),
    ('Guduru Woreda', 'woreda', 'West Zone'),
]
OFFICE_NAMES = [
    'Office of Planning and Finance',
    'Administrative Office',
    'Office of Public Organization Affairs',
    'Office of Industry and Enterprise',
    'Land Office',
    'Office of Construction',
    'Revenue Office',
    'Office of Education',
    'Health Office',
    'Office of Trade and Investment',
    'Office of Roads and Transportation',
    'Office of the Planning House',
    'Office of Security',
    'Office of Environmental Protection',
    'Office of Agriculture',
    'Office of the Busa Gonofa',
]
OFFICE_KIND = {'Administrative Office': 'administrative'}

def insert_named_offices():
    for a in q("SELECT id FROM areas"):
        for name in OFFICE_NAMES:
            kind = OFFICE_KIND.get(name, 'regular')
            q("""INSERT INTO offices(name,area_id,kind)
                 SELECT %s,%s,%s WHERE NOT EXISTS(SELECT 1 FROM offices WHERE name=%s AND area_id=%s)""",
              (name, a['id'], kind, name, a['id']), w=True)
    federal = q("SELECT id FROM areas WHERE name='Federal' AND level='federal' LIMIT 1", one=True)
    if federal:
        q("""INSERT INTO offices(name,area_id,kind)
             SELECT 'President Office',%s,'president'
             WHERE NOT EXISTS(SELECT 1 FROM offices WHERE name='President Office' AND area_id=%s)""",
          (federal['id'], federal['id']), w=True)

def seed_org():
    if q("SELECT value FROM app_meta WHERE key='areas_seeded'", one=True):
        return
    for name, level, parent in AREA_SEED:
        q("""INSERT INTO areas(name,level,parent_id)
             SELECT %s,%s,(SELECT id FROM areas WHERE name=%s LIMIT 1)
             WHERE NOT EXISTS(SELECT 1 FROM areas WHERE name=%s)""",
          (name, level, parent, name), w=True)
    q("UPDATE areas SET level='region',parent_id=(SELECT id FROM areas WHERE name='Federal' LIMIT 1) WHERE name='Oromia'", w=True)
    q("UPDATE areas SET level='city',parent_id=(SELECT id FROM areas WHERE name='Federal' LIMIT 1) WHERE name IN ('Finfinnee / Addis Ababa','Dire Dawa')", w=True)
    q("UPDATE areas SET level='zone' WHERE name IN ('Centeral Zone','West Zone','North Zone')", w=True)
    insert_named_offices()
    q("INSERT INTO app_meta(key,value) VALUES('areas_seeded','1') ON CONFLICT(key) DO NOTHING", w=True)

def seed_area_v2():
    if q("SELECT value FROM app_meta WHERE key='area_levels_v2'", one=True):
        return
    for name, level, parent in AREA_SEED:
        q("""INSERT INTO areas(name,level,parent_id)
             SELECT %s,%s,(SELECT id FROM areas WHERE name=%s LIMIT 1)
             WHERE NOT EXISTS(SELECT 1 FROM areas WHERE name=%s)""",
          (name, level, parent, name), w=True)
    q("UPDATE areas SET level='federal',parent_id=NULL WHERE name='Federal'", w=True)
    q("UPDATE areas SET level='region',parent_id=(SELECT id FROM areas WHERE name='Federal' LIMIT 1) WHERE name='Oromia'", w=True)
    q("UPDATE areas SET level='city',parent_id=(SELECT id FROM areas WHERE name='Federal' LIMIT 1) WHERE name IN ('Finfinnee / Addis Ababa','Dire Dawa')", w=True)
    q("""UPDATE areas SET level='zone',parent_id=(SELECT id FROM areas WHERE name='Oromia' AND level='region' LIMIT 1)
         WHERE name IN ('Centeral Zone','West Zone','North Zone')""", w=True)
    q("UPDATE areas SET parent_id=(SELECT id FROM areas WHERE name='West Zone' LIMIT 1) WHERE name='Guduru Woreda'", w=True)
    q("UPDATE areas SET parent_id=(SELECT id FROM areas WHERE name='Centeral Zone' LIMIT 1) WHERE name='Walmera Woreda'", w=True)
    q("INSERT INTO app_meta(key,value) VALUES('area_levels_v2','1') ON CONFLICT(key) DO NOTHING", w=True)

def seed_parents_v3():
    if q("SELECT value FROM app_meta WHERE key='area_parents_v3'", one=True):
        return
    q("INSERT INTO areas(name,level,parent_id) SELECT 'Federal','federal',NULL WHERE NOT EXISTS(SELECT 1 FROM areas WHERE name='Federal')", w=True)
    q("UPDATE areas SET name='Finfinnee / Addis Ababa' WHERE name='Addis Ababa' AND NOT EXISTS(SELECT 1 FROM areas WHERE name='Finfinnee / Addis Ababa')", w=True)
    q("UPDATE areas SET level='federal',parent_id=NULL WHERE name='Federal'", w=True)
    q("UPDATE areas SET parent_id=(SELECT id FROM areas WHERE name='Federal' LIMIT 1) WHERE level='region'", w=True)
    q("UPDATE areas SET level='city',parent_id=(SELECT id FROM areas WHERE name='Federal' LIMIT 1) WHERE name IN ('Finfinnee / Addis Ababa','Addis Ababa','Dire Dawa')", w=True)
    q("""INSERT INTO offices(name,area_id,kind)
         SELECT 'President Office',(SELECT id FROM areas WHERE name='Federal' LIMIT 1),'president'
         WHERE NOT EXISTS(SELECT 1 FROM offices WHERE name='President Office' AND area_id=(SELECT id FROM areas WHERE name='Federal' LIMIT 1))""", w=True)
    q("INSERT INTO app_meta(key,value) VALUES('area_parents_v3','1') ON CONFLICT(key) DO NOTHING", w=True)

def seed_parents_v4():
    if q("SELECT value FROM app_meta WHERE key='area_parents_v4'", one=True):
        return
    federal = q("SELECT id FROM areas WHERE name='Federal' LIMIT 1", one=True)
    president = q("SELECT id FROM areas WHERE name='President' LIMIT 1", one=True)
    if federal:
        q("UPDATE areas SET parent_id=%s WHERE level='region' AND parent_id IS DISTINCT FROM %s",
          (federal['id'], federal['id']), w=True)
        q("UPDATE areas SET level='city',parent_id=%s WHERE name IN ('Finfinnee / Addis Ababa','Addis Ababa','Dire Dawa')",
          (federal['id'],), w=True)
        if president:
            q("UPDATE offices SET area_id=%s WHERE area_id=%s AND name='President Office'",
              (federal['id'], president['id']), w=True)
        q("""INSERT INTO offices(name,area_id,kind)
             SELECT 'President Office',%s,'president'
             WHERE NOT EXISTS(SELECT 1 FROM offices WHERE name='President Office' AND area_id=%s)""",
          (federal['id'], federal['id']), w=True)
    if president and federal:
        q("""DELETE FROM offices WHERE area_id=%s
             AND id NOT IN (SELECT office_id FROM users WHERE office_id IS NOT NULL)
             AND id NOT IN (SELECT from_office_id FROM dispatches WHERE from_office_id IS NOT NULL)
             AND id NOT IN (SELECT to_office_id FROM dispatches WHERE to_office_id IS NOT NULL)""",
          (president['id'],), w=True)
        q("""DELETE FROM areas WHERE id=%s AND NOT EXISTS(SELECT 1 FROM offices WHERE area_id=%s)
             AND NOT EXISTS(SELECT 1 FROM areas WHERE parent_id=%s)""",
          (president['id'], president['id'], president['id']), w=True)
    q("INSERT INTO app_meta(key,value) VALUES('area_parents_v4','1') ON CONFLICT(key) DO NOTHING", w=True)

def seed_parents_v5():
    if q("SELECT value FROM app_meta WHERE key='area_parents_v5'", one=True):
        return
    federal = q("SELECT id FROM areas WHERE name='Federal' AND level='federal' LIMIT 1", one=True)
    if federal:
        keep = q("""SELECT o.id FROM offices o WHERE o.name='President Office' AND o.area_id=%s
                    ORDER BY CASE WHEN EXISTS(SELECT 1 FROM users u WHERE u.office_id=o.id)
                                   OR EXISTS(SELECT 1 FROM dispatches d
                                             WHERE d.from_office_id=o.id OR d.to_office_id=o.id)
                                  THEN 0 ELSE 1 END, o.id LIMIT 1""", (federal['id'],), one=True)
        if not keep:
            q("INSERT INTO offices(name,area_id,kind) VALUES('President Office',%s,'president')", (federal['id'],), w=True)
            keep = q("SELECT id FROM offices WHERE name='President Office' AND area_id=%s ORDER BY id LIMIT 1",
                     (federal['id'],), one=True)
        if keep:
            q("""UPDATE users SET office_id=%s WHERE office_id IN
                 (SELECT id FROM offices WHERE name='President Office' AND id<>%s)""",
              (keep['id'], keep['id']), w=True)
            q("""UPDATE dispatches SET from_office_id=%s WHERE from_office_id IN
                 (SELECT id FROM offices WHERE name='President Office' AND id<>%s)""",
              (keep['id'], keep['id']), w=True)
            q("""UPDATE dispatches SET to_office_id=%s WHERE to_office_id IN
                 (SELECT id FROM offices WHERE name='President Office' AND id<>%s)""",
              (keep['id'], keep['id']), w=True)
            q("DELETE FROM offices WHERE name='President Office' AND id<>%s", (keep['id'],), w=True)
        q("""DELETE FROM offices WHERE area_id IN (SELECT id FROM areas WHERE name='Oromia' AND level<>'region')
             AND id NOT IN (SELECT office_id FROM users WHERE office_id IS NOT NULL)
             AND id NOT IN (SELECT from_office_id FROM dispatches WHERE from_office_id IS NOT NULL)
             AND id NOT IN (SELECT to_office_id FROM dispatches WHERE to_office_id IS NOT NULL)""", w=True)
        q("""DELETE FROM areas WHERE name='Oromia' AND level<>'region'
             AND NOT EXISTS(SELECT 1 FROM offices WHERE area_id=areas.id)
             AND NOT EXISTS(SELECT 1 FROM areas child WHERE child.parent_id=areas.id)""", w=True)
    q("INSERT INTO app_meta(key,value) VALUES('area_parents_v5','1') ON CONFLICT(key) DO NOTHING", w=True)

def seed_offices():
    if q("SELECT value FROM app_meta WHERE key='offices_named_v4'", one=True):
        return
    insert_named_offices()
    q("INSERT INTO app_meta(key,value) VALUES('offices_named_v4','1') ON CONFLICT(key) DO NOTHING", w=True)

def audit(act, detail=''):
    q("INSERT INTO audit_logs(user_id,action,detail) VALUES(%s,%s,%s)", (current_user.id, act, detail), w=True)

R_USER, R_LEADER, R_SUPERVISOR, R_DIRECTOR, R_ADMIN = 'user', 'leader', 'supervisor', 'director', 'admin'
ROLES_ALL = (R_USER, R_LEADER, R_SUPERVISOR, R_DIRECTOR, R_ADMIN)
ROLES_EDIT = (R_USER, R_LEADER, R_SUPERVISOR, R_DIRECTOR)
ROLES_PLAN_EDIT = ROLES_EDIT + (R_ADMIN,)
ROLES_APPROVE = (R_SUPERVISOR, R_DIRECTOR)
ROLES_PLAN_APPROVE = ROLES_APPROVE + (R_ADMIN,)
ROLES_REVIEW = (R_LEADER, R_SUPERVISOR, R_DIRECTOR)
ROLES_PLAN_ASSIGN = (R_LEADER, R_SUPERVISOR, R_DIRECTOR, R_ADMIN)
AREA_LEVELS = ('federal', 'region', 'zone', 'city', 'subcity', 'woreda')
_org_ready = False

ROLE_RANK = {R_USER: 0, R_LEADER: 1, R_SUPERVISOR: 2, R_DIRECTOR: 3, R_ADMIN: 9}
NEXT_ROLE = {R_USER: R_LEADER, R_LEADER: R_SUPERVISOR, R_SUPERVISOR: R_DIRECTOR}
PREV_ROLE = {R_LEADER: R_USER, R_SUPERVISOR: R_LEADER, R_DIRECTOR: R_SUPERVISOR}
LEVEL_ROLE = {'woreda': R_USER, 'subcity': R_LEADER, 'city': R_SUPERVISOR, 'zone': R_SUPERVISOR,
              'region': R_DIRECTOR, 'federal': R_DIRECTOR}
LEVEL_ORDER = {'woreda': 0, 'subcity': 1, 'city': 2, 'zone': 2, 'region': 3, 'federal': 4}

def may_manage(*ids):
    if current_user.role == R_ADMIN:
        return True
    return any(str(i) == str(current_user.id) for i in ids if i is not None and str(i) != '')

def ensure_org():
    global _org_ready
    if _org_ready:
        return
    for stmt in [
        "CREATE TABLE IF NOT EXISTS office_types(id SERIAL PRIMARY KEY, name_en TEXT NOT NULL, name_om TEXT NOT NULL DEFAULT '')",
        "CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY, value TEXT)",
        "CREATE TABLE IF NOT EXISTS areas(id SERIAL PRIMARY KEY, name TEXT NOT NULL, level TEXT NOT NULL CHECK(level IN('federal','region','zone','city','subcity','woreda')), parent_id INT REFERENCES areas(id))",
        "ALTER TABLE areas DROP CONSTRAINT IF EXISTS areas_level_check",
        "ALTER TABLE areas ADD CONSTRAINT areas_level_check CHECK(level IN('federal','region','zone','city','subcity','woreda'))",
        "CREATE TABLE IF NOT EXISTS offices(id SERIAL PRIMARY KEY, name TEXT NOT NULL, area_id INT NOT NULL REFERENCES areas(id), office_type_id INT REFERENCES office_types(id), kind TEXT NOT NULL DEFAULT 'regular' CHECK(kind IN('regular','administrative','mayor','president')))",
        "ALTER TABLE offices DROP CONSTRAINT IF EXISTS offices_kind_check",
        "ALTER TABLE offices ADD CONSTRAINT offices_kind_check CHECK(kind IN('regular','administrative','mayor','president'))",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS office_id INT REFERENCES offices(id)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS sex TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS age TEXT",
        "ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check",
        "UPDATE users SET role='user' WHERE role='officer'",
        "UPDATE users SET role='supervisor' WHERE role='manager'",
        "ALTER TABLE users ADD CONSTRAINT users_role_check CHECK(role IN('user','leader','supervisor','director','admin'))",
        "ALTER TABLE daily_performances DROP CONSTRAINT IF EXISTS daily_performances_status_check",
        "ALTER TABLE daily_performances ADD CONSTRAINT daily_performances_status_check CHECK(status IN('pending','approved','rejected','draft'))",
        "CREATE TABLE IF NOT EXISTS dispatches(id SERIAL PRIMARY KEY, entity TEXT NOT NULL CHECK(entity IN('plan','performance')), entity_id INT NOT NULL, from_office_id INT NOT NULL REFERENCES offices(id), to_office_id INT NOT NULL REFERENCES offices(id), sent_by INT REFERENCES users(id), status TEXT NOT NULL DEFAULT 'in_transit' CHECK(status IN('in_transit','approved','rejected')), decided_by INT REFERENCES users(id), comment TEXT, sent_at TIMESTAMPTZ DEFAULT now(), decided_at TIMESTAMPTZ)",
        "CREATE INDEX IF NOT EXISTS dispatches_to_office ON dispatches(to_office_id, status)",
        "CREATE INDEX IF NOT EXISTS dispatches_entity ON dispatches(entity, entity_id, id)",
        "CREATE TABLE IF NOT EXISTS role_dispatches(id SERIAL PRIMARY KEY, entity TEXT NOT NULL CHECK(entity IN('plan','performance')), entity_id INT NOT NULL, from_user_id INT NOT NULL REFERENCES users(id), to_user_id INT NOT NULL REFERENCES users(id), from_role TEXT NOT NULL, to_role TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN('pending','accepted','replied')), comment TEXT, sent_at TIMESTAMPTZ DEFAULT now(), decided_at TIMESTAMPTZ)",
        "CREATE INDEX IF NOT EXISTS role_dispatches_to ON role_dispatches(to_user_id, status)",
        "CREATE INDEX IF NOT EXISTS role_dispatches_entity ON role_dispatches(entity, entity_id, id)",
        "CREATE TABLE IF NOT EXISTS scores(id SERIAL PRIMARY KEY, entity TEXT NOT NULL CHECK(entity IN('plan','performance')), entity_id INT NOT NULL, score INT NOT NULL CHECK(score BETWEEN 1 AND 5), comment TEXT, scored_by INT REFERENCES users(id), decided_at TIMESTAMPTZ DEFAULT now(), UNIQUE(entity,entity_id,scored_by))",
    ]:
        try:
            q(stmt, w=True)
        except Exception:
            try:
                db().rollback()
            except Exception:
                pass
    try:
        seed_org()
    except Exception:
        db().rollback()
    try:
        seed_area_v2()
    except Exception:
        db().rollback()
    try:
        seed_parents_v3()
    except Exception:
        db().rollback()
    try:
        seed_parents_v4()
    except Exception:
        db().rollback()
    try:
        seed_parents_v5()
    except Exception:
        db().rollback()
    try:
        seed_offices()
    except Exception:
        db().rollback()
    try:
        r = q("SELECT to_regclass('public.dispatches') AS t", one=True)
        _org_ready = bool(r and r['t'])
    except Exception:
        db().rollback()

@app.before_request
def org_before_request():
    ensure_org()

def office_row(i):
    return q("SELECT o.*,a.level,a.parent_id FROM offices o JOIN areas a ON a.id=o.area_id WHERE o.id=%s", (i,), one=True)

LEVEL_LABEL = {'woreda': 'Woreda', 'subcity': 'Sub-city', 'city': 'City', 'zone': 'Zone', 'region': 'Region',
               'federal': 'Federal'}
NEXT_LEVEL = {'woreda': 'subcity', 'subcity': 'city', 'city': 'region', 'zone': 'region',
              'region': 'federal', 'federal': 'region'}

def president_office(area_id):
    return q("SELECT * FROM offices WHERE area_id=%s AND kind='president' LIMIT 1", (area_id,), one=True)

def admin_office(area_id):
    return q("""SELECT * FROM offices WHERE area_id=%s AND kind IN ('administrative','mayor')
        ORDER BY CASE kind WHEN 'administrative' THEN 0 ELSE 1 END LIMIT 1""", (area_id,), one=True)

def sector_office(area_id, type_id):
    return q("""SELECT * FROM offices WHERE area_id=%s AND kind='regular'
        AND office_type_id IS NOT DISTINCT FROM %s LIMIT 1""", (area_id, type_id), one=True)

def same_office(area_id, name):
    return q("SELECT * FROM offices WHERE area_id=%s AND name=%s ORDER BY id LIMIT 1", (area_id, name), one=True)

def next_office(o):
    if not o or o['kind'] == 'president':
        return None
    level, parent = o['level'], o['parent_id']
    if level == 'region':
        return president_office(parent) or same_office(parent, o['name']) or admin_office(parent) or president_office(o['area_id'])
    if o['kind'] in ('administrative', 'mayor'):
        return admin_office(parent) if parent else None
    if not parent:
        return None
    return same_office(parent, o['name']) or sector_office(parent, o['office_type_id']) or admin_office(parent)

def send_targets(o):
    if not o or o['kind'] == 'president':
        return []
    kind, level, parent = o['kind'], o['level'], o['parent_id']
    parent_row = q("SELECT level FROM areas WHERE id=%s", (parent,), one=True) if parent else None
    parent_level = parent_row['level'] if parent_row else NEXT_LEVEL.get(level, '')
    out, seen = [], set()
    def add(row, reason):
        if not row or row['id'] in seen:
            return
        d = dict(row); d['reason'] = reason
        out.append(d); seen.add(row['id'])
    if kind in ('administrative', 'mayor'):
        if level == 'region':
            add(president_office(parent) or same_office(parent, o['name']) or admin_office(parent) or president_office(o['area_id']),
                "President's office" if parent_level == 'federal' else LEVEL_LABEL.get(parent_level, 'Next') + ' office')
        elif parent:
            add(admin_office(parent), LEVEL_LABEL.get(parent_level, 'Next') + ' administrative office')
        return out
    add(admin_office(o['area_id']), LEVEL_LABEL.get(level, level) + ' administrative office')
    if level == 'region':
        add(president_office(parent) or same_office(parent, o['name']) or admin_office(parent) or president_office(o['area_id']),
            "President's office" if parent_level == 'federal' else LEVEL_LABEL.get(parent_level, 'Next') + ' office')
    elif parent and parent_level:
        nxt = parent_level
        add(same_office(parent, o['name']) or sector_office(parent, o['office_type_id']), LEVEL_LABEL.get(nxt, nxt) + ' ' + o['name'])
        add(admin_office(parent), LEVEL_LABEL[nxt] + ' administrative office')
    return out

def send_dispatch(entity, entity_id, from_id, sent_by, to_id=None):
    targets = send_targets(office_row(from_id))
    if to_id is not None:
        allowed = {t['id'] for t in targets}
        try:
            to_id = int(to_id)
        except (TypeError, ValueError):
            return None
        target = q("SELECT * FROM offices WHERE id=%s", (to_id,), one=True) if to_id in allowed else None
    else:
        target = next_office(office_row(from_id))
    if not target:
        return None
    dup = q("SELECT id FROM dispatches WHERE entity=%s AND entity_id=%s AND from_office_id=%s AND to_office_id=%s AND status='in_transit'",
            (entity, entity_id, from_id, target['id']), one=True)
    if dup:
        return dup['id']
    r = q("INSERT INTO dispatches(entity,entity_id,from_office_id,to_office_id,sent_by) VALUES(%s,%s,%s,%s,%s) RETURNING id",
          (entity, entity_id, from_id, target['id'], sent_by), one=True, w=True)
    return r['id']

def send_dispatch_all(entity, entity_id, from_id, sent_by):
    ids = []
    for t in send_targets(office_row(from_id)):
        did = send_dispatch(entity, entity_id, from_id, sent_by, t['id'])
        if did:
            ids.append(did)
    return ids

def send_submission(entity, entity_id, user, office_entity_id=None):
    def uv(name):
        key = 'office_id' if name == 'office' else name
        try:
            return user[key]
        except (TypeError, KeyError, IndexError):
            return getattr(user, name)
    nxt = NEXT_ROLE.get(uv('role'))
    recipients = []
    if nxt:
        if uv('office'):
            target = next_office(office_row(uv('office')))
            if target:
                recipients = q("""SELECT id FROM users WHERE role=%s AND office_id=%s
                    AND active AND approval_status='approved' ORDER BY id""", (nxt, target['id']))
        if not recipients:
            recipients = q("""SELECT id FROM users WHERE role=%s
                AND active AND approval_status='approved' ORDER BY id""", (nxt,))
        for r in recipients:
            dup = q("""SELECT id FROM role_dispatches WHERE entity=%s AND entity_id=%s
                AND from_user_id=%s AND to_user_id=%s AND status='pending'""",
                (entity, entity_id, uv('id'), r['id']), one=True)
            if dup:
                continue
            q("""INSERT INTO role_dispatches(entity,entity_id,from_user_id,to_user_id,from_role,to_role)
                 VALUES(%s,%s,%s,%s,%s,%s)""",
              (entity, entity_id, uv('id'), r['id'], uv('role'), nxt), w=True)
    if nxt and uv('office'):
        send_dispatch(entity, office_entity_id or entity_id, uv('office'), uv('id'))

def ensure_tables():
    ensure_org()
    try:
        q("""CREATE TABLE IF NOT EXISTS period_targets(
                id SERIAL PRIMARY KEY,
                activity_id INT NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
                period_type TEXT NOT NULL CHECK(period_type IN('monthly','quarterly','weekly','daily')),
                period_start DATE NOT NULL,
                target NUMERIC NOT NULL CHECK(target>=0),
                created_by INT REFERENCES users(id),
                UNIQUE(activity_id,period_type,period_start))""", w=True)
    except Exception:
        pass
    try:
        q("ALTER TABLE activities ADD COLUMN IF NOT EXISTS past_year_performance NUMERIC NOT NULL DEFAULT 0", w=True)
    except Exception:
        pass
    try:
        q("ALTER TABLE daily_performances ADD COLUMN IF NOT EXISTS is_draft BOOLEAN NOT NULL DEFAULT FALSE", w=True)
    except Exception:
        pass
    try:
        q("ALTER TABLE period_targets ADD COLUMN IF NOT EXISTS achieved NUMERIC NOT NULL DEFAULT 0", w=True)
    except Exception:
        pass
    for stmt in [
        "ALTER TABLE period_targets ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'draft'",
        "ALTER TABLE period_targets DROP CONSTRAINT IF EXISTS period_targets_status_check",
        "ALTER TABLE period_targets ADD CONSTRAINT period_targets_status_check CHECK(status IN('draft','pending','approved','rejected'))",
        "ALTER TABLE period_targets ADD COLUMN IF NOT EXISTS submitted_by INT REFERENCES users(id)"
    ]:
        try:
            q(stmt, w=True)
        except Exception:
            try:
                db().rollback()
            except Exception:
                pass
    for stmt in [
        "ALTER TABLE annual_plans ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'draft'",
        "ALTER TABLE activities ADD COLUMN IF NOT EXISTS weight NUMERIC NOT NULL DEFAULT 0",
        "ALTER TABLE activities ADD COLUMN IF NOT EXISTS unit TEXT DEFAULT 'count'",
    ]:
        try:
            q(stmt, w=True)
        except Exception:
            pass

class U(UserMixin):
    def __init__(s, r): s.id, s.name, s.role, s.dept, s.office = r['id'], r['full_name'], r['role'], r['department_id'], r.get('office_id')
@lm.user_loader
def load(i):
    r = q("SELECT * FROM users WHERE id=%s AND active AND approval_status='approved'", (i,), one=True)
    if r:
        if r['role'] == 'officer': r['role'] = R_USER
        elif r['role'] == 'manager': r['role'] = R_SUPERVISOR
    return U(r) if r else None
def roles(*rs):
    def d(f):
        @wraps(f)
        @login_required
        def w(*a, **k):
            if current_user.role not in rs: abort(403)
            return f(*a, **k)
        return w
    return d
@app.context_processor
def ctx():
    def can_manage(*ids):
        return current_user.is_authenticated and may_manage(*ids)
    return dict(t=T[session.get('lang', 'en')], lang=session.get('lang', 'en'), can_manage=can_manage)
@app.route('/lang/<l>')
def lang(l):
    if l in T: session['lang'] = l
    return redirect(request.referrer or url_for('index'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    err = None
    if request.method == 'POST':
        f = request.form
        photo = request.files.get('profile_photo')
        fields = ('full_name', 'email', 'password', 'confirm_password', 'country', 'region',
                  'sex', 'age', 'job_type', 'office_id', 'phone_number', 'fan_number')
        if any(not f.get(key, '').strip() for key in fields):
            err = 'Complete all required fields.'
        elif f['password'] != f['confirm_password']:
            err = 'Passwords do not match.'
        elif len(f['password']) < 8:
            err = 'Password must be at least 8 characters.'
        elif not photo or not photo.filename:
            err = 'A profile photo is required.'
        elif os.path.splitext(photo.filename)[1].lower() not in ('.jpg', '.jpeg', '.png', '.webp'):
            err = 'Profile photo must be JPG, PNG, or WEBP.'
        else:
            email = f['email'].strip().lower()
            fan = f['fan_number'].strip()
            exists = q("SELECT id FROM users WHERE email=%s OR fan_number=%s", (email, fan), one=True)
            region = q("SELECT * FROM areas WHERE id=%s AND level='region'", (f['region'],), one=True)
            child = q("SELECT * FROM areas WHERE id=%s AND parent_id=%s AND level IN('city','zone')",
                      (f.get('area_2'), region['id']), one=True) if region and f.get('area_2') else None
            subcity = q("SELECT * FROM areas WHERE id=%s AND parent_id=%s AND level='subcity'",
                        (f.get('subcity'), child['id']), one=True) if child and child['level'] == 'city' and f.get('subcity') else None
            woreda = q("SELECT * FROM areas WHERE id=%s AND level='woreda'", (f.get('woreda'),), one=True) if f.get('woreda') else None
            job = f['job_type'].strip()
            if job == 'Other':
                job = (f.get('job_type_other') or '').strip()
            age = f['age'].strip()
            if age == 'Specify':
                age = (f.get('age_other') or '').strip()
            office = q("SELECT * FROM offices WHERE id=%s", (f['office_id'],), one=True)
            area_id = woreda['id'] if woreda else (subcity['id'] if subcity else (child['id'] if child else region['id'] if region else None))
            if exists:
                err = 'That email or FAN number is already registered.'
            elif not region:
                err = 'Select a valid region.'
            elif f.get('area_2') and not child:
                err = 'Select a valid city or zone.'
            elif child and child['level'] == 'city' and f.get('subcity') and not subcity:
                err = 'Select a valid sub-city.'
            elif woreda and woreda['parent_id'] != (subcity['id'] if subcity else (child['id'] if child else None)):
                err = 'Select a valid woreda.'
            elif child and child['level'] == 'zone' and not woreda:
                err = 'Select a woreda for the zone.'
            elif not job:
                err = 'Select or enter the job position.'
            elif not age:
                err = 'Select or enter your age.'
            elif not office or office['area_id'] != area_id:
                err = 'Select an office for the selected area.'
            else:
                os.makedirs(UP, exist_ok=True)
                photo_name = f"profile_{uuid.uuid4().hex}{os.path.splitext(photo.filename)[1].lower()}"
                photo.save(os.path.join(UP, photo_name))
                q("""INSERT INTO users(full_name,email,password_hash,role,active,country,state,city_county,
                     district,sex,age,job_type,office_id,office_working,phone_number,profile_photo,fan_number,approval_status)
                     VALUES(%s,%s,%s,%s,FALSE,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending')""",
                  (f['full_name'].strip(), email, generate_password_hash(f['password']), R_USER,
                   f['country'].strip(), region['name'], child['name'] if child else '',
                   woreda['name'] if woreda else (subcity['name'] if subcity else ''),
                   f['sex'].strip(), age, job, office['id'], office['name'],
                   f['phone_number'].strip(), photo_name, fan), w=True)
                return render_template('register.html', submitted=True)
    return render_template('register.html', err=err, submitted=False,
        areas_json=q("SELECT id,name,level,parent_id FROM areas ORDER BY level,name"),
        offices_json=q("SELECT o.id,o.name,o.area_id,a.name area_name,a.level FROM offices o JOIN areas a ON a.id=o.area_id ORDER BY o.name"),
        regions=q("SELECT id,name FROM areas WHERE level='region' ORDER BY name"))

@app.route('/uploads/<path:name>')
@login_required
def uploaded_file(name):
    return send_from_directory(UP, name)

@app.route('/login', methods=['GET', 'POST'])
def login():
    err = False
    if request.method == 'POST':
        r = q("SELECT * FROM users WHERE email=%s AND active AND approval_status='approved'", (request.form['email'].lower(),), one=True)
        if r and check_password_hash(r['password_hash'], request.form['password']):
            login_user(U(r)); audit('login'); return redirect(url_for('dashboard'))
        err = True
    return render_template('login.html', err=err)
@app.route('/logout')
def logout(): logout_user(); return redirect(url_for('index'))

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/about')
def about():
    return render_template('about.html')

@app.route('/services')
def services():
    return render_template('services.html')

@app.route('/vision-mission')
def vision_mission():
    return render_template('vision_mission.html')

def ai_answer(question):
    qn = (question or '').strip()
    q = qn.lower()
    if not q:
        return 'Please ask a question about 2PMSG.'
    rules = [
        (['register', 'account', 'sign up', 'signup'], 'To register, open Create an account, complete required profile details, and submit. An administrator must approve your account before you can sign in.'),
        (['login', 'sign in', 'password'], 'Use the Sign in page with your approved email and password. If you cannot sign in, confirm your account is approved and active.'),
        (['plan', 'planning', 'annual', 'target', 'activity'], 'Planning in 2PMSG lets users create annual plans, activities, targets, units, weights, and assignments. Plans can be submitted for review and approval.'),
        (['performance', 'daily', 'weekly', 'monthly', 'quarterly', 'actual'], 'Performance tracking records actual results against planned targets by period. Users can submit evidence and progress for review.'),
        (['approve', 'approval', 'review', 'supervisor', 'director', 'leader'], 'Workflow moves work through roles: user, team leader, supervisor, and director. Authorized reviewers approve, reject, comment, or forward items.'),
        (['dispatch', 'inbox', 'office', 'send'], 'Dispatch & Inbox routes plans/performance between offices. It keeps routing history and supports administrative forwarding.'),
        (['report', 'analytics', 'export', 'pdf', 'excel', 'dashboard'], 'Reports & Analytics provide dashboards and periodic summaries. Authorized users can export performance data to Excel or PDF.'),
        (['vision', 'mission', 'value'], 'Vision: transparent, accountable, result-oriented government performance management. Mission: enable effective planning, execution, measurement, and evidence-based decisions. Core values: accountability, transparency, integrity, service, collaboration, innovation.'),
        (['service', 'feature', 'what can'], '2PMSG services include planning management, performance tracking, approval workflow, dispatch/inbox, reports/analytics, exports, and admin/audit controls.'),
        (['admin', 'user management', 'organization'], 'Admins manage user accounts, approvals, roles, offices, organization structure, and system settings.'),
        (['2pmsg', 'system', 'about'], '2PMSG is a Government Planning and Performance Management System for planning, executing, monitoring, and evaluating institutional performance with accountability and transparency.'),
    ]
    for keys, ans in rules:
        if any(k in q for k in keys):
            return ans
    return 'I can answer questions about 2PMSG: registration, planning, performance, approvals/workflow, dispatch, reports, vision/mission, and administration. Please ask a specific question.'

@app.route('/api/ai-assistant', methods=['POST'])
def ai_assistant():
    data = request.get_json(silent=True) or {}
    question = data.get('question') or request.form.get('question') or ''
    answer = ai_answer(question)
    return jsonify(answer=answer)

@app.route('/dashboard')
@login_required
def dashboard():
    own_only = current_user.role in ROLES_EDIT
    kpi = q("""SELECT r.* FROM annual_performances r JOIN activities a ON a.id=r.activity_id
        WHERE r.year=EXTRACT(year FROM now())::int
          AND (a.assigned_to=%s OR a.created_by=%s OR %s=FALSE)""",
        (current_user.id, current_user.id, own_only))
    pend = q("""SELECT COUNT(*) n FROM daily_performances d JOIN activities a ON a.id=d.activity_id
        WHERE d.status='pending'
          AND (a.assigned_to=%s OR a.created_by=%s OR d.submitted_by=%s OR %s=FALSE)""",
        (current_user.id, current_user.id, current_user.id, own_only), one=True)['n']
    return render_template('dashboard.html', kpi=kpi, pend=pend)
@app.route('/api/monthly')
@login_required
def api_monthly():
    own_only = current_user.role in ROLES_EDIT
    rows = q("""SELECT m.month, SUM(m.total) s FROM monthly_performances m
        JOIN activities a ON a.id=m.activity_id
        WHERE m.year=EXTRACT(year FROM now())::int
          AND (a.assigned_to=%s OR a.created_by=%s OR %s=FALSE)
        GROUP BY m.month ORDER BY m.month""", (current_user.id, current_user.id, own_only))
    return jsonify(labels=[r['month'] for r in rows], data=[float(r['s']) for r in rows])

@app.route('/api/dashboard')
@login_required
def api_dashboard():
    own_only = current_user.role in ROLES_EDIT
    year = date.today().year
    rows = q("""SELECT EXTRACT(month FROM pt.period_start)::int AS month,
            SUM(pt.target) AS planned, SUM(COALESCE(pt.achieved,0)) AS achieved
        FROM period_targets pt JOIN activities a ON a.id=pt.activity_id
        WHERE pt.period_type='monthly' AND EXTRACT(year FROM pt.period_start)=%s
          AND (a.assigned_to=%s OR a.created_by=%s OR %s=FALSE)
        GROUP BY month ORDER BY month""", (year, current_user.id, current_user.id, own_only))
    planned_map = {r['month']: float(r['planned'] or 0) for r in rows}
    achieved_map = {r['month']: float(r['achieved'] or 0) for r in rows}
    activities = q("""SELECT a.title, a.annual_target AS planned, COALESCE(SUM(pt.achieved),0) AS achieved
        FROM activities a JOIN annual_plans p ON p.id=a.plan_id
        LEFT JOIN period_targets pt ON pt.activity_id=a.id AND pt.period_type='monthly'
            AND EXTRACT(year FROM pt.period_start)=%s
        WHERE (p.year=%s OR EXISTS (SELECT 1 FROM period_targets pt2
                WHERE pt2.activity_id=a.id AND pt2.period_type='monthly' AND EXTRACT(year FROM pt2.period_start)=%s))
          AND (a.assigned_to=%s OR a.created_by=%s OR %s=FALSE)
        GROUP BY a.id,a.title,a.annual_target ORDER BY achieved DESC,a.annual_target DESC,a.title LIMIT 8""",
        (year, year, year, current_user.id, current_user.id, own_only))
    return jsonify(
        labels=[date(year, m, 1).strftime('%b') for m in range(1, 13)],
        planned=[planned_map.get(m, 0) for m in range(1, 13)],
        achieved=[achieved_map.get(m, 0) for m in range(1, 13)],
        activities=[dict(label=r['title'], planned=float(r['planned'] or 0), achieved=float(r['achieved'] or 0)) for r in activities])

@app.route('/api/document/<entity>/<int:entity_id>')
@login_required
def api_document(entity, entity_id):
    if entity not in ('plan', 'performance'):
        abort(400)
    own_only = current_user.role in ROLES_EDIT
    scope = (current_user.id, current_user.id, own_only)
    def pack(row):
        out = {}
        for key, value in row.items():
            if isinstance(value, Decimal):
                out[key] = float(value)
            elif isinstance(value, (date, datetime)):
                out[key] = value.isoformat()
            else:
                out[key] = value
        return out
    if entity == 'plan':
        plan = q("SELECT id,year,title,status FROM annual_plans WHERE id=%s", (entity_id,), one=True)
        if not plan:
            abort(404)
        title = f"{plan['year']} · {plan['title']} ({plan['status']})"
        rows = q("""SELECT a.id,a.title,a.unit,a.annual_target,a.weight,u.full_name assigned_to,
            p.status plan_status,
            COALESCE(NULLIF(a.past_year_performance,0), (SELECT SUM(d.quantity) FROM daily_performances d
                WHERE d.activity_id=a.id AND d.status='approved' AND EXTRACT(year FROM d.perf_date)=p.year-1),0) AS past_year_performance,
            CASE WHEN EXISTS (SELECT 1 FROM role_dispatches rd WHERE rd.entity='plan' AND rd.entity_id=p.id AND rd.status='accepted')
                 OR EXISTS (SELECT 1 FROM dispatches dp WHERE dp.entity='plan' AND dp.entity_id=p.id AND dp.status='approved')
                 THEN 'accepted' ELSE p.status END AS accepted_status
            FROM activities a JOIN annual_plans p ON p.id=a.plan_id
            LEFT JOIN users u ON u.id=a.assigned_to
            WHERE p.id=%s AND (p.status='approved'
                OR EXISTS (SELECT 1 FROM role_dispatches rd WHERE rd.entity='plan' AND rd.entity_id=p.id AND rd.status='accepted')
                OR EXISTS (SELECT 1 FROM dispatches dp WHERE dp.entity='plan' AND dp.entity_id=p.id AND dp.status='approved'))
              AND (a.assigned_to=%s OR a.created_by=%s OR %s=FALSE)
            ORDER BY a.id""", (entity_id,) + scope)
    else:
        act = q("""SELECT a.id,a.title,p.year,a.annual_target,a.unit,a.weight FROM activities a
            JOIN annual_plans p ON p.id=a.plan_id WHERE a.id=%s""", (entity_id,), one=True)
        if not act:
            abort(404)
        title = f"{act['year']} · {act['title']}"
        rows = q("""SELECT d.id,d.perf_date,d.quantity,d.notes,d.status,a.title,a.unit,a.weight,a.annual_target,
            u.full_name assigned_to,
            COALESCE(NULLIF(a.past_year_performance,0), (SELECT SUM(d2.quantity) FROM daily_performances d2
                WHERE d2.activity_id=a.id AND d2.status='approved' AND EXTRACT(year FROM d2.perf_date)=p.year-1),0) AS past_year_performance
            FROM daily_performances d JOIN activities a ON a.id=d.activity_id JOIN annual_plans p ON p.id=a.plan_id
            LEFT JOIN users u ON u.id=a.assigned_to
            WHERE a.id=%s AND d.status='approved'
              AND (a.assigned_to=%s OR a.created_by=%s OR %s=FALSE)
            ORDER BY d.perf_date,d.id""", (entity_id,) + scope)
    return jsonify(title=title, rows=[pack(r) for r in rows])

@app.route('/planning', methods=['GET', 'POST'])
@login_required
def planning():
    ensure_tables()
    f = request.form
    if request.method == 'POST':
        if f['do'] == 'plan' and current_user.role in ROLES_PLAN_EDIT:
            q("INSERT INTO annual_plans(year,title,department_id,created_by) VALUES(%s,%s,%s,%s)", (f['year'], f['title'], current_user.dept, current_user.id), w=True)
        elif f['do'] == 'plan_edit' and current_user.role in ROLES_PLAN_EDIT:
            p = q("SELECT * FROM annual_plans WHERE id=%s", (f.get('id'),), one=True)
            if not p or p['status'] not in ('draft', 'rejected') or not may_manage(p['created_by']) or not f.get('year') or not f.get('title'):
                abort(403)
            q("UPDATE annual_plans SET year=%s,title=%s WHERE id=%s", (f['year'], f['title'], p['id']), w=True)
        elif f['do'] == 'plan_delete' and current_user.role in ROLES_PLAN_EDIT:
            p = q("SELECT * FROM annual_plans WHERE id=%s", (f.get('id'),), one=True)
            if not p or p['status'] not in ('draft', 'rejected') or not may_manage(p['created_by']):
                abort(403)
            q("DELETE FROM annual_plans WHERE id=%s", (p['id'],), w=True)
        elif f['do'] == 'activity' and current_user.role in ROLES_PLAN_EDIT:
            plan = q("SELECT id,created_by,status FROM annual_plans WHERE id=%s", (f['plan_id'],), one=True)
            assignee = f.get('assigned_to') if current_user.role in ROLES_PLAN_ASSIGN and f.get('assigned_to') else current_user.id
            if not plan or plan['status'] == 'approved' or not may_manage(plan['created_by']) or not may_manage(assignee):
                abort(403)
            q("INSERT INTO activities(plan_id,title,unit,annual_target,weight,past_year_performance,assigned_to,created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
               (f['plan_id'], f['title'], f.get('unit', 'count'), f['target'], f.get('weight') or 0, f.get('past_year_performance') or 0,
                assignee, current_user.id), w=True)
        elif f['do'] in ('activity_edit', 'activity_delete') and current_user.role in ROLES_PLAN_EDIT:
            a = q("SELECT a.*,p.status plan_status FROM activities a JOIN annual_plans p ON p.id=a.plan_id WHERE a.id=%s", (f.get('id'),), one=True)
            if not a or a['plan_status'] not in ('draft', 'rejected') or not may_manage(a['assigned_to'], a['created_by']):
                abort(403)
            if f['do'] == 'activity_delete':
                q("DELETE FROM activities WHERE id=%s", (a['id'],), w=True)
            else:
                if not f.get('title') or not f.get('target'):
                    abort(400)
                assigned = f.get('assigned_to') if current_user.role in ROLES_PLAN_ASSIGN and f.get('assigned_to') else a['assigned_to']
                if not may_manage(assigned):
                    abort(403)
                q("""UPDATE activities SET title=%s,unit=%s,annual_target=%s,weight=%s,past_year_performance=%s,assigned_to=%s
                     WHERE id=%s""",
                  (f['title'], f.get('unit', a['unit']), f['target'], f.get('weight') or 0,
                   f.get('past_year_performance') or 0, assigned, a['id']), w=True)
        elif f['do'] == 'decide' and current_user.role in ROLES_PLAN_APPROVE:
            if f['decision'] not in ('approved', 'rejected'):
                abort(400)
            q("UPDATE annual_plans SET status=%s WHERE id=%s AND status='submitted'", (f['decision'], f['id']), w=True)
            q("INSERT INTO approvals(entity,entity_id,decision,decided_by) VALUES('plan',%s,%s,%s)", (f['id'], f['decision'], current_user.id), w=True)
        elif f['do'] == 'submit' and current_user.role in ROLES_PLAN_EDIT:
            plan = q("SELECT id,status,created_by FROM annual_plans WHERE id=%s", (f.get('id'),), one=True)
            if not plan or plan['status'] not in ('draft', 'rejected') or not may_manage(plan['created_by']):
                abort(403)
            q("UPDATE annual_plans SET status='submitted' WHERE id=%s", (plan['id'],), w=True)
        elif f['do'] == 'period_target' and current_user.role in ROLES_PLAN_EDIT:
            period_type = f.get('period_type')
            try:
                activity_id = int(f['activity_id'])
                target = Decimal(f['target'])
                if not target.is_finite() or target < 0:
                    abort(400)
                if period_type == 'monthly':
                    year, month = int(f['year']), int(f['month'])
                    period_start = date(year, month, 1)
                elif period_type == 'quarterly':
                    year, quarter = int(f['year']), int(f['quarter'])
                    if quarter not in (1, 2, 3, 4):
                        abort(400)
                    period_start = date(year, 1 + (quarter - 1) * 3, 1)
                elif period_type in ('weekly', 'daily'):
                    period_start = datetime.strptime(f['period_start'], '%Y-%m-%d').date()
                    if period_type == 'weekly':
                        period_start -= timedelta(days=period_start.weekday())
                else:
                    abort(400)
            except (KeyError, ValueError, InvalidOperation):
                abort(400)
            activity = q("SELECT id,assigned_to,created_by FROM activities WHERE id=%s", (activity_id,), one=True)
            if not activity or not may_manage(activity['assigned_to'], activity['created_by']):
                abort(403)
            q("""INSERT INTO period_targets(activity_id,period_type,period_start,target,created_by)
                 VALUES(%s,%s,%s,%s,%s)
                 ON CONFLICT(activity_id,period_type,period_start)
                 DO UPDATE SET target=EXCLUDED.target,created_by=EXCLUDED.created_by""",
               (activity_id, period_type, period_start, target, current_user.id), w=True)
        elif f['do'] == 'period_target_delete' and current_user.role in ROLES_PLAN_EDIT:
            pt = q("SELECT pt.*,a.assigned_to,a.created_by AS activity_created_by FROM period_targets pt JOIN activities a ON a.id=pt.activity_id WHERE pt.id=%s", (f.get('id'),), one=True)
            if not pt or not may_manage(pt['assigned_to'], pt['activity_created_by']):
                abort(403)
            q("DELETE FROM period_targets WHERE id=%s", (pt['id'],), w=True)
        audit('planning', f['do']); return redirect(url_for('planning', period=f.get('view', 'annual')))
    period = request.args.get('period', 'annual')
    if period not in ('annual', 'monthly', 'quarterly', 'weekly', 'daily'):
        period = 'annual'
    own_only = current_user.role in ROLES_EDIT
    return render_template('planning.html', plans=q("""SELECT * FROM annual_plans
        WHERE (%s=FALSE OR created_by=%s OR EXISTS
            (SELECT 1 FROM activities a WHERE a.plan_id=annual_plans.id AND a.assigned_to=%s))
        ORDER BY year DESC,id DESC""", (own_only, current_user.id, current_user.id)),
        acts=q("""SELECT a.*,u.full_name who,
            COALESCE(NULLIF(a.past_year_performance,0), (SELECT SUM(d.quantity) FROM daily_performances d
                WHERE d.activity_id=a.id AND d.status='approved'
                AND EXTRACT(year FROM d.perf_date)=p.year-1), 0) AS past_year_performance
            FROM activities a JOIN annual_plans p ON p.id=a.plan_id
            LEFT JOIN users u ON u.id=a.assigned_to
            WHERE (%s=FALSE OR a.assigned_to=%s OR a.created_by=%s) ORDER BY a.id""",
            (own_only, current_user.id, current_user.id)),
        staff=q("SELECT id,full_name FROM users WHERE role='user' AND active"),
        target_acts=q("""SELECT a.id,a.title,a.unit,a.annual_target FROM activities a
            WHERE (%s=FALSE OR a.assigned_to=%s OR a.created_by=%s)
            ORDER BY a.title""", (own_only, current_user.id, current_user.id)),
        period_targets=q("""SELECT pt.*,a.title,a.unit,a.annual_target,a.weight,u.full_name AS assigned_to,
            a.assigned_to AS assigned_to_id,a.created_by AS created_by_id,
            COALESCE((SELECT SUM(d.quantity) FROM daily_performances d
                WHERE d.activity_id=a.id AND d.status='approved'
                AND EXTRACT(year FROM d.perf_date)=EXTRACT(year FROM pt.period_start)::int-1),0) AS past_year_performance
            FROM period_targets pt JOIN activities a ON a.id=pt.activity_id
            LEFT JOIN users u ON u.id=a.assigned_to
            WHERE (%s=FALSE OR a.assigned_to=%s OR a.created_by=%s)
            ORDER BY pt.period_start DESC,a.title""", (own_only, current_user.id, current_user.id)),
        period=period, current_year=date.today().year)

@app.route('/performance', methods=['GET', 'POST'])
@roles(*ROLES_EDIT)
def performance():
    ensure_tables()
    if request.method == 'POST':
        f = request.form
        do = f.get('do')
        if do not in ('perf_save', 'perf_submit', 'perf_delete'):
            abort(400)
        view = f.get('view', 'daily')
        if view not in ('monthly', 'quarterly', 'weekly', 'daily'):
            abort(400)
        pid = f.get('id')
        row = q("""SELECT pt.*,a.assigned_to,a.created_by FROM period_targets pt
            JOIN activities a ON a.id=pt.activity_id WHERE pt.id=%s""",
            (pid,), one=True) if (pid or '').isdigit() else None
        if pid and not row:
            abort(404)
        if row:
            activity_id, period_start, target, achieved = row['activity_id'], row['period_start'], row['target'], row['achieved']
        else:
            try:
                activity_id = int(f['activity_id'])
                target = Decimal(f['target'])
                period_start = datetime.strptime(f['period_start'], '%Y-%m-%d').date()
                if view == 'monthly' and period_start.day != 1:
                    abort(400)
                if view == 'quarterly' and (period_start.day != 1 or (period_start.month - 1) % 3):
                    abort(400)
                if view == 'weekly':
                    period_start -= timedelta(days=period_start.weekday())
                if not target.is_finite() or target < 0:
                    abort(400)
            except (KeyError, ValueError, InvalidOperation, TypeError):
                abort(400)
        if do == 'perf_save' or (do == 'perf_submit' and not row):
            try:
                achieved = Decimal(f['achieved'])
                if not achieved.is_finite() or achieved < 0:
                    abort(400)
            except (KeyError, ValueError, InvalidOperation, TypeError):
                abort(400)
        a = q("SELECT assigned_to,created_by FROM activities WHERE id=%s", (activity_id,), one=True)
        if not a or not may_manage(a['assigned_to'], a['created_by']):
            abort(403)
        if row and row['status'] not in ('draft', 'rejected'):
            abort(403)
        if do == 'perf_delete':
            q("DELETE FROM period_targets WHERE id=%s", (row['id'],), w=True)
            if view == 'daily':
                q("""DELETE FROM daily_performances WHERE activity_id=%s AND perf_date=%s
                     AND status IN ('draft','rejected','pending')""", (activity_id, period_start), w=True)
            audit('performance_delete', str(row['id']))
            return redirect(url_for('performance', period=view))
        status = 'draft' if do == 'perf_save' else 'pending'
        r = q("""INSERT INTO period_targets(activity_id,period_type,period_start,target,achieved,status,submitted_by,created_by)
                 VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
                 ON CONFLICT(activity_id,period_type,period_start)
                 DO UPDATE SET target=EXCLUDED.target,achieved=EXCLUDED.achieved,status=EXCLUDED.status,
                     submitted_by=EXCLUDED.submitted_by
                 RETURNING id""",
              (activity_id, view, period_start, target, achieved, status, current_user.id, current_user.id), one=True, w=True)
        if view == 'daily':
            dp = q("SELECT id,status FROM daily_performances WHERE activity_id=%s AND perf_date=%s",
                   (activity_id, period_start), one=True)
            if dp and dp['status'] in ('draft', 'rejected', 'pending'):
                q("UPDATE daily_performances SET quantity=%s,status=%s,submitted_by=%s WHERE id=%s",
                  (achieved, status, current_user.id, dp['id']), w=True)
            elif not dp:
                q("""INSERT INTO daily_performances(activity_id,perf_date,quantity,submitted_by,status,is_draft)
                     VALUES(%s,%s,%s,%s,%s,%s)""",
                  (activity_id, period_start, achieved, current_user.id, status, status == 'draft'), w=True)
        if do == 'perf_submit' and current_user.office:
            send_dispatch_all('performance', activity_id, current_user.office, current_user.id)
        audit('performance_save' if do == 'perf_save' else 'performance_submit', f"{r['id']}:{view}")
        return redirect(url_for('performance', period=view, edit=r['id'] if do == 'perf_save' else None))
    period = request.args.get('period', 'daily')
    if period not in ('annual', 'monthly', 'quarterly', 'weekly', 'daily'):
        period = 'daily'
    own_only = current_user.role in ROLES_EDIT
    scope = (current_user.id, current_user.id, own_only)
    period_rows = []
    if period != 'annual':
        period_rows = q("""SELECT pt.id,pt.activity_id,pt.period_type,pt.period_start,pt.target,pt.achieved,
            pt.status,pt.submitted_by,a.title,a.unit,a.weight,a.annual_target,
            a.assigned_to AS assigned_to_id,a.created_by AS created_by_id,u.full_name AS assigned_to,
            COALESCE(NULLIF(a.past_year_performance,0), (SELECT SUM(d.quantity) FROM daily_performances d
                WHERE d.activity_id=a.id AND d.status='approved'
                AND EXTRACT(year FROM d.perf_date)=EXTRACT(year FROM pt.period_start)::int-1),0) AS past_year_performance
            FROM period_targets pt JOIN activities a ON a.id=pt.activity_id
            LEFT JOIN users u ON u.id=a.assigned_to
            WHERE pt.period_type=%s AND (a.assigned_to=%s OR a.created_by=%s OR %s=FALSE)
            ORDER BY pt.period_start DESC,a.title LIMIT 500""",
            (period, current_user.id, current_user.id, own_only))
    return render_template('performance.html', period=period,
        annual=q("""SELECT a.id AS activity_id,a.title,p.year,a.annual_target,a.unit,a.weight,
            a.past_year_performance,COALESCE(SUM(pt.achieved),0) AS total,
            ROUND(100*COALESCE(SUM(pt.achieved),0)/NULLIF(a.annual_target,0),1) AS pct
            FROM activities a JOIN annual_plans p ON p.id=a.plan_id
            LEFT JOIN period_targets pt ON pt.activity_id=a.id AND pt.period_type='monthly'
                AND EXTRACT(year FROM pt.period_start)=p.year
            WHERE (a.assigned_to=%s OR a.created_by=%s OR %s=FALSE)
            GROUP BY a.id,a.title,p.year,a.annual_target,a.unit,a.weight,a.past_year_performance
            ORDER BY p.year DESC,a.title""", scope),
        period_rows=period_rows,
        editing=next((r for r in period_rows if str(r['id']) == (request.args.get('edit') or '')), None))

@app.route('/approvals', methods=['GET', 'POST'])
@roles(*ROLES_REVIEW)
def approvals():
    if request.method == 'POST':
        d = 'approved' if request.form['decision'] == 'approve' else 'rejected'
        q("UPDATE daily_performances SET status=%s WHERE id=%s", (d, request.form['id']), w=True)
        q("INSERT INTO approvals(entity,entity_id,decision,decided_by) VALUES('daily',%s,%s,%s)", (request.form['id'], d, current_user.id), w=True)
        audit('approval', f"{request.form['id']}:{d}"); return redirect(url_for('approvals'))
    return render_template('approvals.html', rows=q("SELECT d.*,a.title,u.full_name who FROM daily_performances d JOIN activities a ON a.id=d.activity_id JOIN users u ON u.id=d.submitted_by WHERE d.status='pending' ORDER BY perf_date"))

@app.route('/users', methods=['GET', 'POST'])
@roles('admin')
def users():
    if request.method == 'POST':
        f = request.form
        if f.get('action') == 'approval':
            decision = f.get('decision')
            role = f.get('role') or R_USER
            if decision not in ('approved', 'rejected'):
                abort(400)
            if role not in (R_USER, R_LEADER, R_SUPERVISOR, R_DIRECTOR):
                abort(400)
            q("UPDATE users SET approval_status=%s,active=%s,role=%s WHERE id=%s AND role!='admin'",
                (decision, decision == 'approved', role, f['user_id']), w=True)
            audit('registration_' + decision, f['user_id'])
            return redirect(url_for('users'))
        if f.get('action') == 'office':
            q("UPDATE users SET office_id=%s WHERE id=%s", (f.get('office') or None, f['user_id']), w=True)
            audit('user_office', f['user_id'])
            return redirect(url_for('users'))
        if f.get('action') == 'position':
            pos, other = f.get('position', ''), (f.get('position_other') or '').strip()
            if pos not in ('Expert', 'Leader', 'Other') or (pos == 'Other' and not other):
                abort(400)
            q("UPDATE users SET office_working=%s WHERE id=%s", (other if pos == 'Other' else pos, f['user_id']), w=True)
            audit('user_position', f['user_id'])
            return redirect(url_for('users'))
        if f.get('action') == 'edit':
            uid = f['user_id']
            role = f.get('role')
            if role not in ROLES_ALL:
                abort(400)
            email = f['email'].lower()
            if q("SELECT id FROM users WHERE email=%s AND id<>%s", (email, uid), one=True):
                abort(400)
            pos = (f.get('position') or '').strip()
            if pos == 'Other':
                pos = (f.get('position_other') or '').strip()
            if not pos:
                abort(400)
            status = f.get('approval_status') if f.get('approval_status') in ('pending', 'approved', 'rejected') else 'approved'
            sets = "full_name=%s,email=%s,role=%s,department_id=%s,office_id=%s,office_working=%s,active=%s,approval_status=%s"
            params = [f['name'], email, role, f.get('dept') or None, f.get('office') or None,
                      pos, bool(f.get('active')), status]
            if f.get('password'):
                sets += ",password_hash=%s"
                params.append(generate_password_hash(f['password']))
            params.append(uid)
            q(f"UPDATE users SET {sets} WHERE id=%s", params, w=True)
            audit('user_edit', uid)
            return redirect(url_for('users'))
        if f.get('action') == 'delete':
            uid = f['user_id']
            if str(uid) == str(current_user.id):
                abort(403)
            conn = db()
            with conn:
                with conn.cursor() as k:
                    for stmt, args in [
                        ("UPDATE dispatches SET sent_by=NULL WHERE sent_by=%s", (uid,)),
                        ("UPDATE dispatches SET decided_by=NULL WHERE decided_by=%s", (uid,)),
                        ("UPDATE approvals SET decided_by=NULL WHERE decided_by=%s", (uid,)),
                        ("DELETE FROM role_dispatches WHERE from_user_id=%s OR to_user_id=%s", (uid, uid)),
                        ("UPDATE annual_plans SET created_by=NULL WHERE created_by=%s", (uid,)),
                        ("UPDATE activities SET assigned_to=NULL WHERE assigned_to=%s", (uid,)),
                        ("UPDATE activities SET created_by=NULL WHERE created_by=%s", (uid,)),
                        ("UPDATE period_targets SET created_by=NULL WHERE created_by=%s", (uid,)),
                        ("UPDATE daily_performances SET submitted_by=NULL WHERE submitted_by=%s", (uid,)),
                        ("DELETE FROM users WHERE id=%s", (uid,)),
                    ]:
                        k.execute(stmt, args)
            audit('user_delete', uid)
            return redirect(url_for('users'))
        if f.get('role') not in ROLES_ALL:
            flash('Select a valid role.')
            return redirect(url_for('users'))
        area_id = (f.get('area_4') or f.get('area_3') or f.get('area_2') or f.get('area_1') or f.get('area_0')
                   or f.get('new_office_area') or None)
        new_area_name = (f.get('new_area_name') or '').strip()
        if (not new_area_name and str(f.get('area_1') or '').isdigit()
                and not (f.get('area_2') or f.get('area_3') or f.get('area_4'))):
            selected = q("SELECT level FROM areas WHERE id=%s", (f['area_1'],), one=True)
            if selected and selected['level'] == 'region':
                flash('Select a city or zone under the region.')
                return redirect(url_for('users'))
        if new_area_name:
            area_level = f.get('new_area_level')
            if area_level not in AREA_LEVELS:
                flash('Select a valid area level.')
                return redirect(url_for('users'))
            parent_id = f.get('new_area_parent') or None
            if parent_id and not q("SELECT id FROM areas WHERE id=%s", (parent_id,), one=True):
                flash('Select a valid parent area.')
                return redirect(url_for('users'))
            area_id = q("INSERT INTO areas(name,level,parent_id) VALUES(%s,%s,%s) RETURNING id",
                        (new_area_name, area_level, parent_id), one=True, w=True)['id']
            audit('area_add', str(area_id))
        office_id = f.get('office') or None
        if office_id and area_id and not q("SELECT id FROM offices WHERE id=%s AND area_id=%s", (office_id, area_id), one=True):
            flash('The selected office does not belong to the selected area.')
            return redirect(url_for('users'))
        new_name = (f.get('new_office') or '').strip()
        if new_name and not area_id:
            flash('Select an area before adding an office.')
            return redirect(url_for('users'))
        if new_name:
            kind = f.get('new_office_kind') if f.get('new_office_kind') in ('regular', 'administrative', 'mayor', 'president') else 'regular'
            type_id = f.get('new_office_type') or None
            new_type = (f.get('new_office_type_name') or '').strip()
            if new_type:
                old = q("SELECT id FROM office_types WHERE name_en=%s", (new_type,), one=True)
                if old:
                    type_id = old['id']
                else:
                    type_id = q("INSERT INTO office_types(name_en,name_om) VALUES(%s,%s) RETURNING id", (new_type, new_type), one=True, w=True)['id']
            old = q("SELECT id FROM offices WHERE name=%s AND area_id=%s AND kind=%s AND office_type_id IS NOT DISTINCT FROM %s LIMIT 1",
                    (new_name, area_id, kind, type_id), one=True)
            office_id = old['id'] if old else q("INSERT INTO offices(name,area_id,office_type_id,kind) VALUES(%s,%s,%s,%s) RETURNING id",
                                                (new_name, area_id, type_id, kind), one=True, w=True)['id']
        pos, other = f.get('position') or 'Expert', (f.get('position_other') or '').strip()
        if pos == 'Other':
            if not other:
                flash('Enter the other work type.')
                return redirect(url_for('users'))
            pos = other
        elif pos not in ('Expert', 'Leader'):
            flash('Select a valid work type.')
            return redirect(url_for('users'))
        q("""INSERT INTO users(full_name,email,password_hash,role,department_id,office_id,office_working)
             VALUES(%s,%s,%s,%s,%s,%s,%s)""",
          (f['name'], f['email'].lower(), generate_password_hash(f['password']), f['role'], f.get('dept') or None, office_id, pos), w=True)
        audit('user_add', f['email'])
        return redirect(url_for('users'))
    return render_template('users.html',
        rows=q("SELECT u.*,d.name_en,o.name office_name FROM users u LEFT JOIN departments d ON d.id=u.department_id LEFT JOIN offices o ON o.id=u.office_id ORDER BY CASE WHEN u.approval_status='pending' THEN 0 ELSE 1 END,u.id"),
        depts=q("SELECT * FROM departments"),
        offices=q("SELECT o.id,o.name,a.name area_name FROM offices o JOIN areas a ON a.id=o.area_id ORDER BY a.level,o.name"),
        areas=q("SELECT * FROM areas ORDER BY level,name"),
        areas_json=q("SELECT id,name,level,parent_id FROM areas ORDER BY level,name"),
        offices_json=q("SELECT o.id,o.name,o.area_id,a.name area_name,a.level FROM offices o JOIN areas a ON a.id=o.area_id ORDER BY o.name"),
        types=q("SELECT * FROM office_types ORDER BY name_en"))

@app.route('/settings', methods=['GET', 'POST'])
@roles('admin')
def settings():
    if request.method == 'POST':
        q("INSERT INTO departments(name_en,name_om) VALUES(%s,%s)", (request.form['en'], request.form['om']), w=True); return redirect(url_for('settings'))
    return render_template('settings.html', depts=q("SELECT * FROM departments"), logs=q("SELECT l.*,u.full_name FROM audit_logs l LEFT JOIN users u ON u.id=l.user_id ORDER BY l.id DESC LIMIT 50"))

@app.route('/reports')
@roles(*ROLES_ALL)
def reports():
    period = request.args.get('period', 'performance')
    if period not in ('performance', 'annual', 'monthly', 'quarterly', 'weekly', 'daily'):
        period = 'performance'
    own_only = current_user.role in ROLES_EDIT
    scope = (own_only, current_user.id, current_user.id)
    return render_template('reports.html', period=period,
        overall=q("""SELECT a.id,a.title,a.unit,
            COALESCE(SUM(d.quantity) FILTER (WHERE d.status='approved'),0) AS total,
            COUNT(d.id) FILTER (WHERE d.status='approved') AS entries
            FROM activities a JOIN annual_plans p ON p.id=a.plan_id
            LEFT JOIN daily_performances d ON d.activity_id=a.id
            WHERE p.status='approved' AND (%s=FALSE OR a.assigned_to=%s OR a.created_by=%s)
            GROUP BY a.id ORDER BY a.title""", scope),
        annual=q("""SELECT r.year,r.title,r.annual_target,r.total,
            ROUND(100*r.total/NULLIF(r.annual_target,0),1) AS pct
            FROM annual_performances r JOIN activities a ON a.id=r.activity_id
            WHERE (%s=FALSE OR a.assigned_to=%s OR a.created_by=%s) ORDER BY r.year DESC,r.title""", scope),
        monthly=q("""SELECT m.*,a.title,a.unit FROM monthly_performances m
            JOIN activities a ON a.id=m.activity_id WHERE (%s=FALSE OR a.assigned_to=%s OR a.created_by=%s)
            ORDER BY m.year DESC,m.month DESC,a.title LIMIT 200""", scope),
        quarterly=q("""SELECT q.*,a.title,a.unit FROM quarterly_performances q
            JOIN activities a ON a.id=q.activity_id WHERE (%s=FALSE OR a.assigned_to=%s OR a.created_by=%s)
            ORDER BY q.year DESC,q.quarter DESC,a.title LIMIT 200""", scope),
        weekly=q("""SELECT w.*,a.title,a.unit FROM weekly_performances w
            JOIN activities a ON a.id=w.activity_id WHERE (%s=FALSE OR a.assigned_to=%s OR a.created_by=%s)
            ORDER BY w.week_start DESC,a.title LIMIT 200""", scope),
        daily=q("""SELECT d.*,a.title,a.unit,u.full_name AS who FROM daily_performances d
            JOIN activities a ON a.id=d.activity_id LEFT JOIN users u ON u.id=d.submitted_by
            WHERE (%s=FALSE OR a.assigned_to=%s OR a.created_by=%s)
            ORDER BY d.perf_date DESC,a.title LIMIT 200""", scope))
@app.route('/export/<fmt>')
@roles(*ROLES_ALL)
def export(fmt):
    if fmt not in ('xlsx', 'pdf'): abort(404)
    own_only = current_user.role in ROLES_EDIT
    rows = q("""SELECT r.year,r.title,r.annual_target,r.total,ROUND(100*r.total/NULLIF(r.annual_target,0),1) AS pct
        FROM annual_performances r JOIN activities a ON a.id=r.activity_id
        WHERE (%s=FALSE OR a.assigned_to=%s OR a.created_by=%s)
        ORDER BY r.year DESC,r.title""", (own_only, current_user.id, current_user.id))
    head = ['Year', 'Activity', 'Target', 'Achieved', '%']; data = [[r['year'], r['title'], float(r['annual_target']), float(r['total']), float(r['pct'] or 0)] for r in rows]
    b = io.BytesIO()
    if fmt == 'xlsx':
        from openpyxl import Workbook
        wb = Workbook(); ws = wb.active; ws.append(head); [ws.append(r) for r in data]; wb.save(b)
        mime, n = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'itpms.xlsx'
    else:
        from reportlab.lib.pagesizes import A4; from reportlab.platypus import SimpleDocTemplate, Table, TableStyle; from reportlab.lib import colors
        tb = Table([head] + data); tb.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1e6b4a')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white), ('GRID', (0, 0), (-1, -1), .3, colors.grey)]))
        SimpleDocTemplate(b, pagesize=A4).build([tb]); mime, n = 'application/pdf', 'itpms.pdf'
    b.seek(0); audit('export', fmt); return send_file(b, mimetype=mime, as_attachment=True, download_name=n)

@app.route('/workflow', methods=['GET', 'POST'])
@roles(*ROLES_ALL)
def workflow():
    ensure_org()
    if request.method == 'POST':
        f = request.form
        if f.get('do') == 'send':
            raw = f.get('item', '')
            if ':' not in raw:
                abort(400)
            entity, raw_id = raw.split(':', 1)
            if entity not in ('plan', 'performance') or not raw_id.isdigit():
                abort(400)
            target_role, to_id = NEXT_ROLE.get(current_user.role), f.get('to_user')
            target_office = next_office(office_row(current_user.office)) if current_user.office else None
            target_office_id = target_office['id'] if target_office else current_user.office
            if not target_role or not to_id or not target_office_id:
                abort(403)
            to = q("""SELECT id FROM users WHERE id=%s AND role=%s AND office_id=%s
                      AND active AND approval_status='approved'""", (to_id, target_role, target_office_id), one=True)
            if not to:
                abort(403)
            if entity == 'plan':
                doc = q("SELECT id,created_by FROM annual_plans WHERE id=%s", (raw_id,), one=True)
                if not doc or not may_manage(doc['created_by']):
                    abort(403)
            else:
                doc = q("""SELECT d.id,a.assigned_to,a.created_by FROM daily_performances d
                    JOIN activities a ON a.id=d.activity_id WHERE d.id=%s""", (raw_id,), one=True)
                if not doc or not may_manage(doc['assigned_to'], doc['created_by']):
                    abort(403)
            q("""INSERT INTO role_dispatches(entity,entity_id,from_user_id,to_user_id,from_role,to_role)
                 VALUES(%s,%s,%s,%s,%s,%s)""",
              (entity, int(raw_id), current_user.id, int(to_id), current_user.role, target_role), w=True)
            audit('role_send', raw)
        elif f.get('do') in ('accept', 'reply'):
            d = q("SELECT * FROM role_dispatches WHERE id=%s AND to_user_id=%s AND status IN ('pending','accepted')",
                  (f.get('id'), current_user.id), one=True)
            if not d:
                abort(403)
            comment = f.get('comment', '')
            if f['do'] == 'accept':
                q("UPDATE role_dispatches SET status='accepted',comment=%s,decided_at=now() WHERE id=%s", (comment, d['id']), w=True)
                audit('role_accept', str(d['id']))
                next_user = q("SELECT * FROM users WHERE id=%s", (current_user.id,), one=True)
                office_eid = d['entity_id']
                if d['entity'] == 'performance':
                    act = q("SELECT activity_id FROM daily_performances WHERE id=%s", (d['entity_id'],), one=True)
                    office_eid = act['activity_id'] if act else None
                if next_user and office_eid:
                    send_submission(d['entity'], d['entity_id'], next_user, office_eid)
            else:
                q("UPDATE role_dispatches SET status='replied',comment=%s,decided_at=now() WHERE id=%s", (comment, d['id']), w=True)
                q("""INSERT INTO role_dispatches(entity,entity_id,from_user_id,to_user_id,from_role,to_role,status,comment)
                     VALUES(%s,%s,%s,%s,%s,%s,'pending',%s)""",
                  (d['entity'], d['entity_id'], current_user.id, d['from_user_id'], current_user.role, d['from_role'], comment), w=True)
                audit('role_reply', str(d['id']))
        elif f.get('do') == 'score':
            if current_user.role != R_DIRECTOR:
                abort(403)
            try:
                score = int(f.get('score') or 0)
            except ValueError:
                abort(400)
            entity, eid = f.get('entity'), f.get('entity_id') or ''
            if score < 1 or score > 5 or entity not in ('plan', 'performance') or not eid.isdigit():
                abort(400)
            if not q("""SELECT 1 FROM role_dispatches WHERE entity=%s AND entity_id=%s
                AND (to_user_id=%s OR from_user_id=%s)""", (entity, int(eid), current_user.id, current_user.id), one=True):
                abort(403)
            q("""INSERT INTO scores(entity,entity_id,score,comment,scored_by) VALUES(%s,%s,%s,%s,%s)
                ON CONFLICT(entity,entity_id,scored_by) DO UPDATE SET score=EXCLUDED.score,comment=EXCLUDED.comment,decided_at=now()""",
              (entity, int(eid), score, f.get('comment', ''), current_user.id), w=True)
            audit('score', f'{entity}:{eid}:{score}')
        else:
            abort(400)
        return redirect(url_for('workflow'))
    nxt = NEXT_ROLE.get(current_user.role)
    target_office = next_office(office_row(current_user.office)) if current_user.office else None
    target_office_id = target_office['id'] if target_office else current_user.office
    recipients = q("""SELECT id,full_name,role FROM users WHERE role=%s AND office_id=%s
        AND active AND approval_status='approved' ORDER BY full_name""", (nxt, target_office_id)) if nxt and target_office_id else []
    docs = []
    if nxt:
        docs = [{'value': 'plan:' + str(r['id']), 'label': f"{r['year']} · {r['title']}"} for r in q(
            "SELECT id,year,title FROM annual_plans WHERE created_by=%s OR EXISTS (SELECT 1 FROM activities a WHERE a.plan_id=annual_plans.id AND a.assigned_to=%s) ORDER BY id DESC LIMIT 100",
            (current_user.id, current_user.id))]
        docs += [{'value': 'performance:' + str(r['id']), 'label': f"{r['title']} · {r['perf_date']}"} for r in q(
            """SELECT d.id,a.title,d.perf_date FROM daily_performances d JOIN activities a ON a.id=d.activity_id
               WHERE d.submitted_by=%s ORDER BY d.perf_date DESC,d.id DESC LIMIT 100""", (current_user.id,))]
    hist = """SELECT rd.*,p.title plan_title,p.year, a.title activity_title, d.perf_date,
        fu.full_name from_name, tu.full_name to_name
        FROM role_dispatches rd
        LEFT JOIN annual_plans p ON rd.entity='plan' AND p.id=rd.entity_id
        LEFT JOIN daily_performances d ON rd.entity='performance' AND d.id=rd.entity_id
        LEFT JOIN activities a ON a.id=d.activity_id
        LEFT JOIN users fu ON fu.id=rd.from_user_id LEFT JOIN users tu ON tu.id=rd.to_user_id"""
    score_rows = q("""SELECT s.entity,s.entity_id,s.score,s.comment,u.full_name scorer FROM scores s
        LEFT JOIN users u ON u.id=s.scored_by ORDER BY s.decided_at DESC""")
    scores = {f"{r['entity']}:{r['entity_id']}": r for r in score_rows}
    return render_template('workflow.html', next_role=nxt, recipients=recipients, docs=docs, scores=scores,
        inbox=q(hist + " WHERE rd.to_user_id=%s ORDER BY rd.id DESC LIMIT 200", (current_user.id,)),
        sent=q(hist + " WHERE rd.from_user_id=%s ORDER BY rd.id DESC LIMIT 200", (current_user.id,)))

@app.route('/dispatch', methods=['GET', 'POST'])
@roles(*ROLES_ALL)
def dispatch():
    ensure_org()
    oid = current_user.office
    f = request.form
    if request.method == 'POST':
        if f.get('do') == 'send':
            raw = f.get('item', '')
            if not oid or ':' not in raw:
                abort(400)
            entity, eid = raw.split(':', 1)
            if entity not in ('plan', 'performance') or not eid.isdigit():
                abort(400)
            table = 'annual_plans' if entity == 'plan' else 'activities'
            if not q("SELECT 1 FROM %s WHERE id=%%s" % table, (int(eid),), one=True):
                abort(404)
            if not send_dispatch(entity, int(eid), oid, current_user.id, f.get('to_office')):
                return redirect(url_for('dispatch', err='noroute'))
            audit('dispatch_send', raw)
        elif f.get('do') == 'decide':
            dec = f.get('decision')
            if dec not in ('approved', 'rejected'):
                abort(400)
            d = q("SELECT * FROM dispatches WHERE id=%s", (f.get('id'),), one=True)
            if not d or d['to_office_id'] != oid or d['status'] != 'in_transit':
                abort(403)
            q("UPDATE dispatches SET status=%s,decided_by=%s,decided_at=now(),comment=%s WHERE id=%s",
              (dec, current_user.id, f.get('comment', ''), d['id']), w=True)
            if dec == 'approved':
                if d['entity'] == 'performance':
                    send_dispatch_all(d['entity'], d['entity_id'], d['to_office_id'], current_user.id)
                else:
                    send_dispatch(d['entity'], d['entity_id'], d['to_office_id'], current_user.id)
            audit('dispatch_decide', f"{d['id']}:{dec}")
        elif f.get('do') == 'score':
            if current_user.role != R_DIRECTOR:
                abort(403)
            try:
                score = int(f.get('score') or 0)
            except ValueError:
                abort(400)
            entity, eid = f.get('entity'), f.get('entity_id') or ''
            if score < 1 or score > 5 or entity not in ('plan', 'performance') or not eid.isdigit():
                abort(400)
            if not q("SELECT 1 FROM dispatches WHERE entity=%s AND entity_id=%s AND to_office_id=%s",
                     (entity, int(eid), oid), one=True):
                abort(403)
            q("""INSERT INTO scores(entity,entity_id,score,comment,scored_by) VALUES(%s,%s,%s,%s,%s)
                ON CONFLICT(entity,entity_id,scored_by) DO UPDATE SET score=EXCLUDED.score,comment=EXCLUDED.comment,decided_at=now()""",
              (entity, int(eid), score, f.get('comment', ''), current_user.id), w=True)
            audit('score', f'{entity}:{eid}:{score}')
        else:
            abort(400)
        return redirect(url_for('dispatch'))
    sel = """SELECT d.*,fo.name from_name,tt.name to_name,u.full_name sender,dec.full_name decider,
        CASE WHEN d.entity='plan' THEN (SELECT title FROM annual_plans WHERE id=d.entity_id)
             ELSE (SELECT title FROM activities WHERE id=d.entity_id) END item_title
        FROM dispatches d LEFT JOIN offices fo ON fo.id=d.from_office_id
        LEFT JOIN offices tt ON tt.id=d.to_office_id LEFT JOIN users u ON u.id=d.sent_by
        LEFT JOIN users dec ON dec.id=d.decided_by"""
    inbox = q(sel + " WHERE d.to_office_id=%s AND d.status='in_transit' ORDER BY d.sent_at", (oid,)) if oid else []
    sent = q(sel + " WHERE %s IS NOT NULL AND (d.from_office_id=%s OR d.sent_by=%s) ORDER BY d.id DESC LIMIT 200", (oid, oid, current_user.id))
    history, he, hi = [], request.args.get('entity'), request.args.get('entity_id')
    if he in ('plan', 'performance') and hi and hi.isdigit():
        history = q(sel + " WHERE d.entity=%s AND d.entity_id=%s ORDER BY d.id", (he, int(hi)))
    myoffice = office_row(oid) if oid else None
    score_rows = q("""SELECT s.entity,s.entity_id,s.score,s.comment,u.full_name scorer FROM scores s
        LEFT JOIN users u ON u.id=s.scored_by ORDER BY s.decided_at DESC""")
    scores = {f"{r['entity']}:{r['entity_id']}": r for r in score_rows}
    return render_template('dispatch.html', inbox=inbox, sent=sent, history=history, myoffice=myoffice, scores=scores,
        targets=send_targets(myoffice), he=he, hi=hi, err=request.args.get('err'),
        plans=q("SELECT id,year,title,status FROM annual_plans ORDER BY year DESC,id DESC"),
        perfs=q("SELECT a.id,a.title,p.year FROM activities a JOIN annual_plans p ON p.id=a.plan_id ORDER BY a.title"))

@app.route('/organization', methods=['GET', 'POST'])
@roles(R_ADMIN)
def organization():
    ensure_org()
    if request.method == 'POST':
        f = request.form
        do, name = f.get('do'), (f.get('name') or '').strip()
        if do == 'area':
            if not name or f.get('level') not in AREA_LEVELS:
                abort(400)
            parent_id = f.get('parent_id') or None
            if parent_id and not q("SELECT id FROM areas WHERE id=%s", (parent_id,), one=True):
                abort(400)
            q("INSERT INTO areas(name,level,parent_id) VALUES(%s,%s,%s)", (name, f['level'], parent_id), w=True)
            audit('area_add', name)
        elif do == 'area_update':
            old = q("SELECT * FROM areas WHERE id=%s", (f.get('id'),), one=True)
            if not old or not name or f.get('level') not in AREA_LEVELS:
                abort(400)
            parent_id = f.get('parent_id') or None
            if parent_id:
                if str(parent_id) == str(old['id']) or not q("SELECT id FROM areas WHERE id=%s", (parent_id,), one=True):
                    abort(400)
            q("UPDATE areas SET name=%s,level=%s,parent_id=%s WHERE id=%s", (name, f['level'], parent_id, old['id']), w=True)
            audit('area_update', f"{old['name']} -> {name}")
        elif do == 'area_delete':
            old = q("SELECT * FROM areas WHERE id=%s", (f.get('id'),), one=True)
            if not old:
                abort(400)
            if old['parent_id']:
                conn = db()
                with conn:
                    with conn.cursor() as k:
                        k.execute("UPDATE areas SET parent_id=%s WHERE parent_id=%s", (old['parent_id'], old['id']))
                        k.execute("UPDATE offices SET area_id=%s WHERE area_id=%s", (old['parent_id'], old['id']))
                        k.execute("DELETE FROM areas WHERE id=%s", (old['id'],))
            else:
                if q("SELECT id FROM areas WHERE parent_id=%s LIMIT 1", (old['id'],), one=True) or q("SELECT id FROM offices WHERE area_id=%s LIMIT 1", (old['id'],), one=True):
                    abort(400)
                q("DELETE FROM areas WHERE id=%s", (old['id'],), w=True)
            audit('area_delete', old['name'])
        elif do == 'office_type' and f.get('name_en'):
            q("INSERT INTO office_types(name_en,name_om) VALUES(%s,%s)", (f['name_en'].strip(), f.get('name_om', '').strip()), w=True)
            audit('office_type_add', f['name_en'].strip())
        elif do == 'office':
            office_name = (f.get('office_name') or name).strip()
            if not office_name or not f.get('area_id') or f.get('kind') not in ('regular', 'administrative', 'mayor', 'president'):
                abort(400)
            if not q("SELECT id FROM areas WHERE id=%s", (f['area_id'],), one=True):
                abort(400)
            if q("SELECT id FROM offices WHERE name=%s AND area_id=%s", (office_name, f['area_id']), one=True):
                abort(400)
            q("INSERT INTO offices(name,area_id,office_type_id,kind) VALUES(%s,%s,%s,%s)",
              (office_name, f['area_id'], f.get('office_type') or None, f['kind']), w=True)
            audit('office_add', office_name)
        elif do == 'office_update':
            old = q("SELECT * FROM offices WHERE id=%s", (f.get('id'),), one=True)
            if not old or not name or f.get('kind') not in ('regular', 'administrative', 'mayor', 'president'):
                abort(400)
            area_id = f.get('area_id') or old['area_id']
            if not q("SELECT id FROM areas WHERE id=%s", (area_id,), one=True):
                abort(400)
            if q("SELECT id FROM offices WHERE name=%s AND area_id=%s AND id<>%s", (name, area_id, old['id']), one=True):
                abort(400)
            q("UPDATE offices SET name=%s,area_id=%s,office_type_id=%s,kind=%s WHERE id=%s",
              (name, area_id, f.get('office_type') or None, f['kind'], old['id']), w=True)
            audit('office_update', f"{old['name']} -> {name}")
        elif do == 'office_delete':
            old = q("SELECT * FROM offices WHERE id=%s", (f.get('id'),), one=True)
            if not old:
                abort(400)
            used = q("SELECT id FROM users WHERE office_id=%s LIMIT 1", (old['id'],), one=True) or q(
                "SELECT id FROM dispatches WHERE from_office_id=%s OR to_office_id=%s LIMIT 1", (old['id'], old['id']), one=True)
            if used:
                abort(400)
            q("DELETE FROM offices WHERE id=%s", (old['id'],), w=True)
            audit('office_delete', old['name'])
        else:
            abort(400)
        return redirect(url_for('organization'))
    return render_template('organization.html',
        areas=q("SELECT a.*,p.name parent_name FROM areas a LEFT JOIN areas p ON p.id=a.parent_id ORDER BY a.level,a.name"),
        area_levels=AREA_LEVELS,
        office_names=OFFICE_NAMES,
        types=q("SELECT * FROM office_types ORDER BY name_en"),
        offices=q("""SELECT o.*,a.name area_name,a.level,t.name_en type_name FROM offices o
            JOIN areas a ON a.id=o.area_id LEFT JOIN office_types t ON t.id=o.office_type_id
            ORDER BY a.level,o.kind,o.name"""))

@app.cli.command('init-db')
def init_db():
    with psycopg2.connect(DSN) as c, c.cursor() as k:
        k.execute(open(os.path.join(os.path.dirname(__file__), 'schema.sql')).read())
        k.execute("INSERT INTO departments(name_en,name_om) SELECT 'ICT Directorate','Daayrektoreetii ICT' WHERE NOT EXISTS(SELECT 1 FROM departments)")
        k.execute("INSERT INTO areas(name,level,parent_id) SELECT 'Federal','federal',NULL WHERE NOT EXISTS(SELECT 1 FROM areas WHERE name='Federal')")
        k.execute("INSERT INTO areas(name,level,parent_id) SELECT 'Oromia','region',(SELECT id FROM areas WHERE name='Federal') WHERE NOT EXISTS(SELECT 1 FROM areas WHERE name='Oromia')")
        k.execute("INSERT INTO areas(name,level,parent_id) SELECT 'Finfinnee / Addis Ababa','city',(SELECT id FROM areas WHERE name='Federal') WHERE NOT EXISTS(SELECT 1 FROM areas WHERE name='Finfinnee / Addis Ababa')")
        k.execute("INSERT INTO areas(name,level,parent_id) SELECT 'Dire Dawa','city',(SELECT id FROM areas WHERE name='Federal') WHERE NOT EXISTS(SELECT 1 FROM areas WHERE name='Dire Dawa')")
        k.execute("INSERT INTO areas(name,level,parent_id) SELECT 'Example Zone','zone',(SELECT id FROM areas WHERE name='Oromia') WHERE NOT EXISTS(SELECT 1 FROM areas WHERE name='Example Zone')")
        k.execute("INSERT INTO areas(name,level,parent_id) SELECT 'Example Sub-city','subcity',(SELECT id FROM areas WHERE name='Example Zone') WHERE NOT EXISTS(SELECT 1 FROM areas WHERE name='Example Sub-city')")
        k.execute("INSERT INTO areas(name,level,parent_id) SELECT 'Example Woreda','woreda',(SELECT id FROM areas WHERE name='Example Sub-city') WHERE NOT EXISTS(SELECT 1 FROM areas WHERE name='Example Woreda')")
        types = [('ICT', 'ICT'), ('Revenue', 'Galii'),
            ('Planning and Finance', 'Karooraa fi Maallaqaa'),
            ('Administration', 'Bulchiinsaa'),
            ('Social Affairs', 'Dhimmoota Gurmaa\'insa Uummataa'),
            ('Industry and Enterprise', 'Industirii fi Interpiraayizii'),
            ('Land', 'Lafaa'),
            ('Construction', 'Koonistiraakshinii'),
            ('Education', 'Barnootaa'),
            ('Trade and Investment', 'Daldalaa fi Invastimantii'),
            ('Roads and Transport', 'Daandii fi Geejjibaa'),
            ('Secretariat', 'Mana Qopheessaa'),
            ('Security', 'Nageenyaa'),
            ('Environmental Protection', 'Eegumsa Naannoo'),
            ('Agriculture', 'Qonnaa'),
            ('Livestock and Fisheries', 'Buusaa Gonofaa')]
        for en, om in types:
            k.execute("INSERT INTO office_types(name_en,name_om) SELECT %s,%s WHERE NOT EXISTS(SELECT 1 FROM office_types WHERE name_en=%s)", (en, om, en))
        for label, area in [('Woreda', 'Example Woreda'), ('Sub-city', 'Example Sub-city'), ('City', 'Finfinnee / Addis Ababa'), ('Zone', 'Example Zone'), ('Region', 'Oromia'), ('Federal', 'Federal')]:
            for name in OFFICE_NAMES:
                kind = OFFICE_KIND.get(name, 'regular')
                k.execute("""INSERT INTO offices(name,area_id,kind)
                    SELECT %s,(SELECT id FROM areas WHERE name=%s),%s
                    WHERE NOT EXISTS(SELECT 1 FROM offices WHERE name=%s AND area_id=(SELECT id FROM areas WHERE name=%s))""",
                    (name, area, kind, name, area))
        k.execute("""INSERT INTO offices(name,area_id,office_type_id,kind)
            SELECT 'President Office',(SELECT id FROM areas WHERE name='Federal'),NULL,'president'
            WHERE NOT EXISTS(SELECT 1 FROM offices WHERE name='President Office' AND area_id=(SELECT id FROM areas WHERE name='Federal'))""")
        k.execute("INSERT INTO users(full_name,email,password_hash,role) VALUES('Administrator','admin@itpms.local',%s,'admin') ON CONFLICT DO NOTHING", (generate_password_hash('Admin@123'),))
        for name, email, role, pwd, office, area in [
            ('Team Leader', 'leader@itpms.local', R_LEADER, 'Leader@123', 'Administrative Office', 'Example Sub-city'),
            ('Supervisor', 'supervisor@itpms.local', R_SUPERVISOR, 'Supervisor@123', 'Administrative Office', 'Finfinnee / Addis Ababa'),
            ('Director', 'director@itpms.local', R_DIRECTOR, 'Director@123', 'Administrative Office', 'Oromia')]:
            k.execute("""INSERT INTO users(full_name,email,password_hash,role,office_id)
                SELECT %s,%s,%s,%s,(SELECT o.id FROM offices o JOIN areas a ON a.id=o.area_id
                    WHERE o.name=%s AND a.name=%s LIMIT 1)
                WHERE NOT EXISTS(SELECT 1 FROM users WHERE email=%s)""",
                (name, email, generate_password_hash(pwd), role, office, area, email))
    print('Done. Admin: admin@itpms.local / Admin@123; chain users: leader@itpms.local / Leader@123, supervisor@itpms.local / Supervisor@123, director@itpms.local / Director@123 (change now)')
