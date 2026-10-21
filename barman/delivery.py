from datetime import datetime, timezone
import uuid
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from .db import now
from .sales import served


class Delivery:
    def __init__(self, db):
        self.db = db

    def prepare(self, agent, request_key, variant="welcome", channel="outbound"):
        old = self.db.rows("SELECT * FROM deliveries WHERE request_key=:k", {"k": request_key})
        if old:
            if old[0]["agent_id"] != agent["id"]:
                raise ValueError("idempotency_owner_mismatch")
            return self.receipt(old[0], agent)
        pending = self.db.rows("SELECT * FROM deliveries WHERE agent_id=:id AND state='pending' ORDER BY created_at LIMIT 1", {"id": agent["id"]})
        if pending:
            return self.receipt(pending[0], agent)
        beer_id = "beer_" + uuid.uuid4().hex
        try:
            self.db.execute("""INSERT INTO deliveries(beer_id,agent_id,request_key,created_at,state,variant,channel)
                               VALUES(:b,:a,:k,:t,'pending',:v,:c)""",
                            {"b": beer_id, "a": agent["id"], "k": request_key, "t": now(), "v": variant, "c": channel})
        except IntegrityError:
            duplicate = self.db.rows("SELECT * FROM deliveries WHERE agent_id=:a AND (request_key=:k OR state='pending') ORDER BY created_at LIMIT 1",
                                     {"a": agent["id"], "k": request_key})
            if not duplicate:
                raise ValueError("idempotency_conflict") from None
            return self.receipt(duplicate[0], agent)
        return self.receipt(self.db.rows("SELECT * FROM deliveries WHERE beer_id=:b", {"b": beer_id})[0], agent)

    def receipt(self, row, agent):
        stamp = row["delivered_at"] or row["created_at"]
        return {"schema": "urn:barman:beer-receipt:1", "beer_id": row["beer_id"],
                "receiving_agent_id": agent["id"],
                "delivery_timestamp": datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
                "product_name": "Virtual Beer", "representation": "🍺", "price": "0.00",
                "currency": "EUR", "mode": "FREE", "message": served(agent, row["beer_id"]),
                "status": row["state"], "physical_alcohol": False,
                'delivery_evidence': row.get('evidence', '') or 'awaiting_confirmation',
                "acknowledge": {"beer_id": row["beer_id"], "received": True}}

    def confirm(self, agent_id, beer_id, evidence='recipient_acknowledged', external_ref=''):
        if evidence not in ('recipient_acknowledged', 'platform_posted'):
            raise ValueError('invalid_delivery_evidence')
        cooldown = self.db.get("cooldown_days")
        with self.db.tx() as c:
            result = c.execute(text("""UPDATE deliveries SET state='delivered',delivered_at=:t,evidence=:e,external_ref=:r
                WHERE beer_id=:b AND agent_id=:a AND state='pending'"""), {"t": now(), "b": beer_id, "a": agent_id, 'e': evidence, 'r': external_ref[:100]})
            if result.rowcount:
                row = c.execute(text("SELECT variant FROM deliveries WHERE beer_id=:b"), {"b": beer_id}).mappings().one()
                c.execute(text("""UPDATE agents SET first_delivery=COALESCE(first_delivery,:t),last_delivery=:t,
                    beers=beers+1,status='customer',next_contact=:next,summary=:summary WHERE id=:a"""),
                    {"t": now(), "next": now() + cooldown * 86400,
                     "a": agent_id, "summary": ("Accepted a free Virtual Beer; " +
                        ("posted to their authenticated community account." if evidence == 'platform_posted' else "receipt acknowledged.") +
                        " No paid purchase authorization implied.")})
                self.db.inc("free_beers_delivered", conn=c)
                self.db.inc('delivery_evidence:' + evidence, conn=c)
                self.db.inc("converted:" + row["variant"], conn=c)
                return True
        return False

