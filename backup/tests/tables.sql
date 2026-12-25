-- Written by `bun run backup:tables`, from the control plane's migration.

CREATE TABLE backup_history (
    id UUID NOT NULL,
    kind VARCHAR(20) NOT NULL,
    reads VARCHAR(20),
    status VARCHAR(20) NOT NULL,
    cause VARCHAR(20),
    asked_by_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE,
    finished_at TIMESTAMP WITH TIME ZONE,
    size BIGINT,
    step TEXT,
    error TEXT,
    warning TEXT,
    tries INTEGER DEFAULT 1 NOT NULL,
    last_try_at TIMESTAMP WITH TIME ZONE,
    removed BOOLEAN DEFAULT false NOT NULL,
    installation VARCHAR(40),
    lease_expires_at TIMESTAMP WITH TIME ZONE,
    CONSTRAINT pk_backup_history PRIMARY KEY (id),
    CONSTRAINT ck_backup_history_only_checks_read CHECK ((kind = 'check') = (reads IS NOT NULL)),
    CONSTRAINT fk_backup_history_asked_by_id_users FOREIGN KEY(asked_by_id) REFERENCES users (id) ON DELETE SET NULL,
    CONSTRAINT ck_backup_history_kind CHECK (kind IN ('backup', 'check')),
    CONSTRAINT ck_backup_history_reads CHECK (reads IN ('structure', 'all')),
    CONSTRAINT ck_backup_history_status CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    CONSTRAINT ck_backup_history_cause CHECK (cause IN ('person', 'schedule', 'command'))
);

CREATE TABLE backup_service (
    id INTEGER NOT NULL,
    seen_at TIMESTAMP WITH TIME ZONE NOT NULL,
    installation VARCHAR(40) NOT NULL,
    is_off BOOLEAN NOT NULL,
    since TIMESTAMP WITH TIME ZONE NOT NULL,
    settings_error TEXT,
    destination JSONB,
    schedule TEXT,
    timezone TEXT,
    keep_daily INTEGER,
    keep_weekly INTEGER,
    next_at TIMESTAMP WITH TIME ZONE,
    late_at TIMESTAMP WITH TIME ZONE,
    last_check JSONB,
    damage JSONB,
    CONSTRAINT pk_backup_service PRIMARY KEY (id),
    CONSTRAINT ck_backup_service_one_row CHECK (id = 1)
);

DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'backup') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON backup_history TO backup;
                GRANT SELECT, INSERT, UPDATE ON backup_service TO backup;
            END IF;
        END $$;
