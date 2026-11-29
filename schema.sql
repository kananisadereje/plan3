CREATE TABLE IF NOT EXISTS departments(id SERIAL PRIMARY KEY, name_en TEXT NOT NULL, name_om TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS office_types(id SERIAL PRIMARY KEY, name_en TEXT NOT NULL, name_om TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS areas(id SERIAL PRIMARY KEY, name TEXT NOT NULL,
 level TEXT NOT NULL CHECK(level IN('federal','region','zone','city','subcity','woreda')), parent_id INT REFERENCES areas(id));
CREATE TABLE IF NOT EXISTS offices(id SERIAL PRIMARY KEY, name TEXT NOT NULL,
 area_id INT NOT NULL REFERENCES areas(id), office_type_id INT REFERENCES office_types(id),
 kind TEXT NOT NULL DEFAULT 'regular' CHECK(kind IN('regular','administrative','mayor','president')));
ALTER TABLE areas DROP CONSTRAINT IF EXISTS areas_level_check;
ALTER TABLE areas ADD CONSTRAINT areas_level_check CHECK(level IN('federal','region','zone','city','subcity','woreda'));
ALTER TABLE offices DROP CONSTRAINT IF EXISTS offices_kind_check;
ALTER TABLE offices ADD CONSTRAINT offices_kind_check CHECK(kind IN('regular','administrative','mayor','president'));

CREATE TABLE IF NOT EXISTS users(id SERIAL PRIMARY KEY, full_name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
 password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN('user','leader','supervisor','director','admin')),
 department_id INT REFERENCES departments(id), office_id INT REFERENCES offices(id), active BOOL DEFAULT TRUE,
  country TEXT, state TEXT, city_county TEXT, district TEXT, sex TEXT, age TEXT, job_type TEXT, office_working TEXT,
  phone_number TEXT, profile_photo TEXT, fan_number TEXT UNIQUE,
 approval_status TEXT NOT NULL DEFAULT 'approved' CHECK(approval_status IN('pending','approved','rejected')));
ALTER TABLE users ADD COLUMN IF NOT EXISTS country TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS state TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS city_county TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS district TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS sex TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS age TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS job_type TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS office_working TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS phone_number TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_photo TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS fan_number TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS approval_status TEXT NOT NULL DEFAULT 'approved';
ALTER TABLE users ADD COLUMN IF NOT EXISTS office_id INT REFERENCES offices(id);
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
UPDATE users SET role='user' WHERE role='officer';
UPDATE users SET role='supervisor' WHERE role='manager';
ALTER TABLE users ADD CONSTRAINT users_role_check CHECK(role IN('user','leader','supervisor','director','admin'));
CREATE UNIQUE INDEX IF NOT EXISTS users_fan_number_unique ON users(fan_number) WHERE fan_number IS NOT NULL;

CREATE TABLE IF NOT EXISTS annual_plans(id SERIAL PRIMARY KEY, year INT NOT NULL, title TEXT NOT NULL,
 department_id INT REFERENCES departments(id), status TEXT DEFAULT 'draft' CHECK(status IN('draft','submitted','approved','rejected')),
 created_by INT REFERENCES users(id));
CREATE TABLE IF NOT EXISTS activities(id SERIAL PRIMARY KEY, plan_id INT REFERENCES annual_plans(id) ON DELETE CASCADE,
 title TEXT NOT NULL, unit TEXT DEFAULT 'count', annual_target NUMERIC NOT NULL DEFAULT 0,
 weight NUMERIC NOT NULL DEFAULT 0 CHECK(weight>=0), past_year_performance NUMERIC NOT NULL DEFAULT 0,
 assigned_to INT REFERENCES users(id), created_by INT REFERENCES users(id));
ALTER TABLE activities ADD COLUMN IF NOT EXISTS weight NUMERIC NOT NULL DEFAULT 0 CHECK(weight>=0);
ALTER TABLE activities ADD COLUMN IF NOT EXISTS past_year_performance NUMERIC NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS period_targets(id SERIAL PRIMARY KEY,
 activity_id INT NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
 period_type TEXT NOT NULL CHECK(period_type IN('monthly','quarterly','weekly','daily')),
 period_start DATE NOT NULL, target NUMERIC NOT NULL CHECK(target>=0), achieved NUMERIC NOT NULL DEFAULT 0,
 status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN('draft','pending','approved','rejected')),
 submitted_by INT REFERENCES users(id), created_by INT REFERENCES users(id),
 UNIQUE(activity_id,period_type,period_start));
ALTER TABLE period_targets DROP CONSTRAINT IF EXISTS period_targets_period_type_check;
ALTER TABLE period_targets ADD CONSTRAINT period_targets_period_type_check
 CHECK(period_type IN('monthly','quarterly','weekly','daily'));
ALTER TABLE period_targets ADD COLUMN IF NOT EXISTS achieved NUMERIC NOT NULL DEFAULT 0;
ALTER TABLE period_targets ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'draft';
ALTER TABLE period_targets DROP CONSTRAINT IF EXISTS period_targets_status_check;
ALTER TABLE period_targets ADD CONSTRAINT period_targets_status_check CHECK(status IN('draft','pending','approved','rejected'));
ALTER TABLE period_targets ADD COLUMN IF NOT EXISTS submitted_by INT REFERENCES users(id);
CREATE TABLE IF NOT EXISTS daily_performances(id SERIAL PRIMARY KEY, activity_id INT NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
 perf_date DATE NOT NULL, quantity NUMERIC NOT NULL CHECK(quantity>=0), notes TEXT,
 status TEXT DEFAULT 'pending' CHECK(status IN('pending','approved','rejected','draft')), is_draft BOOLEAN NOT NULL DEFAULT FALSE,
 submitted_by INT REFERENCES users(id), UNIQUE(activity_id, perf_date));  -- one entry per task per day: no double counting
ALTER TABLE daily_performances DROP CONSTRAINT IF EXISTS daily_performances_status_check;
ALTER TABLE daily_performances ADD CONSTRAINT daily_performances_status_check CHECK(status IN('pending','approved','rejected','draft'));
ALTER TABLE daily_performances ADD COLUMN IF NOT EXISTS is_draft BOOLEAN NOT NULL DEFAULT FALSE;
CREATE TABLE IF NOT EXISTS evidences(id SERIAL PRIMARY KEY, daily_id INT REFERENCES daily_performances(id) ON DELETE CASCADE, filename TEXT, path TEXT);
CREATE TABLE IF NOT EXISTS approvals(id SERIAL PRIMARY KEY, entity TEXT, entity_id INT, decision TEXT, comment TEXT,
 decided_by INT REFERENCES users(id), decided_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS audit_logs(id SERIAL PRIMARY KEY, user_id INT, action TEXT, detail TEXT, at TIMESTAMPTZ DEFAULT now());

CREATE TABLE IF NOT EXISTS dispatches(id SERIAL PRIMARY KEY,
 entity TEXT NOT NULL CHECK(entity IN('plan','performance')), entity_id INT NOT NULL,
 from_office_id INT NOT NULL REFERENCES offices(id), to_office_id INT NOT NULL REFERENCES offices(id),
 sent_by INT REFERENCES users(id), status TEXT NOT NULL DEFAULT 'in_transit'
  CHECK(status IN('in_transit','approved','rejected')),
 decided_by INT REFERENCES users(id), comment TEXT, sent_at TIMESTAMPTZ DEFAULT now(), decided_at TIMESTAMPTZ);
CREATE INDEX IF NOT EXISTS dispatches_to_office ON dispatches(to_office_id, status);
CREATE INDEX IF NOT EXISTS dispatches_entity ON dispatches(entity, entity_id, id);

CREATE TABLE IF NOT EXISTS role_dispatches(id SERIAL PRIMARY KEY,
  entity TEXT NOT NULL CHECK(entity IN('plan','performance')), entity_id INT NOT NULL,
  from_user_id INT NOT NULL REFERENCES users(id), to_user_id INT NOT NULL REFERENCES users(id),
  from_role TEXT NOT NULL, to_role TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN('pending','accepted','replied')),
  comment TEXT, sent_at TIMESTAMPTZ DEFAULT now(), decided_at TIMESTAMPTZ);
CREATE INDEX IF NOT EXISTS role_dispatches_to ON role_dispatches(to_user_id, status);
CREATE INDEX IF NOT EXISTS role_dispatches_entity ON role_dispatches(entity, entity_id, id);

CREATE TABLE IF NOT EXISTS scores(id SERIAL PRIMARY KEY, entity TEXT NOT NULL CHECK(entity IN('plan','performance')),
 entity_id INT NOT NULL, score INT NOT NULL CHECK(score BETWEEN 1 AND 5), comment TEXT,
 scored_by INT REFERENCES users(id), decided_at TIMESTAMPTZ DEFAULT now(), UNIQUE(entity,entity_id,scored_by));

-- Weekly/monthly/quarterly/annual are always derived from approved daily rows
CREATE OR REPLACE VIEW weekly_performances AS SELECT activity_id, date_trunc('week',perf_date)::date AS week_start, SUM(quantity) AS total FROM daily_performances WHERE status='approved' GROUP BY 1,2;
CREATE OR REPLACE VIEW monthly_performances AS SELECT activity_id, EXTRACT(year FROM perf_date)::int AS year, EXTRACT(month FROM perf_date)::int AS month, SUM(quantity) AS total FROM daily_performances WHERE status='approved' GROUP BY 1,2,3;
CREATE OR REPLACE VIEW quarterly_performances AS SELECT activity_id, EXTRACT(year FROM perf_date)::int AS year, EXTRACT(quarter FROM perf_date)::int AS quarter, SUM(quantity) AS total FROM daily_performances WHERE status='approved' GROUP BY 1,2,3;
CREATE OR REPLACE VIEW annual_performances AS SELECT a.id AS activity_id, a.title, p.year, a.annual_target, COALESCE(SUM(d.quantity),0) AS total,
 ROUND(100*COALESCE(SUM(d.quantity),0)/NULLIF(a.annual_target,0),1) AS pct
 FROM activities a JOIN annual_plans p ON p.id=a.plan_id
 LEFT JOIN daily_performances d ON d.activity_id=a.id AND d.status='approved' AND EXTRACT(year FROM d.perf_date)=p.year GROUP BY a.id,a.title,p.year,a.annual_target;
