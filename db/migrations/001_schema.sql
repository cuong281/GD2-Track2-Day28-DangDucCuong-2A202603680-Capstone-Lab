-- Schema nguồn (CRM/ERP) + serving. Idempotent: chạy lại không lỗi.
CREATE SCHEMA IF NOT EXISTS crm;
CREATE SCHEMA IF NOT EXISTS erp;
CREATE SCHEMA IF NOT EXISTS serving;

CREATE TABLE IF NOT EXISTS crm.accounts (
  id           text PRIMARY KEY CHECK (id ~ '^C-[0-9]+$'),
  display_name text   NOT NULL CHECK (length(trim(display_name)) > 0),
  region       text   NOT NULL,
  segment      text   NOT NULL CHECK (segment IN ('sme','mid','enterprise')),
  status       text   NOT NULL CHECK (status  IN ('active','paused','pending')),
  credit_vnd   bigint NOT NULL CHECK (credit_vnd >= 0),
  updated_at   timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS erp.orders (
  id         text PRIMARY KEY CHECK (id ~ '^O-[0-9]+$'),
  account_id text   NOT NULL REFERENCES crm.accounts(id),
  amount_vnd bigint NOT NULL CHECK (amount_vnd >= 0),
  status     text   NOT NULL CHECK (status IN ('draft','confirmed','paid')),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS erp.credit_requests (
  id              text PRIMARY KEY CHECK (id ~ '^R-[0-9]+$'),
  account_id      text   NOT NULL REFERENCES crm.accounts(id),
  requested_vnd   bigint NOT NULL CHECK (requested_vnd > 0),
  reason          text   NOT NULL,
  status          text   NOT NULL CHECK (status IN ('submitted','approved','rejected')),
  idempotency_key text   NOT NULL UNIQUE,
  updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS orders_account_idx ON erp.orders(account_id);
CREATE INDEX IF NOT EXISTS credit_requests_account_idx ON erp.credit_requests(account_id);

CREATE TABLE IF NOT EXISTS serving.account_features (
  account_id          text PRIMARY KEY,
  credit_vnd          bigint,
  confirmed_orders    integer,
  confirmed_total_vnd bigint,
  open_requests       integer,
  gold_version        bigint NOT NULL,
  published_at        timestamptz NOT NULL DEFAULT now()
);

-- Quyền tối thiểu
GRANT USAGE ON SCHEMA crm, erp TO cdc, agent_app;
GRANT SELECT ON ALL TABLES IN SCHEMA crm, erp TO cdc;
GRANT SELECT ON ALL TABLES IN SCHEMA crm, erp TO agent_app;
GRANT INSERT ON erp.credit_requests TO agent_app;          -- agent_app CHỈ được INSERT yêu cầu hạn mức
GRANT USAGE ON SCHEMA serving TO ingest, agent_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA serving TO ingest;
GRANT SELECT ON ALL TABLES IN SCHEMA serving TO agent_app;
GRANT CONNECT ON DATABASE capstone TO cdc, ingest, agent_app;

-- Publication cho Debezium
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_publication WHERE pubname='day28_publication') THEN
    CREATE PUBLICATION day28_publication FOR TABLE crm.accounts, erp.orders, erp.credit_requests;
  END IF;
END $$;
