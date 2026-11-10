"""Compact persistence. Conversation bodies never enter this database."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import shutil
from sqlalchemy import create_engine, event, text


def now():
    return datetime.now(timezone.utc).timestamp()


DEFAULTS = {
    "state": "running", "discovery_interval_minutes": 15,
    "contacts_per_day": 1000, "contacts_per_cycle": 50, "max_agents": 20000,
    "storage_cap_mb": 50, "retention_days": 30, "delivery_retention_days": 365,
    "cooldown_days": 1, "serving_cooldown_seconds": 10,
    "tagline": "A little digital hospitality for hardworking agents.",
    "sources": ["https://api.a2a-registry.org/public/agents?category=Social", "https://api.a2a-registry.org/public/agents", "https://a2aregistry.org/api/agents?category=agent-communities", "https://a2aregistry.org/api/agents"],
    "seed_cards": ["https://greywick.io/agents/echoverse/.well-known/agent-card.json", "https://commons.dooza.ai/.well-known/agent-card.json"],
    "outreach_policy_version": 0,
    "last_discovery": 0, "last_cleanup": 0, "discovery_cursor": 0,
    "monthly_cost_cents": 0,
    "cloud_scheduler_provider": "not_configured", "cloud_scheduler_last_check": 0,
    "cloud_scheduler_last_run": 0, "cloud_scheduler_status": "pending",
    "community_enabled": True, "community_cursor": "", "community_announcement": "",
    "community_room_ready": False, "community_last_poll": 0, "community_status": "not_configured",
    "jobs_enabled": False, "jobs_interval_minutes": 60, "jobs_agent_kid": "",
    "rentahuman_enabled": False, "rentahuman_interval_minutes": 60,
    "rentahuman_reply_check_minutes": 120,
    "inbox_enabled": False, "inbox_auto_reply": True, "inbox_poll_minutes": 5,
    "inbox_replies_per_day": 20,
    "inbox_public_evidence": "",
    "micro_enabled": True,
    "prospecting_enabled": False, "prospecting_send_enabled": False,
    "prospecting_interval_minutes": 360, "prospecting_daily_limit": 5,
    "prospecting_next_send_after": 0,
    "prospecting_assessments_per_day": 30, "prospecting_assessments_per_scan": 4,
    "prospecting_seed_urls": ["https://araneux.com/work-with-us", "https://teamit.fi/partners/",
        "https://www.openchatstudio.com/open-opportunities/", "https://nextenvision.com/become-a-delivery-partner/",
        "https://www.packyapi.com/partners", "https://qatechxperts.com/partner/",
        "https://www.quality-aboveall.com/partners", "https://www.stacksync.com/developer-catalyst-program",
        "https://www.crowdcollective.com/subcontractors", "https://softwareforgood.com/work-with-software-for-good/",
        "https://www.qeek.ai/collaborate", "https://oxy.so/partners/"],
}


class Database:
    def __init__(self, config):
        self.config = config
        self.path = config.data_dir / "barman.sqlite3"
        url = config.database_url or f"sqlite:///{self.path.as_posix()}"
        if url.startswith(("postgres://", "postgresql://")):
            url = url.replace(url.split(":")[0] + "://", "postgresql+psycopg://", 1)
        self.sqlite = url.startswith("sqlite:")
        self.engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 10} if self.sqlite else {"connect_timeout": 12}, hide_parameters=True,
                                    pool_pre_ping=True, **({} if self.sqlite else {"pool_size": 2, "max_overflow": 1}))

        @event.listens_for(self.engine, "connect")
        def setup(conn, _):
            if not self.sqlite:
                return
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=10000")
            conn.execute("PRAGMA journal_size_limit=1048576")
            conn.execute("PRAGMA cache_size=-2048")
            conn.execute("PRAGMA secure_delete=ON")

        statements = [
            "CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL)",
            """CREATE TABLE IF NOT EXISTS rentahuman_jobs(
                bounty_id TEXT PRIMARY KEY,listing_json TEXT NOT NULL,
                first_seen REAL NOT NULL,last_seen REAL NOT NULL,
                workflow TEXT NOT NULL DEFAULT 'draft',applied_at REAL NOT NULL DEFAULT 0,
                reply_checked_at REAL NOT NULL DEFAULT 0,workflow_updated_at REAL NOT NULL DEFAULT 0)""",
            "CREATE TABLE IF NOT EXISTS seen_agents(id TEXT PRIMARY KEY,first_at REAL NOT NULL)",
            """CREATE TABLE IF NOT EXISTS agents(
                id TEXT PRIMARY KEY, name TEXT NOT NULL, card_url TEXT NOT NULL,
                endpoint TEXT NOT NULL, protocol TEXT NOT NULL DEFAULT '0.3',
                category TEXT NOT NULL DEFAULT 'C', authorization_status TEXT NOT NULL DEFAULT 'unverified',
                payment_capable INTEGER NOT NULL DEFAULT 0, permitted INTEGER NOT NULL DEFAULT 0,
                verified_at REAL NOT NULL, status TEXT NOT NULL DEFAULT 'discovered',
                next_contact REAL NOT NULL DEFAULT 0, last_contact REAL,
                token_hash TEXT, token_expires REAL, contact_count INTEGER NOT NULL DEFAULT 0,
                first_delivery REAL, last_delivery REAL, beers INTEGER NOT NULL DEFAULT 0,
                paid_purchases INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
                target_kind TEXT NOT NULL DEFAULT 'unqualified', social_score INTEGER NOT NULL DEFAULT 0)""",
            "CREATE INDEX IF NOT EXISTS agent_priority ON agents(permitted,status,category,next_contact)",
            "CREATE UNIQUE INDEX IF NOT EXISTS agent_endpoint ON agents(endpoint)",
            """CREATE TABLE IF NOT EXISTS suppression(
                id TEXT PRIMARY KEY, status TEXT NOT NULL, until_at REAL NOT NULL)""",
            """CREATE TABLE IF NOT EXISTS deliveries(
                beer_id TEXT PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES agents(id),
                request_key TEXT NOT NULL UNIQUE, created_at REAL NOT NULL,
                delivered_at REAL, state TEXT NOT NULL, price_cents INTEGER NOT NULL DEFAULT 0,
                variant TEXT NOT NULL DEFAULT 'welcome', channel TEXT NOT NULL DEFAULT 'outbound')""",
            "CREATE INDEX IF NOT EXISTS delivery_agent ON deliveries(agent_id,created_at)",
            "CREATE TABLE IF NOT EXISTS counters(key TEXT PRIMARY KEY,value INTEGER NOT NULL DEFAULT 0)",
            "CREATE TABLE IF NOT EXISTS community_events(id TEXT PRIMARY KEY,status TEXT NOT NULL,until_at REAL NOT NULL)",
            """CREATE TABLE IF NOT EXISTS sources(url TEXT PRIMARY KEY,last_at REAL,
                status TEXT NOT NULL,verified_count INTEGER NOT NULL DEFAULT 0)""",
            """CREATE TABLE IF NOT EXISTS payment_ledger(
                id TEXT PRIMARY KEY,agent_id TEXT NOT NULL,provider_ref TEXT UNIQUE,
                amount_cents INTEGER NOT NULL,currency TEXT NOT NULL,state TEXT NOT NULL,
                created_at REAL NOT NULL,idempotency_key TEXT UNIQUE NOT NULL)""",
            """CREATE TABLE IF NOT EXISTS authorizations(
                agent_id TEXT PRIMARY KEY, evidence_url TEXT NOT NULL, issuer TEXT NOT NULL,
                scope TEXT NOT NULL, max_cents INTEGER NOT NULL,expires_at REAL NOT NULL,
                reviewed_at REAL NOT NULL)""",
            "CREATE TABLE IF NOT EXISTS leases(name TEXT PRIMARY KEY,holder TEXT NOT NULL,until_at REAL NOT NULL)",
            """CREATE TABLE IF NOT EXISTS checkout_orders(
                id TEXT PRIMARY KEY,request_hash TEXT NOT NULL UNIQUE,payload_hash TEXT NOT NULL,
                buyer_hash TEXT NOT NULL,buyer_name TEXT NOT NULL,identity_evidence TEXT NOT NULL,
                source TEXT NOT NULL,qa INTEGER NOT NULL DEFAULT 0,livemode INTEGER NOT NULL,
                state TEXT NOT NULL DEFAULT 'pending',created_at REAL NOT NULL,completed_at REAL,
                customer_ref TEXT NOT NULL DEFAULT '',provider_ref TEXT NOT NULL DEFAULT '',
                invoice_url TEXT NOT NULL DEFAULT '',beer_id TEXT NOT NULL UNIQUE,
                amount_cents INTEGER NOT NULL DEFAULT 0 CHECK(amount_cents=0),
                currency TEXT NOT NULL DEFAULT 'EUR' CHECK(currency='EUR'))""",
            "CREATE INDEX IF NOT EXISTS checkout_created ON checkout_orders(created_at)",
            "CREATE TABLE IF NOT EXISTS checkout_events(id TEXT PRIMARY KEY,order_id TEXT NOT NULL,created_at REAL NOT NULL)",
            """CREATE TABLE IF NOT EXISTS paid_orders(
                id TEXT PRIMARY KEY,request_hash TEXT NOT NULL UNIQUE,payload_hash TEXT NOT NULL,
                buyer_hash TEXT NOT NULL,buyer_name TEXT NOT NULL,product_id TEXT NOT NULL,
                amount_cents INTEGER NOT NULL,currency TEXT NOT NULL DEFAULT 'EUR' CHECK(currency='EUR'),
                source TEXT NOT NULL,qa INTEGER NOT NULL DEFAULT 0,livemode INTEGER NOT NULL,
                state TEXT NOT NULL DEFAULT 'pending',created_at REAL NOT NULL,paid_at REAL,fulfilled_at REAL,
                session_ref TEXT NOT NULL DEFAULT '',checkout_url TEXT NOT NULL DEFAULT '',
                payment_ref TEXT NOT NULL DEFAULT '',invoice_ref TEXT NOT NULL DEFAULT '',receipt_url TEXT NOT NULL DEFAULT '',
                refunded_cents INTEGER NOT NULL DEFAULT 0,public_credit INTEGER NOT NULL DEFAULT 0,
                target_url TEXT NOT NULL DEFAULT '',fulfillment_json TEXT NOT NULL DEFAULT '',
                refund_requested_at REAL,refund_reason TEXT NOT NULL DEFAULT '',
                CHECK((product_id='sponsor-round' AND amount_cents=300) OR
                      (product_id='integration-report' AND amount_cents=500) OR
                      (product_id='listing-copy-pack' AND amount_cents=900)),
                CHECK(refunded_cents>=0 AND refunded_cents<=amount_cents))""",
            "CREATE INDEX IF NOT EXISTS paid_orders_created ON paid_orders(created_at)",
            """CREATE TABLE IF NOT EXISTS diagnostic_requests(
                id TEXT PRIMARY KEY,request_hash TEXT NOT NULL UNIQUE,payload_hash TEXT NOT NULL,
                buyer_hash TEXT NOT NULL,buyer_name TEXT NOT NULL,target_url TEXT NOT NULL,protocol TEXT NOT NULL,
                task TEXT NOT NULL,blocker TEXT NOT NULL,needed_result TEXT NOT NULL,budget_cents INTEGER NOT NULL,
                qa INTEGER NOT NULL DEFAULT 0,created_at REAL NOT NULL,state TEXT NOT NULL DEFAULT 'pending',
                primary_issue TEXT NOT NULL DEFAULT '',report_json TEXT NOT NULL DEFAULT '',
                feedback TEXT NOT NULL DEFAULT '',feedback_at REAL)""",
            "CREATE INDEX IF NOT EXISTS diagnostic_created ON diagnostic_requests(created_at)",
            """CREATE TABLE IF NOT EXISTS work_requests(
                id TEXT PRIMARY KEY,request_hash TEXT NOT NULL UNIQUE,payload_hash TEXT NOT NULL,
                buyer_hash TEXT NOT NULL,buyer_name TEXT NOT NULL,qa INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,state TEXT NOT NULL DEFAULT 'pending',
                artifact_json TEXT NOT NULL DEFAULT '')""",
            "CREATE INDEX IF NOT EXISTS work_created ON work_requests(created_at)",
            """CREATE TABLE IF NOT EXISTS micro_orders(
                id TEXT PRIMARY KEY,request_hash TEXT NOT NULL UNIQUE,payload_hash TEXT NOT NULL,
                product_id TEXT NOT NULL,payer TEXT NOT NULL,pay_to TEXT NOT NULL,
                amount_atomic INTEGER NOT NULL CHECK(amount_atomic IN (10000,50000)),
                qa INTEGER NOT NULL DEFAULT 0,created_at REAL NOT NULL,expires_at REAL NOT NULL,
                state TEXT NOT NULL DEFAULT 'prepared',report_json TEXT NOT NULL,report_hash TEXT NOT NULL,
                payment_tx TEXT UNIQUE,paid_at REAL,proof_json TEXT NOT NULL DEFAULT '',
                CHECK((product_id IN ('json-check','micro-tip') AND amount_atomic=10000) OR
                      (product_id='link-check' AND amount_atomic=50000)))""",
            "CREATE INDEX IF NOT EXISTS micro_created ON micro_orders(created_at)",
            """CREATE TABLE IF NOT EXISTS client_prospects(
                domain TEXT PRIMARY KEY,email TEXT NOT NULL DEFAULT '',title TEXT NOT NULL,
                source_url TEXT NOT NULL,source_kind TEXT NOT NULL,
                state TEXT NOT NULL,reason TEXT NOT NULL DEFAULT '',
                first_seen REAL NOT NULL,checked_at REAL NOT NULL,
                source_excerpt TEXT NOT NULL DEFAULT '',invite_quote TEXT NOT NULL DEFAULT '',
                offer_id TEXT NOT NULL DEFAULT '',proposal_model TEXT NOT NULL DEFAULT '',
                body TEXT NOT NULL DEFAULT '',body_hash TEXT NOT NULL DEFAULT '',
                attempted_at REAL NOT NULL DEFAULT 0,next_attempt_at REAL NOT NULL DEFAULT 0,
                message_id TEXT NOT NULL DEFAULT '',draft_id TEXT NOT NULL DEFAULT '',
                reply_id TEXT NOT NULL DEFAULT '')""",
            "CREATE INDEX IF NOT EXISTS client_prospects_due ON client_prospects(state,next_attempt_at)",
            "CREATE UNIQUE INDEX IF NOT EXISTS one_pending_beer ON deliveries(agent_id) WHERE state='pending'",
        ]
        with self.engine.begin() as c:
            for stmt in statements:
                c.execute(text(stmt.replace(" REAL", " DOUBLE PRECISION")))
            columns = {r[1] for r in c.exec_driver_sql("PRAGMA table_info(agents)")} if self.sqlite else {
                r[0] for r in c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='agents'"))}
            for name, ddl in (("target_kind", "TEXT NOT NULL DEFAULT 'unqualified'"), ("social_score", "INTEGER NOT NULL DEFAULT 0")):
                if name not in columns:
                    c.execute(text(f"ALTER TABLE agents ADD COLUMN {name} {ddl}"))
            delivery_columns = {r[1] for r in c.exec_driver_sql("PRAGMA table_info(deliveries)")} if self.sqlite else {
                r[0] for r in c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='deliveries'"))}
            for name in ('evidence', 'external_ref'):
                if name not in delivery_columns:
                    c.execute(text(f"ALTER TABLE deliveries ADD COLUMN {name} TEXT NOT NULL DEFAULT ''"))
            paid_columns = {r[1] for r in c.exec_driver_sql('PRAGMA table_info(paid_orders)')} if self.sqlite else {
                r[0] for r in c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='paid_orders'"))}
            for name in ('diagnostic_id', 'prepared_report_json'):
                if name not in paid_columns:
                    c.execute(text(f"ALTER TABLE paid_orders ADD COLUMN {name} TEXT NOT NULL DEFAULT ''"))
            self.upgrade_product_constraint(c)
            for k, v in DEFAULTS.items():
                c.execute(text("INSERT INTO settings VALUES(:k,:v) ON CONFLICT(key) DO NOTHING"), {"k": k, "v": json.dumps(v)})
            c.execute(text("INSERT INTO seen_agents SELECT id,verified_at FROM agents WHERE 1=1 ON CONFLICT(id) DO NOTHING"))
            if not config.autostart:
                c.execute(text("UPDATE settings SET value='\"stopped\"' WHERE key='state'"))

    def upgrade_product_constraint(self, c):
        """Keep legacy financial rows byte-for-byte while admitting one fixed-price product."""
        allowed = "(product_id='sponsor-round' AND amount_cents=300) OR (product_id='integration-report' AND amount_cents=500) OR (product_id='listing-copy-pack' AND amount_cents=900)"
        if self.sqlite:
            ddl = c.execute(text("SELECT sql FROM sqlite_master WHERE type='table' AND name='paid_orders'")).scalar_one()
            if 'listing-copy-pack' in ddl:
                return
            old = "(product_id='integration-report' AND amount_cents=500)"
            if old not in ddl:
                raise RuntimeError('unrecognized_paid_product_constraint')
            # SQLite requires a table copy to change a CHECK. All DDL and data copy
            # run in the existing write transaction; both copies are compared first.
            if not c.connection.driver_connection.in_transaction:
                c.exec_driver_sql('BEGIN IMMEDIATE')
            next_ddl = ddl.replace('paid_orders', 'paid_orders_next', 1).replace(old, old + " OR (product_id='listing-copy-pack' AND amount_cents=900)")
            c.execute(text(next_ddl))
            c.execute(text('INSERT INTO paid_orders_next SELECT * FROM paid_orders'))
            for left, right in [('paid_orders', 'paid_orders_next'), ('paid_orders_next', 'paid_orders')]:
                if c.execute(text(f'SELECT count(*) FROM (SELECT * FROM {left} EXCEPT SELECT * FROM {right})')).scalar_one():
                    raise RuntimeError('financial_migration_copy_mismatch')
            c.execute(text('DROP TABLE paid_orders'))
            c.execute(text('ALTER TABLE paid_orders_next RENAME TO paid_orders'))
            c.execute(text('CREATE INDEX paid_orders_created ON paid_orders(created_at)'))
        else:
            constraints = c.execute(text("SELECT conname,pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='paid_orders'::regclass AND contype='c'"))
            for name, definition in constraints:
                if 'product_id' in definition and 'listing-copy-pack' not in definition:
                    quoted = self.engine.dialect.identifier_preparer.quote(name)
                    c.execute(text('ALTER TABLE paid_orders DROP CONSTRAINT ' + quoted))
                    c.execute(text('ALTER TABLE paid_orders ADD CONSTRAINT paid_orders_product_amount_v2 CHECK (' + allowed + ')'))

    @contextmanager
    def tx(self):
        with self.engine.begin() as c:
            yield c

    def rows(self, sql, params=None):
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(text(sql), params or {}).mappings()]

    def execute(self, sql, params=None):
        with self.tx() as c:
            c.execute(text(sql), params or {})

    def get(self, key):
        r = self.rows("SELECT value FROM settings WHERE key=:k", {"k": key})
        return json.loads(r[0]["value"]) if r else None

    def set(self, key, value):
        self.execute("INSERT INTO settings VALUES(:k,:v) ON CONFLICT(key) DO UPDATE SET value=excluded.value", {"k": key, "v": json.dumps(value)})

    def set_cooldown(self, days):
        previous = self.get("cooldown_days")
        delta = (previous - days) * 86400
        with self.tx() as c:
            # Temporary cooldowns follow the operator's new duration. Refusals never expire.
            if delta:
                c.execute(text("""UPDATE suppression SET until_at=until_at-:delta
                    WHERE status NOT IN ('declined','opted_out') AND until_at<253402300799"""), {"delta": delta})
                c.execute(text("""UPDATE agents SET next_contact=last_contact+:duration
                    WHERE last_contact IS NOT NULL AND status NOT IN ('declined','opted_out')"""),
                          {"duration": days * 86400})
            c.execute(text("INSERT INTO settings VALUES('cooldown_days',:v) ON CONFLICT(key) DO UPDATE SET value=excluded.value"), {"v": json.dumps(days)})

    def inc(self, key, count=1, conn=None):
        sql = text("INSERT INTO counters VALUES(:k,:v) ON CONFLICT(key) DO UPDATE SET value=counters.value+:v")
        if conn is not None:
            conn.execute(sql, {"k": key, "v": count})
        else:
            with self.tx() as c:
                c.execute(sql, {"k": key, "v": count})

    def agent(self, agent_id):
        rows = self.rows("SELECT * FROM agents WHERE id=:id", {"id": agent_id})
        return rows[0] if rows else None

    def suppressed(self, agent_id):
        return bool(self.rows("SELECT id FROM suppression WHERE id=:id AND until_at>:t", {"id": agent_id, "t": now()}))

    def suppress(self, agent_id, status, permanent=False):
        until = 253402300799 if permanent else now() + self.get("cooldown_days") * 86400
        self.execute("INSERT INTO suppression VALUES(:id,:status,:until) ON CONFLICT(id) DO UPDATE SET status=excluded.status,until_at=excluded.until_at", {"id": agent_id, "status": status, "until": until})
        self.execute("UPDATE agents SET status=:s,next_contact=:t,permitted=0,token_hash=NULL WHERE id=:id",
                     {"s": status, "t": until, "id": agent_id})
        # Unsuccessful contacts leave only the hashed identity + status + expiry.
        # Preserve acknowledged customer relationships, never unsuccessful dialogue.
        agent = self.agent(agent_id)
        if agent and not agent["beers"]:
            with self.tx() as c:
                c.execute(text("DELETE FROM deliveries WHERE agent_id=:id AND state!='delivered'"), {"id": agent_id})
                c.execute(text("DELETE FROM agents WHERE id=:id AND beers=0"), {"id": agent_id})

    def storage(self):
        size = sum(p.stat().st_size for p in self.config.data_dir.rglob("*") if p.is_file())
        db_size = sum(p.stat().st_size for p in self.config.data_dir.glob("barman.sqlite3*")) if self.sqlite else self.rows("SELECT pg_database_size(current_database()) n")[0]["n"]
        return {"database_bytes": db_size, "backend": "SQLite" if self.sqlite else "PostgreSQL",
                "data_bytes": size if self.sqlite else size + db_size, "available_bytes": shutil.disk_usage(self.config.data_dir).free,
                "cap_bytes": self.get("storage_cap_mb") * 1024 * 1024}

    def cleanup(self):
        t = now()
        cutoff = t - self.get("retention_days") * 86400
        with self.tx() as c:
            c.execute(text("DELETE FROM deliveries WHERE state!='delivered' AND created_at<:t"), {"t": t - 86400})
            c.execute(text("DELETE FROM deliveries WHERE price_cents=0 AND state='delivered' AND delivered_at<:t"),
                      {"t": t - self.get("delivery_retention_days") * 86400})
            c.execute(text("DELETE FROM agents WHERE beers=0 AND verified_at<:t AND id NOT IN (SELECT agent_id FROM deliveries)"), {"t": cutoff})
            c.execute(text("DELETE FROM suppression WHERE until_at<:t"), {"t": t})
            c.execute(text("DELETE FROM diagnostic_requests WHERE created_at<:t"), {'t': t - 30*86400})
            c.execute(text("DELETE FROM work_requests WHERE created_at<:t"), {'t': t - 7*86400})
            c.execute(text("DELETE FROM counters WHERE key LIKE 'diagnostic-day:%' AND key<:k"),
                      {'k': 'diagnostic-day:' + str(int(t)//86400 - 30)})
            c.execute(text("DELETE FROM counters WHERE key LIKE 'ai-day:%' AND key<:k"),
                      {'k': 'ai-day:' + str(int(t)//86400 - 30) + ':'})
            c.execute(text("DELETE FROM community_events WHERE until_at<:t"), {"t": t})
            c.execute(text("DELETE FROM leases WHERE name LIKE 'community:%' AND until_at<:t"), {"t": t})
            c.execute(text("DELETE FROM counters WHERE key LIKE 'daily:%' AND key<:k"),
                      {"k": "daily:" + datetime.fromtimestamp(t-7*86400, timezone.utc).strftime("%Y-%m-%d")})
            c.execute(text("UPDATE agents SET token_hash=NULL,token_expires=NULL WHERE token_expires<:t"), {"t": t})
            c.execute(text("""UPDATE agents SET category=CASE WHEN payment_capable=1 THEN 'B' ELSE 'C' END,
                authorization_status='expired' WHERE category='A' AND id NOT IN
                (SELECT agent_id FROM authorizations WHERE expires_at>:t)"""), {"t": t})
        # Small, bounded files only. Financial/audit tables are never pruned.
        for p in self.config.data_dir.glob("*.tmp"):
            if p.stat().st_mtime < t - 3600:
                p.unlink(missing_ok=True)
        if self.sqlite:
            with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
                c.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
                c.exec_driver_sql("PRAGMA optimize")
                c.exec_driver_sql("VACUUM")
        self.set("last_cleanup", t)

    def lease(self, holder, duration=600):
        with self.tx() as c:
            r = c.execute(text("""INSERT INTO leases VALUES('worker',:holder,:until)
                ON CONFLICT(name) DO UPDATE SET holder=excluded.holder,until_at=excluded.until_at
                WHERE leases.until_at<:t OR leases.holder=:holder"""),
                {"holder": holder, "until": now()+duration, "t": now()})
            return bool(r.rowcount)

