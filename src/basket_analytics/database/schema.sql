-- =============================================================================
-- Supermarket Basket Data Management and AI-Ready Analytics System
-- SQLite schema, version 1 (PRAGMA user_version = 1)
--
-- Source of truth for the database design described in
-- docs/03_database_design.md. DatabaseManager.create_schema() runs this file
-- once on an empty database, inside a single transaction.
--
-- Sections
--   1. Settings and reference tables: app_settings, rejection_reasons,
--      categories, calendar_dates
--   2. Import provenance: import_runs, rejected_rows
--   3. Core tables: members, items, item_aliases, transactions, basket_items
--   4. Audit log
--   5. Indexes
--   6. Triggers: reference data, integrity, timestamps and optimistic
--      locking, audit
--   7. Views: internal analyst views, privacy-safe views, data quality views
--
-- Conventions
--   * Dates are ISO-8601 text 'YYYY-MM-DD'; timestamps are UTC
--     'YYYY-MM-DDTHH:MM:SS.SSSZ'.
--   * Booleans are INTEGER 0/1 with a CHECK.
--   * Trigger errors use RAISE(ABORT, '<snake_case_code>') so that the
--     repository layer can turn them into clear Python exceptions.
--   * Every user-facing write happens through parameterised SQL in
--     src/basket_analytics/repositories; nothing here is built from user input.
-- =============================================================================

PRAGMA foreign_keys = ON;

-- -----------------------------------------------------------------------------
-- 1. Settings and reference tables
-- -----------------------------------------------------------------------------

-- One-row table of database-level settings. The CHECK on setting_id keeps it
-- to exactly one row, so views and triggers can read it without a WHERE.
CREATE TABLE app_settings (
    setting_id              INTEGER PRIMARY KEY CHECK (setting_id = 1),
    -- Smallest number of distinct members a group must have before a
    -- privacy-safe view shows it (small-cell suppression, k-anonymity style).
    min_group_size          INTEGER NOT NULL DEFAULT 5
                            CHECK (min_group_size BETWEEN 1 AND 1000),
    -- Row-level audit triggers fire only while this is 1. The importer
    -- switches it off for the bulk load and records the load in import_runs.
    audit_enabled           INTEGER NOT NULL DEFAULT 1 CHECK (audit_enabled IN (0, 1)),
    -- SHA-256 fingerprint (first 16 hex chars) of the secret key used to
    -- pseudonymise member numbers. The key itself is never stored.
    pseudonym_key_fingerprint TEXT
                            CHECK (pseudonym_key_fingerprint IS NULL
                                   OR (length(pseudonym_key_fingerprint) = 16
                                       AND pseudonym_key_fingerprint NOT GLOB '*[^0-9a-f]*')),
    -- Earliest purchase date the system accepts.
    min_purchase_date       TEXT NOT NULL DEFAULT '2000-01-01'
                            CHECK (date(min_purchase_date) = min_purchase_date),
    updated_at              TEXT NOT NULL
                            DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

INSERT INTO app_settings (setting_id) VALUES (1);

-- Reasons a source row can be rejected by the cleaner. A lookup table rather
-- than a free-text column, so reports group consistently.
CREATE TABLE rejection_reasons (
    reason_code             TEXT PRIMARY KEY
                            CHECK (reason_code GLOB '[a-z]*' AND reason_code NOT GLOB '*[^a-z_]*'),
    description             TEXT NOT NULL CHECK (length(trim(description)) > 0)
);

INSERT INTO rejection_reasons (reason_code, description) VALUES
    ('missing_member',      'Member_number is blank'),
    ('invalid_member',      'Member_number is not a positive whole number'),
    ('missing_date',        'Date is blank'),
    ('invalid_date',        'Date is not a real dd-mm-yyyy calendar date'),
    ('date_out_of_range',   'Date is before the configured minimum or in the future'),
    ('missing_item',        'itemDescription is blank or only whitespace'),
    ('invalid_item',        'itemDescription is too long or contains control characters');

-- Product categories. The dataset has none, so they are reference data
-- maintained by analysts (initial mapping in ingestion/item_categories.py).
-- Row 1 is the fallback for items nobody has categorised yet.
CREATE TABLE categories (
    category_id             INTEGER PRIMARY KEY,
    category_name           TEXT NOT NULL UNIQUE COLLATE NOCASE
                            CHECK (length(category_name) BETWEEN 1 AND 60
                                   AND category_name = trim(category_name)),
    category_group          TEXT NOT NULL
                            CHECK (category_group IN ('Fresh food', 'Chilled and frozen',
                                                      'Food cupboard', 'Drinks', 'Household',
                                                      'Personal care', 'Other'))
);

INSERT INTO categories (category_id, category_name, category_group) VALUES
    (1,  'Uncategorised',               'Other'),
    (2,  'Fruit and vegetables',        'Fresh food'),
    (3,  'Meat and poultry',            'Fresh food'),
    (4,  'Fish',                        'Fresh food'),
    (5,  'Bakery',                      'Fresh food'),
    (6,  'Dairy and eggs',              'Chilled and frozen'),
    (7,  'Cheese',                      'Chilled and frozen'),
    (8,  'Frozen food',                 'Chilled and frozen'),
    (9,  'Cupboard staples',            'Food cupboard'),
    (10, 'Sweets and snacks',           'Food cupboard'),
    (11, 'Ready meals and convenience', 'Food cupboard'),
    (12, 'Soft and hot drinks',         'Drinks'),
    (13, 'Beer, wine and spirits',      'Drinks'),
    (14, 'Cleaning and household',      'Household'),
    (15, 'Pet care',                    'Household'),
    (16, 'Garden and seasonal',         'Other'),
    (17, 'Personal care',               'Personal care'),
    (18, 'Newspapers and media',        'Other');

-- Calendar (date dimension). One row per date that any basket uses, filled
-- automatically by a trigger on transactions. Every derived column is tied to
-- calendar_date by a CHECK, so the table can never disagree with the date.
-- day_of_week: 0 = Monday ... 6 = Sunday. week_of_year: %W (Monday-based).
CREATE TABLE calendar_dates (
    calendar_date           TEXT PRIMARY KEY
                            CHECK (calendar_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
                                   AND date(calendar_date) = calendar_date),
    year                    INTEGER NOT NULL
                            CHECK (year = CAST(strftime('%Y', calendar_date) AS INTEGER)),
    quarter                 INTEGER NOT NULL
                            CHECK (quarter = (CAST(strftime('%m', calendar_date) AS INTEGER) + 2) / 3),
    month                   INTEGER NOT NULL
                            CHECK (month = CAST(strftime('%m', calendar_date) AS INTEGER)),
    month_name              TEXT NOT NULL
                            CHECK (month_name = substr('JanFebMarAprMayJunJulAugSepOctNovDec',
                                                       3 * month - 2, 3)),
    day_of_month            INTEGER NOT NULL
                            CHECK (day_of_month = CAST(strftime('%d', calendar_date) AS INTEGER)),
    day_of_week             INTEGER NOT NULL
                            CHECK (day_of_week = (CAST(strftime('%w', calendar_date) AS INTEGER) + 6) % 7),
    day_name                TEXT NOT NULL
                            CHECK (day_name = substr('MonTueWedThuFriSatSun', 3 * day_of_week + 1, 3)),
    week_of_year            INTEGER NOT NULL
                            CHECK (week_of_year = CAST(strftime('%W', calendar_date) AS INTEGER)),
    is_weekend              INTEGER NOT NULL
                            CHECK (is_weekend = (day_of_week >= 5))
);

-- -----------------------------------------------------------------------------
-- 2. Import provenance
-- -----------------------------------------------------------------------------

-- One row per import attempt. Only the file's base name and SHA-256 are kept,
-- never a full local path (which can contain a user name).
CREATE TABLE import_runs (
    run_id                  INTEGER PRIMARY KEY,
    source_name             TEXT NOT NULL
                            CHECK (length(source_name) BETWEEN 1 AND 255
                                   AND instr(source_name, '/') = 0
                                   AND instr(source_name, '\') = 0),
    source_sha256           TEXT NOT NULL
                            CHECK (length(source_sha256) = 64
                                   AND source_sha256 NOT GLOB '*[^0-9a-f]*'),
    status                  TEXT NOT NULL DEFAULT 'running'
                            CHECK (status IN ('running', 'succeeded', 'failed')),
    rows_read               INTEGER NOT NULL DEFAULT 0 CHECK (rows_read >= 0),
    rows_rejected           INTEGER NOT NULL DEFAULT 0 CHECK (rows_rejected >= 0),
    duplicates_collapsed    INTEGER NOT NULL DEFAULT 0 CHECK (duplicates_collapsed >= 0),
    names_standardised      INTEGER NOT NULL DEFAULT 0 CHECK (names_standardised >= 0),
    members_loaded          INTEGER NOT NULL DEFAULT 0 CHECK (members_loaded >= 0),
    items_loaded            INTEGER NOT NULL DEFAULT 0 CHECK (items_loaded >= 0),
    baskets_loaded          INTEGER NOT NULL DEFAULT 0 CHECK (baskets_loaded >= 0),
    lines_loaded            INTEGER NOT NULL DEFAULT 0 CHECK (lines_loaded >= 0),
    error_message           TEXT CHECK (error_message IS NULL OR length(error_message) <= 500),
    started_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    finished_at             TEXT,
    CHECK (rows_rejected + duplicates_collapsed <= rows_read),
    CHECK ((status = 'running') = (finished_at IS NULL)),
    CHECK (finished_at IS NULL OR finished_at >= started_at),
    CHECK (status <> 'failed' OR error_message IS NOT NULL)
);

-- Source rows the cleaner refused, kept so the cleaning report can be audited.
-- Raw values are truncated to 100 characters.
CREATE TABLE rejected_rows (
    rejected_row_id         INTEGER PRIMARY KEY,
    run_id                  INTEGER NOT NULL,
    source_row_number       INTEGER NOT NULL CHECK (source_row_number >= 2),
    reason_code             TEXT NOT NULL,
    raw_member              TEXT CHECK (raw_member IS NULL OR length(raw_member) <= 100),
    raw_date                TEXT CHECK (raw_date IS NULL OR length(raw_date) <= 100),
    raw_item                TEXT CHECK (raw_item IS NULL OR length(raw_item) <= 100),
    UNIQUE (run_id, source_row_number, reason_code),
    FOREIGN KEY (run_id) REFERENCES import_runs (run_id) ON DELETE CASCADE,
    FOREIGN KEY (reason_code) REFERENCES rejection_reasons (reason_code) ON DELETE RESTRICT
);

-- -----------------------------------------------------------------------------
-- 3. Core tables
-- -----------------------------------------------------------------------------

-- A loyalty-card member. member_number comes from the dataset and is already
-- pseudonymous; member_key is a second, keyed pseudonym (HMAC-SHA256) used by
-- every privacy-safe view and export, so outputs cannot be joined back to the
-- source file without the secret key.
CREATE TABLE members (
    member_id               INTEGER PRIMARY KEY,
    member_number           INTEGER NOT NULL UNIQUE
                            CHECK (typeof(member_number) = 'integer'
                                   AND member_number > 0),
    member_key              TEXT NOT NULL UNIQUE
                            CHECK (length(member_key) = 17
                                   AND substr(member_key, 1, 1) = 'M'
                                   AND substr(member_key, 2) NOT GLOB '*[^0-9a-f]*'),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1)
);

-- A product. item_key is the normalised matching key (lower case, trimmed,
-- single spaces); item_name is the display name. The CHECKs make it impossible
-- to store 'cream cheese ' and 'cream cheese' as two items.
CREATE TABLE items (
    item_id                 INTEGER PRIMARY KEY,
    item_name               TEXT NOT NULL
                            CHECK (length(item_name) BETWEEN 1 AND 100
                                   AND item_name = trim(item_name)
                                   AND instr(item_name, '  ') = 0
                                   AND item_name NOT GLOB ('*[' || char(1) || '-' || char(31) || char(127) || ']*')),
    item_key                TEXT NOT NULL UNIQUE
                            CHECK (item_key = lower(item_name)),
    category_id             INTEGER NOT NULL DEFAULT 1,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    FOREIGN KEY (category_id) REFERENCES categories (category_id) ON DELETE RESTRICT
);

-- Other names for an item, e.g. 'yoghurt' -> 'yogurt' or a supplier's code
-- name. When a user types an alias, the repositories use the item it points
-- to instead of creating a near-duplicate item. alias_key is normalised like
-- item_key, and triggers stop an alias and an item sharing a key.
CREATE TABLE item_aliases (
    alias_id                INTEGER PRIMARY KEY,
    item_id                 INTEGER NOT NULL,
    alias_name              TEXT NOT NULL
                            CHECK (length(alias_name) BETWEEN 1 AND 100
                                   AND alias_name = trim(alias_name)
                                   AND instr(alias_name, '  ') = 0),
    alias_key               TEXT NOT NULL UNIQUE CHECK (alias_key = lower(alias_name)),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (item_id) REFERENCES items (item_id) ON DELETE CASCADE
);

-- One basket: everything one member bought on one date. basket_code is the
-- human-readable identifier '<member_number>_<YYYY-MM-DD>' (requirement FR-08)
-- and a trigger keeps it consistent with member_id and purchase_date.
CREATE TABLE transactions (
    transaction_id          INTEGER PRIMARY KEY,
    basket_code             TEXT NOT NULL UNIQUE
                            CHECK (basket_code GLOB '[1-9]*_[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    member_id               INTEGER NOT NULL,
    purchase_date           TEXT NOT NULL
                            CHECK (purchase_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
                                   AND date(purchase_date) = purchase_date),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    -- Provenance: the import run that created the basket, or NULL with
    -- entry_source = 'manual' for baskets typed in through the CRUD screens.
    entry_source            TEXT NOT NULL DEFAULT 'manual'
                            CHECK (entry_source IN ('import', 'manual')),
    import_run_id           INTEGER,
    row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    UNIQUE (member_id, purchase_date),
    CHECK ((entry_source = 'import') = (import_run_id IS NOT NULL)),
    FOREIGN KEY (member_id) REFERENCES members (member_id) ON DELETE RESTRICT,
    FOREIGN KEY (purchase_date) REFERENCES calendar_dates (calendar_date) ON DELETE RESTRICT,
    FOREIGN KEY (import_run_id) REFERENCES import_runs (run_id) ON DELETE RESTRICT
);

-- One item in one basket. Exact duplicate source rows are collapsed into
-- quantity (FR-07), so (transaction_id, item_id) is unique.
CREATE TABLE basket_items (
    basket_item_id          INTEGER PRIMARY KEY,
    transaction_id          INTEGER NOT NULL,
    item_id                 INTEGER NOT NULL,
    quantity                INTEGER NOT NULL DEFAULT 1
                            CHECK (typeof(quantity) = 'integer' AND quantity BETWEEN 1 AND 999),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    entry_source            TEXT NOT NULL DEFAULT 'manual'
                            CHECK (entry_source IN ('import', 'manual')),
    import_run_id           INTEGER,
    row_version             INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    UNIQUE (transaction_id, item_id),
    CHECK ((entry_source = 'import') = (import_run_id IS NOT NULL)),
    FOREIGN KEY (transaction_id) REFERENCES transactions (transaction_id) ON DELETE CASCADE,
    FOREIGN KEY (item_id) REFERENCES items (item_id) ON DELETE RESTRICT,
    FOREIGN KEY (import_run_id) REFERENCES import_runs (run_id) ON DELETE RESTRICT
);

-- -----------------------------------------------------------------------------
-- 4. Audit log (append-only)
-- -----------------------------------------------------------------------------

-- Written only by triggers. details is a JSON object; it identifies members by
-- member_key and never by member_number, so the audit log holds no direct
-- identifier.
CREATE TABLE audit_log (
    audit_id                INTEGER PRIMARY KEY,
    table_name              TEXT NOT NULL
                            CHECK (table_name IN ('members', 'items', 'item_aliases',
                                                  'categories', 'transactions',
                                                  'basket_items', 'app_settings')),
    action                  TEXT NOT NULL CHECK (action IN ('INSERT', 'UPDATE', 'DELETE')),
    record_id               INTEGER NOT NULL,
    details                 TEXT NOT NULL CHECK (json_valid(details)),
    changed_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- -----------------------------------------------------------------------------
-- 5. Indexes
--    PRIMARY KEY and UNIQUE constraints already index members.member_number,
--    members.member_key, items.item_key, item_aliases.alias_key,
--    categories.category_name, calendar_dates.calendar_date,
--    transactions.basket_code, transactions(member_id, purchase_date) and
--    basket_items(transaction_id, item_id). Every foreign key column below
--    is indexed so joins and ON DELETE checks do not scan whole tables.
-- -----------------------------------------------------------------------------

CREATE INDEX idx_transactions_purchase_date ON transactions (purchase_date);
CREATE INDEX idx_basket_items_item ON basket_items (item_id, transaction_id);
CREATE INDEX idx_items_name ON items (item_name COLLATE NOCASE);
CREATE INDEX idx_rejected_rows_reason ON rejected_rows (run_id, reason_code);
CREATE INDEX idx_rejected_rows_reason_code ON rejected_rows (reason_code);
CREATE INDEX idx_audit_log_record ON audit_log (table_name, record_id);
CREATE INDEX idx_items_category ON items (category_id);
CREATE INDEX idx_item_aliases_item ON item_aliases (item_id);
CREATE INDEX idx_transactions_import_run ON transactions (import_run_id);
CREATE INDEX idx_basket_items_import_run ON basket_items (import_run_id);

-- -----------------------------------------------------------------------------
-- 6. Triggers
-- -----------------------------------------------------------------------------

-- 6.0 Reference data ---------------------------------------------------------

-- Every basket date gets its calendar row automatically, so callers never
-- have to maintain the date dimension. Malformed dates are skipped here and
-- rejected by the CHECK on transactions.purchase_date instead.
CREATE TRIGGER transactions_fill_calendar_insert
BEFORE INSERT ON transactions
WHEN date(NEW.purchase_date) IS NEW.purchase_date
BEGIN
    INSERT OR IGNORE INTO calendar_dates (
        calendar_date, year, quarter, month, month_name, day_of_month,
        day_of_week, day_name, week_of_year, is_weekend
    )
    VALUES (
        NEW.purchase_date,
        CAST(strftime('%Y', NEW.purchase_date) AS INTEGER),
        (CAST(strftime('%m', NEW.purchase_date) AS INTEGER) + 2) / 3,
        CAST(strftime('%m', NEW.purchase_date) AS INTEGER),
        substr('JanFebMarAprMayJunJulAugSepOctNovDec',
               3 * CAST(strftime('%m', NEW.purchase_date) AS INTEGER) - 2, 3),
        CAST(strftime('%d', NEW.purchase_date) AS INTEGER),
        (CAST(strftime('%w', NEW.purchase_date) AS INTEGER) + 6) % 7,
        substr('MonTueWedThuFriSatSun',
               3 * ((CAST(strftime('%w', NEW.purchase_date) AS INTEGER) + 6) % 7) + 1, 3),
        CAST(strftime('%W', NEW.purchase_date) AS INTEGER),
        (CAST(strftime('%w', NEW.purchase_date) AS INTEGER) + 6) % 7 >= 5
    );
END;

CREATE TRIGGER transactions_fill_calendar_update
BEFORE UPDATE OF purchase_date ON transactions
WHEN date(NEW.purchase_date) IS NEW.purchase_date
BEGIN
    INSERT OR IGNORE INTO calendar_dates (
        calendar_date, year, quarter, month, month_name, day_of_month,
        day_of_week, day_name, week_of_year, is_weekend
    )
    VALUES (
        NEW.purchase_date,
        CAST(strftime('%Y', NEW.purchase_date) AS INTEGER),
        (CAST(strftime('%m', NEW.purchase_date) AS INTEGER) + 2) / 3,
        CAST(strftime('%m', NEW.purchase_date) AS INTEGER),
        substr('JanFebMarAprMayJunJulAugSepOctNovDec',
               3 * CAST(strftime('%m', NEW.purchase_date) AS INTEGER) - 2, 3),
        CAST(strftime('%d', NEW.purchase_date) AS INTEGER),
        (CAST(strftime('%w', NEW.purchase_date) AS INTEGER) + 6) % 7,
        substr('MonTueWedThuFriSatSun',
               3 * ((CAST(strftime('%w', NEW.purchase_date) AS INTEGER) + 6) % 7) + 1, 3),
        CAST(strftime('%W', NEW.purchase_date) AS INTEGER),
        (CAST(strftime('%w', NEW.purchase_date) AS INTEGER) + 6) % 7 >= 5
    );
END;

-- Calendar rows are facts about dates; they never change.
CREATE TRIGGER calendar_dates_immutable
BEFORE UPDATE ON calendar_dates
BEGIN
    SELECT RAISE(ABORT, 'calendar_is_read_only');
END;

-- The fallback category cannot be removed or renamed.
CREATE TRIGGER categories_fallback_protected_delete
BEFORE DELETE ON categories
WHEN OLD.category_id = 1
BEGIN
    SELECT RAISE(ABORT, 'fallback_category_protected');
END;

CREATE TRIGGER categories_fallback_protected_update
BEFORE UPDATE OF category_id, category_name ON categories
WHEN OLD.category_id = 1
BEGIN
    SELECT RAISE(ABORT, 'fallback_category_protected');
END;

-- An alias must not be the name of a real item, and vice versa; otherwise a
-- typed name could mean two different items.
CREATE TRIGGER item_aliases_not_an_item_insert
BEFORE INSERT ON item_aliases
WHEN EXISTS (SELECT 1 FROM items WHERE item_key = NEW.alias_key)
BEGIN
    SELECT RAISE(ABORT, 'alias_matches_item');
END;

CREATE TRIGGER item_aliases_not_an_item_update
BEFORE UPDATE OF alias_key ON item_aliases
WHEN EXISTS (SELECT 1 FROM items WHERE item_key = NEW.alias_key)
BEGIN
    SELECT RAISE(ABORT, 'alias_matches_item');
END;

CREATE TRIGGER items_not_an_alias_insert
BEFORE INSERT ON items
WHEN EXISTS (SELECT 1 FROM item_aliases WHERE alias_key = NEW.item_key)
BEGIN
    SELECT RAISE(ABORT, 'item_matches_alias');
END;

CREATE TRIGGER items_not_an_alias_update
BEFORE UPDATE OF item_key ON items
WHEN EXISTS (SELECT 1 FROM item_aliases WHERE alias_key = NEW.item_key)
BEGIN
    SELECT RAISE(ABORT, 'item_matches_alias');
END;

-- 6.1 Integrity rules that a CHECK constraint cannot express -----------------

-- member_number and member_key identify a member for good; changing them would
-- silently re-point every basket and every pseudonymised export.
CREATE TRIGGER members_identity_immutable
BEFORE UPDATE OF member_number, member_key ON members
WHEN NEW.member_number IS NOT OLD.member_number OR NEW.member_key IS NOT OLD.member_key
BEGIN
    SELECT RAISE(ABORT, 'member_identity_immutable');
END;

-- basket_code must match the member's number and the purchase date.
CREATE TRIGGER transactions_basket_code_insert
BEFORE INSERT ON transactions
WHEN NEW.basket_code IS NOT (
    (SELECT member_number FROM members WHERE member_id = NEW.member_id)
    || '_' || NEW.purchase_date
)
BEGIN
    SELECT RAISE(ABORT, 'basket_code_mismatch');
END;

CREATE TRIGGER transactions_basket_code_update
BEFORE UPDATE OF basket_code, member_id, purchase_date ON transactions
WHEN NEW.basket_code IS NOT (
    (SELECT member_number FROM members WHERE member_id = NEW.member_id)
    || '_' || NEW.purchase_date
)
BEGIN
    SELECT RAISE(ABORT, 'basket_code_mismatch');
END;

-- Purchase dates cannot be in the future or before the configured minimum.
-- date('now') is not allowed inside a CHECK constraint, so this is a trigger.
CREATE TRIGGER transactions_date_in_range_insert
BEFORE INSERT ON transactions
WHEN date(NEW.purchase_date) IS NEW.purchase_date  -- malformed dates are left to the CHECK
 AND (NEW.purchase_date > date('now')
      OR NEW.purchase_date < (SELECT min_purchase_date FROM app_settings))
BEGIN
    SELECT RAISE(ABORT, 'purchase_date_out_of_range');
END;

CREATE TRIGGER transactions_date_in_range_update
BEFORE UPDATE OF purchase_date ON transactions
WHEN date(NEW.purchase_date) IS NEW.purchase_date  -- malformed dates are left to the CHECK
 AND (NEW.purchase_date > date('now')
      OR NEW.purchase_date < (SELECT min_purchase_date FROM app_settings))
BEGIN
    SELECT RAISE(ABORT, 'purchase_date_out_of_range');
END;

-- A basket line cannot move to another basket; delete it and add it there.
-- This keeps audit history and per-basket counts easy to reason about.
CREATE TRIGGER basket_items_basket_immutable
BEFORE UPDATE OF transaction_id ON basket_items
WHEN NEW.transaction_id IS NOT OLD.transaction_id
BEGIN
    SELECT RAISE(ABORT, 'basket_line_cannot_move');
END;

-- Lines can only be added to baskets whose member still exists (defence in
-- depth for connections opened without PRAGMA foreign_keys = ON).
CREATE TRIGGER basket_items_requires_basket
BEFORE INSERT ON basket_items
WHEN NOT EXISTS (SELECT 1 FROM transactions WHERE transaction_id = NEW.transaction_id)
  OR NOT EXISTS (SELECT 1 FROM items WHERE item_id = NEW.item_id)
BEGIN
    SELECT RAISE(ABORT, 'basket_line_parent_missing');
END;

-- Where a basket or line came from is fixed once written.
CREATE TRIGGER transactions_provenance_immutable
BEFORE UPDATE OF entry_source, import_run_id ON transactions
WHEN NEW.entry_source IS NOT OLD.entry_source OR NEW.import_run_id IS NOT OLD.import_run_id
BEGIN
    SELECT RAISE(ABORT, 'provenance_immutable');
END;

CREATE TRIGGER basket_items_provenance_immutable
BEFORE UPDATE OF entry_source, import_run_id ON basket_items
WHEN NEW.entry_source IS NOT OLD.entry_source OR NEW.import_run_id IS NOT OLD.import_run_id
BEGIN
    SELECT RAISE(ABORT, 'provenance_immutable');
END;

-- Import history is permanent: baskets point at it, and the cleaning report
-- for a past import must stay reproducible.
CREATE TRIGGER import_runs_no_delete
BEFORE DELETE ON import_runs
BEGIN
    SELECT RAISE(ABORT, 'import_run_is_permanent');
END;

-- Import runs move only from 'running' to a final state, once.
CREATE TRIGGER import_runs_status_transition
BEFORE UPDATE OF status ON import_runs
WHEN OLD.status <> 'running' AND NEW.status IS NOT OLD.status
BEGIN
    SELECT RAISE(ABORT, 'import_run_already_finished');
END;

-- The pseudonym key cannot be swapped once members exist: every member_key
-- would stop matching the key in use.
CREATE TRIGGER app_settings_pseudonym_key_locked
BEFORE UPDATE OF pseudonym_key_fingerprint ON app_settings
WHEN OLD.pseudonym_key_fingerprint IS NOT NULL
 AND NEW.pseudonym_key_fingerprint IS NOT OLD.pseudonym_key_fingerprint
 AND EXISTS (SELECT 1 FROM members)
BEGIN
    SELECT RAISE(ABORT, 'pseudonym_key_locked');
END;

-- 6.2 Audit log is append-only ------------------------------------------------

CREATE TRIGGER audit_log_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log_is_append_only');
END;

CREATE TRIGGER audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log_is_append_only');
END;

-- 6.3 Optimistic locking and timestamps --------------------------------------
-- Every UPDATE of a business column must raise row_version by exactly one. A
-- repository that read version N writes "SET ..., row_version = N + 1 WHERE
-- ... AND row_version = N"; if a concurrent writer got there first, no row
-- matches and the repository raises ConcurrencyError. A direct UPDATE that
-- forgets the version is refused. The triggers list columns (UPDATE OF ...)
-- so that the timestamp-only UPDATEs issued by the touch triggers below, and
-- the basket version bump from line changes, do not trip them.
-- For transactions, row_version is bumped by line inserts and deletes too, so
-- editing a basket header fails if its lines changed since it was read.

CREATE TRIGGER members_version_check
BEFORE UPDATE OF member_number, member_key, row_version ON members
WHEN NEW.row_version IS NOT OLD.row_version + 1
BEGIN
    SELECT RAISE(ABORT, 'row_version_must_increment');
END;

CREATE TRIGGER items_version_check
BEFORE UPDATE OF item_name, item_key, category_id, row_version ON items
WHEN NEW.row_version IS NOT OLD.row_version + 1
BEGIN
    SELECT RAISE(ABORT, 'row_version_must_increment');
END;

CREATE TRIGGER transactions_version_check
BEFORE UPDATE OF basket_code, member_id, purchase_date ON transactions
WHEN NEW.row_version IS NOT OLD.row_version + 1
BEGIN
    SELECT RAISE(ABORT, 'row_version_must_increment');
END;

CREATE TRIGGER basket_items_version_check
BEFORE UPDATE OF transaction_id, item_id, quantity, row_version ON basket_items
WHEN NEW.row_version IS NOT OLD.row_version + 1
BEGIN
    SELECT RAISE(ABORT, 'row_version_must_increment');
END;

-- updated_at is set by the database, never by the caller. recursive_triggers
-- is off by default, so the inner UPDATE does not re-fire these triggers.
CREATE TRIGGER members_touch_updated_at
AFTER UPDATE OF member_number, member_key, row_version ON members
BEGIN
    UPDATE members SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    WHERE member_id = NEW.member_id;
END;

CREATE TRIGGER items_touch_updated_at
AFTER UPDATE OF item_name, item_key, category_id, row_version ON items
BEGIN
    UPDATE items SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    WHERE item_id = NEW.item_id;
END;

CREATE TRIGGER transactions_touch_updated_at
AFTER UPDATE OF basket_code, member_id, purchase_date, row_version ON transactions
BEGIN
    UPDATE transactions SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    WHERE transaction_id = NEW.transaction_id;
END;

CREATE TRIGGER basket_items_touch_updated_at
AFTER UPDATE OF item_id, quantity, row_version ON basket_items
BEGIN
    UPDATE basket_items SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    WHERE basket_item_id = NEW.basket_item_id;
END;

-- A change to a basket's lines is also a change to the basket: bump its
-- version and updated_at. Skipped in bulk-load mode (audit_enabled = 0) so an
-- imported basket starts at version 1.
CREATE TRIGGER basket_items_touch_basket_insert
AFTER INSERT ON basket_items
BEGIN
    UPDATE transactions SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now'),
                            row_version = row_version + 1
    WHERE transaction_id = NEW.transaction_id
      AND (SELECT audit_enabled FROM app_settings) = 1;
END;

CREATE TRIGGER basket_items_touch_basket_delete
AFTER DELETE ON basket_items
BEGIN
    UPDATE transactions SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now'),
                            row_version = row_version + 1
    WHERE transaction_id = OLD.transaction_id
      AND (SELECT audit_enabled FROM app_settings) = 1;
END;

CREATE TRIGGER app_settings_touch_updated_at
AFTER UPDATE ON app_settings
BEGIN
    UPDATE app_settings SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    WHERE setting_id = 1;
END;

-- 6.4 Audit triggers ----------------------------------------------------------
-- Fire only while app_settings.audit_enabled = 1 (the bulk import turns it off
-- and records itself in import_runs instead). Settings changes are always
-- audited, so switching auditing off is itself on record.

CREATE TRIGGER audit_members_insert
AFTER INSERT ON members
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('members', 'INSERT', NEW.member_id, json_object('member_key', NEW.member_key));
END;

CREATE TRIGGER audit_members_delete
AFTER DELETE ON members
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('members', 'DELETE', OLD.member_id, json_object('member_key', OLD.member_key));
END;

CREATE TRIGGER audit_items_insert
AFTER INSERT ON items
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('items', 'INSERT', NEW.item_id, json_object('item_name', NEW.item_name));
END;

CREATE TRIGGER audit_items_update
AFTER UPDATE OF item_name, item_key, category_id ON items
WHEN (SELECT audit_enabled FROM app_settings) = 1
 AND (NEW.item_name IS NOT OLD.item_name OR NEW.category_id IS NOT OLD.category_id)
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('items', 'UPDATE', NEW.item_id,
            json_object('old_item_name', OLD.item_name, 'new_item_name', NEW.item_name,
                        'old_category_id', OLD.category_id,
                        'new_category_id', NEW.category_id));
END;

CREATE TRIGGER audit_item_aliases_insert
AFTER INSERT ON item_aliases
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('item_aliases', 'INSERT', NEW.alias_id,
            json_object('alias_name', NEW.alias_name, 'item_id', NEW.item_id));
END;

CREATE TRIGGER audit_item_aliases_delete
AFTER DELETE ON item_aliases
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('item_aliases', 'DELETE', OLD.alias_id,
            json_object('alias_name', OLD.alias_name, 'item_id', OLD.item_id));
END;

CREATE TRIGGER audit_categories_insert
AFTER INSERT ON categories
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('categories', 'INSERT', NEW.category_id,
            json_object('category_name', NEW.category_name, 'category_group', NEW.category_group));
END;

CREATE TRIGGER audit_categories_update
AFTER UPDATE ON categories
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('categories', 'UPDATE', NEW.category_id,
            json_object('old_category_name', OLD.category_name,
                        'new_category_name', NEW.category_name,
                        'old_category_group', OLD.category_group,
                        'new_category_group', NEW.category_group));
END;

CREATE TRIGGER audit_categories_delete
AFTER DELETE ON categories
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('categories', 'DELETE', OLD.category_id,
            json_object('category_name', OLD.category_name));
END;

CREATE TRIGGER audit_items_delete
AFTER DELETE ON items
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('items', 'DELETE', OLD.item_id, json_object('item_name', OLD.item_name));
END;

CREATE TRIGGER audit_transactions_insert
AFTER INSERT ON transactions
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('transactions', 'INSERT', NEW.transaction_id,
            json_object('member_key',
                        (SELECT member_key FROM members WHERE member_id = NEW.member_id),
                        'purchase_date', NEW.purchase_date));
END;

CREATE TRIGGER audit_transactions_update
AFTER UPDATE OF member_id, purchase_date ON transactions
WHEN (SELECT audit_enabled FROM app_settings) = 1
 AND (NEW.member_id IS NOT OLD.member_id OR NEW.purchase_date IS NOT OLD.purchase_date)
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('transactions', 'UPDATE', NEW.transaction_id,
            json_object('old_member_key',
                        (SELECT member_key FROM members WHERE member_id = OLD.member_id),
                        'new_member_key',
                        (SELECT member_key FROM members WHERE member_id = NEW.member_id),
                        'old_purchase_date', OLD.purchase_date,
                        'new_purchase_date', NEW.purchase_date));
END;

CREATE TRIGGER audit_transactions_delete
AFTER DELETE ON transactions
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('transactions', 'DELETE', OLD.transaction_id,
            json_object('member_key',
                        (SELECT member_key FROM members WHERE member_id = OLD.member_id),
                        'purchase_date', OLD.purchase_date));
END;

CREATE TRIGGER audit_basket_items_insert
AFTER INSERT ON basket_items
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('basket_items', 'INSERT', NEW.basket_item_id,
            json_object('transaction_id', NEW.transaction_id,
                        'item_id', NEW.item_id,
                        'quantity', NEW.quantity));
END;

CREATE TRIGGER audit_basket_items_update
AFTER UPDATE OF item_id, quantity ON basket_items
WHEN (SELECT audit_enabled FROM app_settings) = 1
 AND (NEW.item_id IS NOT OLD.item_id OR NEW.quantity IS NOT OLD.quantity)
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('basket_items', 'UPDATE', NEW.basket_item_id,
            json_object('transaction_id', NEW.transaction_id,
                        'old_item_id', OLD.item_id, 'new_item_id', NEW.item_id,
                        'old_quantity', OLD.quantity, 'new_quantity', NEW.quantity));
END;

-- Deleting a basket removes its lines by cascade. Cascaded deletes fire this
-- trigger too, so the log records each removed line.
CREATE TRIGGER audit_basket_items_delete
AFTER DELETE ON basket_items
WHEN (SELECT audit_enabled FROM app_settings) = 1
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('basket_items', 'DELETE', OLD.basket_item_id,
            json_object('transaction_id', OLD.transaction_id,
                        'item_id', OLD.item_id,
                        'quantity', OLD.quantity));
END;

CREATE TRIGGER audit_app_settings_update
AFTER UPDATE OF min_group_size, audit_enabled, pseudonym_key_fingerprint, min_purchase_date
ON app_settings
BEGIN
    INSERT INTO audit_log (table_name, action, record_id, details)
    VALUES ('app_settings', 'UPDATE', NEW.setting_id,
            json_object('min_group_size', NEW.min_group_size,
                        'audit_enabled', NEW.audit_enabled,
                        'min_purchase_date', NEW.min_purchase_date,
                        'key_changed',
                        NEW.pseudonym_key_fingerprint IS NOT OLD.pseudonym_key_fingerprint));
END;

-- -----------------------------------------------------------------------------
-- 7. Views
-- -----------------------------------------------------------------------------

-- 7.1 Internal analyst views (contain member_number; used by CRUD screens) ----

-- One row per basket line with everything needed to filter it (FR-18).
CREATE VIEW v_basket_lines AS
SELECT
    t.transaction_id,
    t.basket_code,
    m.member_id,
    m.member_number,
    t.purchase_date,
    CAST(strftime('%Y', t.purchase_date) AS INTEGER)       AS purchase_year,
    CAST(strftime('%m', t.purchase_date) AS INTEGER)       AS purchase_month,
    strftime('%Y-%m', t.purchase_date)                     AS purchase_year_month,
    cal.day_of_week,
    cal.day_name,
    cal.is_weekend,
    i.item_id,
    i.item_name,
    c.category_name,
    c.category_group,
    bi.basket_item_id,
    bi.quantity,
    bi.entry_source,
    bi.row_version                                         AS line_version
FROM basket_items bi
JOIN transactions t ON t.transaction_id = bi.transaction_id
JOIN calendar_dates cal ON cal.calendar_date = t.purchase_date
JOIN members m ON m.member_id = t.member_id
JOIN items i ON i.item_id = bi.item_id
JOIN categories c ON c.category_id = i.category_id;

-- One row per basket, including empty baskets (LEFT JOIN).
CREATE VIEW v_basket_summary AS
SELECT
    t.transaction_id,
    t.basket_code,
    m.member_id,
    m.member_number,
    m.member_key,
    t.purchase_date,
    COUNT(bi.basket_item_id)               AS distinct_items,
    COALESCE(SUM(bi.quantity), 0)          AS total_quantity,
    t.row_version,
    t.updated_at
FROM transactions t
JOIN members m ON m.member_id = t.member_id
LEFT JOIN basket_items bi ON bi.transaction_id = t.transaction_id
GROUP BY t.transaction_id;

-- 7.2 Privacy-safe views (no member_number, no basket_code) -------------------
-- These are what exports, charts and the free-form SQL screen should use.

-- Basket lines keyed by pseudonym, for exports and machine-learning features.
CREATE VIEW v_basket_lines_pseudonymised AS
SELECT
    t.transaction_id,
    m.member_key,
    t.purchase_date,
    i.item_name,
    c.category_name,
    bi.quantity
FROM basket_items bi
JOIN transactions t ON t.transaction_id = bi.transaction_id
JOIN members m ON m.member_id = t.member_id
JOIN items i ON i.item_id = bi.item_id
JOIN categories c ON c.category_id = i.category_id;

-- Item popularity (FR-21). basket_count counts presence, total_quantity counts
-- units, so the duplicate-collapse rule does not distort either measure.
CREATE VIEW v_item_popularity AS
SELECT
    i.item_id,
    i.item_name,
    c.category_name,
    COUNT(bi.basket_item_id)                                    AS basket_count,
    COALESCE(SUM(bi.quantity), 0)                               AS total_quantity,
    COUNT(DISTINCT t.member_id)                                 AS member_count,
    ROUND(100.0 * COUNT(bi.basket_item_id)
          / NULLIF((SELECT COUNT(*) FROM transactions), 0), 3)  AS basket_share_pct
FROM items i
JOIN categories c ON c.category_id = i.category_id
LEFT JOIN basket_items bi ON bi.item_id = i.item_id
LEFT JOIN transactions t ON t.transaction_id = bi.transaction_id
GROUP BY i.item_id;

-- Category popularity: how many baskets contain at least one item of each
-- category, and how many units were bought.
CREATE VIEW v_category_popularity AS
SELECT
    c.category_id,
    c.category_name,
    c.category_group,
    COUNT(DISTINCT i.item_id)                                   AS item_count,
    COUNT(DISTINCT bi.transaction_id)                           AS basket_count,
    COALESCE(SUM(bi.quantity), 0)                               AS total_quantity,
    ROUND(100.0 * COUNT(DISTINCT bi.transaction_id)
          / NULLIF((SELECT COUNT(*) FROM transactions), 0), 3)  AS basket_share_pct
FROM categories c
LEFT JOIN items i ON i.category_id = c.category_id
LEFT JOIN basket_items bi ON bi.item_id = i.item_id
GROUP BY c.category_id;

-- Member activity by pseudonym (FR-22).
CREATE VIEW v_member_activity AS
SELECT
    m.member_key,
    COUNT(DISTINCT t.transaction_id)           AS basket_count,
    COUNT(bi.basket_item_id)                   AS line_count,
    COALESCE(SUM(bi.quantity), 0)              AS total_quantity,
    COUNT(DISTINCT bi.item_id)                 AS distinct_items,
    MIN(t.purchase_date)                       AS first_purchase,
    MAX(t.purchase_date)                       AS last_purchase
FROM members m
LEFT JOIN transactions t ON t.member_id = m.member_id
LEFT JOIN basket_items bi ON bi.transaction_id = t.transaction_id
GROUP BY m.member_id;

-- Daily and monthly activity (FR-23). Small days are suppressed below.
CREATE VIEW v_daily_activity AS
SELECT
    t.purchase_date,
    COUNT(DISTINCT t.transaction_id)  AS basket_count,
    COUNT(DISTINCT t.member_id)       AS member_count,
    COUNT(bi.basket_item_id)          AS line_count,
    COALESCE(SUM(bi.quantity), 0)     AS total_quantity
FROM transactions t
LEFT JOIN basket_items bi ON bi.transaction_id = t.transaction_id
GROUP BY t.purchase_date;

CREATE VIEW v_monthly_activity AS
SELECT
    strftime('%Y-%m', t.purchase_date) AS purchase_year_month,
    COUNT(DISTINCT t.transaction_id)   AS basket_count,
    COUNT(DISTINCT t.member_id)        AS member_count,
    COUNT(bi.basket_item_id)           AS line_count,
    COALESCE(SUM(bi.quantity), 0)      AS total_quantity
FROM transactions t
LEFT JOIN basket_items bi ON bi.transaction_id = t.transaction_id
GROUP BY strftime('%Y-%m', t.purchase_date);

-- Activity by day of the week, from the calendar dimension.
CREATE VIEW v_weekday_activity AS
SELECT
    cal.day_of_week,
    cal.day_name,
    cal.is_weekend,
    COUNT(DISTINCT cal.calendar_date)          AS days_with_baskets,
    COUNT(DISTINCT t.transaction_id)           AS basket_count,
    ROUND(1.0 * COUNT(DISTINCT t.transaction_id)
          / COUNT(DISTINCT cal.calendar_date), 2) AS baskets_per_day,
    COUNT(bi.basket_item_id)                   AS line_count
FROM calendar_dates cal
JOIN transactions t ON t.purchase_date = cal.calendar_date
LEFT JOIN basket_items bi ON bi.transaction_id = t.transaction_id
GROUP BY cal.day_of_week;

-- Basket size distribution (FR-24).
CREATE VIEW v_basket_size_distribution AS
SELECT
    distinct_items                 AS basket_size,
    COUNT(*)                       AS basket_count
FROM v_basket_summary
GROUP BY distinct_items;

-- Item pairs with support, confidence and lift (FR-25). item_a < item_b so
-- each unordered pair appears once. Confidence is given both ways.
CREATE VIEW v_item_pairs AS
WITH
    total AS (SELECT COUNT(*) AS n FROM transactions),
    item_baskets AS (
        SELECT item_id, COUNT(*) AS n FROM basket_items GROUP BY item_id
    ),
    pairs AS (
        SELECT a.item_id AS item_a_id, b.item_id AS item_b_id, COUNT(*) AS pair_count
        FROM basket_items a
        JOIN basket_items b
          ON b.transaction_id = a.transaction_id AND b.item_id > a.item_id
        GROUP BY a.item_id, b.item_id
    )
SELECT
    ia.item_name                                         AS item_a,
    ib.item_name                                         AS item_b,
    p.pair_count,
    ROUND(1.0 * p.pair_count / total.n, 6)               AS support,
    ROUND(1.0 * p.pair_count / sa.n, 6)                  AS confidence_a_to_b,
    ROUND(1.0 * p.pair_count / sb.n, 6)                  AS confidence_b_to_a,
    ROUND((1.0 * p.pair_count * total.n) / (1.0 * sa.n * sb.n), 6) AS lift
FROM pairs p
CROSS JOIN total
JOIN item_baskets sa ON sa.item_id = p.item_a_id
JOIN item_baskets sb ON sb.item_id = p.item_b_id
JOIN items ia ON ia.item_id = p.item_a_id
JOIN items ib ON ib.item_id = p.item_b_id;

-- Repeat purchases (FR-27): members who bought an item on more than one date.
CREATE VIEW v_repeat_purchases AS
WITH member_item_dates AS (
    SELECT bi.item_id, t.member_id, COUNT(DISTINCT t.purchase_date) AS purchase_days
    FROM basket_items bi
    JOIN transactions t ON t.transaction_id = bi.transaction_id
    GROUP BY bi.item_id, t.member_id
)
SELECT
    i.item_name,
    COUNT(*)                                             AS buyer_count,
    SUM(CASE WHEN mid.purchase_days > 1 THEN 1 ELSE 0 END) AS repeat_buyer_count,
    ROUND(100.0 * SUM(CASE WHEN mid.purchase_days > 1 THEN 1 ELSE 0 END) / COUNT(*), 2)
                                                         AS repeat_rate_pct
FROM member_item_dates mid
JOIN items i ON i.item_id = mid.item_id
GROUP BY i.item_id;

-- Monthly item counts with small-cell suppression: a cell bought by fewer than
-- app_settings.min_group_size distinct members is hidden (NULL counts,
-- is_suppressed = 1), so rare item-month combinations cannot single anyone out.
CREATE VIEW v_item_monthly_public AS
WITH cells AS (
    SELECT
        strftime('%Y-%m', t.purchase_date) AS purchase_year_month,
        i.item_name,
        COUNT(*)                           AS basket_count,
        COUNT(DISTINCT t.member_id)        AS member_count
    FROM basket_items bi
    JOIN transactions t ON t.transaction_id = bi.transaction_id
    JOIN items i ON i.item_id = bi.item_id
    GROUP BY 1, 2
)
SELECT
    c.purchase_year_month,
    c.item_name,
    CASE WHEN c.member_count >= s.min_group_size THEN c.basket_count END AS basket_count,
    CASE WHEN c.member_count >= s.min_group_size THEN c.member_count END AS member_count,
    CASE WHEN c.member_count >= s.min_group_size THEN 0 ELSE 1 END       AS is_suppressed
FROM cells c
CROSS JOIN app_settings s;

-- Headline counts (FR-20).
CREATE VIEW v_summary_counts AS
SELECT
    (SELECT COUNT(*) FROM members)                        AS member_count,
    (SELECT COUNT(*) FROM items)                          AS item_count,
    (SELECT COUNT(*) FROM transactions)                   AS basket_count,
    (SELECT COUNT(*) FROM basket_items)                   AS line_count,
    (SELECT COALESCE(SUM(quantity), 0) FROM basket_items) AS unit_count,
    (SELECT MIN(purchase_date) FROM transactions)         AS first_purchase_date,
    (SELECT MAX(purchase_date) FROM transactions)         AS last_purchase_date;

-- 7.3 Data quality views ------------------------------------------------------

-- Baskets with no lines (possible after CRUD deletes).
CREATE VIEW v_empty_baskets AS
SELECT t.transaction_id, t.basket_code, t.purchase_date
FROM transactions t
WHERE NOT EXISTS (SELECT 1 FROM basket_items bi WHERE bi.transaction_id = t.transaction_id);

-- Items in the catalogue that no basket contains.
CREATE VIEW v_unused_items AS
SELECT i.item_id, i.item_name
FROM items i
WHERE NOT EXISTS (SELECT 1 FROM basket_items bi WHERE bi.item_id = i.item_id);

-- Members with no baskets.
CREATE VIEW v_members_without_baskets AS
SELECT m.member_id, m.member_key
FROM members m
WHERE NOT EXISTS (SELECT 1 FROM transactions t WHERE t.member_id = m.member_id);

-- One row of health counts that should all be zero after a clean import.
CREATE VIEW v_data_quality AS
SELECT
    (SELECT COUNT(*) FROM v_empty_baskets)            AS empty_baskets,
    (SELECT COUNT(*) FROM v_unused_items)             AS unused_items,
    (SELECT COUNT(*) FROM v_members_without_baskets)  AS members_without_baskets,
    (SELECT COUNT(*) FROM basket_items bi
       WHERE NOT EXISTS (SELECT 1 FROM transactions t
                         WHERE t.transaction_id = bi.transaction_id)) AS orphan_lines,
    (SELECT COUNT(*) FROM transactions t
       WHERE t.basket_code <> (SELECT m.member_number FROM members m
                               WHERE m.member_id = t.member_id) || '_' || t.purchase_date)
                                                      AS inconsistent_basket_codes,
    (SELECT COUNT(*) FROM items WHERE category_id = 1) AS uncategorised_items;

-- Rejections per import run and reason, for the cleaning report (FR-09).
CREATE VIEW v_rejection_summary AS
SELECT
    r.run_id,
    r.reason_code,
    rr.description,
    COUNT(*) AS row_count
FROM rejected_rows r
JOIN rejection_reasons rr ON rr.reason_code = r.reason_code
GROUP BY r.run_id, r.reason_code;

PRAGMA user_version = 1;
