-- ============================================================
-- Users, sessions and failed logins (accounting-rules section 15, "Who did it"; db/users.py, db/sessions.py)
--
-- users: one row per person, never deleted; a username is Latin, unique in any letter case and never changes, so the text in
-- audit_log.actor always means one person. role is free text here on purpose (db/users.py ROLES says what each may do; an
-- unknown one may do nothing). password_hash and last_seen_at never reach the audit log (UNAUDITED_COLUMNS). mobile (09xxxxxxxxx) is kept
-- for a later SMS login code; nothing uses it yet.
-- sessions: only the SHA-256 of the cookie's token. login_failures: what the guessing
-- limits count; the typed name only as a hash (people type a password into the wrong box).
-- Neither is audited: they are not accounting data and change on every visit.
-- Two triggers are the last line of defence: a user is never deleted, and the last active MANAGER stays one.
-- audit_log only gets an index: actor and the triggers that fill it have existed since migration 012. No row is touched;
-- rows from before keep an empty actor.
-- ============================================================

CREATE TABLE users (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    username             TEXT NOT NULL COLLATE NOCASE UNIQUE
        CHECK (length(username) BETWEEN 3 AND 32 AND username NOT GLOB '*[^A-Za-z0-9._-]*'),
    display_name         TEXT NOT NULL CHECK (length(trim(display_name)) > 0),
    role                 TEXT NOT NULL CHECK (length(role) > 0),
    mobile               TEXT CHECK (mobile IS NULL OR (length(mobile) = 11 AND mobile GLOB '09[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]')),
    password_hash        TEXT NOT NULL,
    must_change_password INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0, 1)),
    password_expires_at  TEXT,
    password_changed_at  TEXT,
    is_active            INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    last_seen_at         TEXT,
    created_at           TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at           TEXT
);

CREATE TRIGGER trg_users_updated_at
AFTER UPDATE OF display_name, role, mobile, password_hash, must_change_password, password_expires_at, is_active ON users
BEGIN
    UPDATE users SET updated_at = datetime('now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_users_never_deleted BEFORE DELETE ON users
BEGIN
    SELECT RAISE(ABORT, 'users are never deleted');
END;

CREATE TRIGGER trg_users_keep_a_manager BEFORE UPDATE OF role, is_active ON users
WHEN OLD.role = 'MANAGER' AND OLD.is_active = 1 AND (NEW.role <> 'MANAGER' OR NEW.is_active = 0)
    AND NOT EXISTS (SELECT 1 FROM users WHERE role = 'MANAGER' AND is_active = 1 AND id <> OLD.id)
BEGIN
    SELECT RAISE(ABORT, 'the last active manager must stay');
END;

CREATE TABLE sessions (
    token_hash   TEXT PRIMARY KEY,
    user_id      INTEGER NOT NULL REFERENCES users(id),
    created_at   TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at   TEXT NOT NULL
);

CREATE INDEX idx_sessions_user ON sessions(user_id);

CREATE TABLE login_failures (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    username_key TEXT NOT NULL,
    address      TEXT NOT NULL,
    at           TEXT NOT NULL
);

CREATE INDEX idx_login_failures_username ON login_failures(username_key, at);
CREATE INDEX idx_login_failures_address  ON login_failures(address, at);

CREATE INDEX idx_audit_log_actor ON audit_log(actor, id);

-- users
CREATE TRIGGER trg_audit_users_ins AFTER INSERT ON users
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'users', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'username', NEW.username, 'display_name', NEW.display_name, 'role', NEW.role, 'mobile', NEW.mobile, 'must_change_password', NEW.must_change_password, 'password_expires_at', NEW.password_expires_at, 'password_changed_at', NEW.password_changed_at, 'is_active', NEW.is_active, 'created_at', NEW.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_users_upd AFTER UPDATE ON users
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'users', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'username' AS k, OLD.username AS o, NEW.username AS n
        UNION ALL SELECT 'display_name' AS k, OLD.display_name AS o, NEW.display_name AS n
        UNION ALL SELECT 'role' AS k, OLD.role AS o, NEW.role AS n
        UNION ALL SELECT 'mobile' AS k, OLD.mobile AS o, NEW.mobile AS n
        UNION ALL SELECT 'must_change_password' AS k, OLD.must_change_password AS o, NEW.must_change_password AS n
        UNION ALL SELECT 'password_expires_at' AS k, OLD.password_expires_at AS o, NEW.password_expires_at AS n
        UNION ALL SELECT 'password_changed_at' AS k, OLD.password_changed_at AS o, NEW.password_changed_at AS n
        UNION ALL SELECT 'is_active' AS k, OLD.is_active AS o, NEW.is_active AS n
        UNION ALL SELECT 'created_at' AS k, OLD.created_at AS o, NEW.created_at AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_users_del AFTER DELETE ON users
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'users', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'username', OLD.username, 'display_name', OLD.display_name, 'role', OLD.role, 'mobile', OLD.mobile, 'must_change_password', OLD.must_change_password, 'password_expires_at', OLD.password_expires_at, 'password_changed_at', OLD.password_changed_at, 'is_active', OLD.is_active, 'created_at', OLD.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;
