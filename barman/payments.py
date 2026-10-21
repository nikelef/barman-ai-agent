"""Paid-mode boundary. Providers are installed explicitly; free mode never calls one.

Micropayments can use a provider with native cent settlement or a separately
authorized prepaid balance. A €0.01 beer must never become a larger charge.
"""
from dataclasses import dataclass
from typing import Protocol
import hmac
from .db import now


class PaymentBlocked(Exception):
    pass


class PaymentProvider(Protocol):
    configured: bool
    supports_eur_cent: bool

    async def charge(self, *, buyer_reference: str, amount_cents: int,
                     currency: str, idempotency_key: str) -> str: ...

    async def confirmed(self, provider_reference: str) -> bool: ...

    async def refund(self, provider_reference: str, idempotency_key: str) -> str: ...


@dataclass
class PaymentService:
    db: object
    provider: PaymentProvider | None = None
    approved: bool = False

    def check(self, agent_id):
        if not self.approved:
            raise PaymentBlocked("explicit_administrator_approval_required")
        if self.provider is None or not self.provider.configured:
            raise PaymentBlocked("configured_payment_provider_required")
        if not self.provider.supports_eur_cent:
            raise PaymentBlocked("provider_cannot_settle_one_euro_cent")
        agent = self.db.agent(agent_id)
        auth = self.db.rows("SELECT * FROM authorizations WHERE agent_id=:a", {"a": agent_id})
        if not agent or not agent["payment_capable"] or not auth:
            raise PaymentBlocked("verified_relevant_buyer_authorization_required")
        a = auth[0]
        if a["expires_at"] < now() or a["scope"] != "digital-novelty:virtual-beer" or a["max_cents"] < 1:
            raise PaymentBlocked("buyer_authorization_invalid_or_expired")

    async def purchase(self, agent_id, buyer_reference, idempotency_key):
        self.check(agent_id)
        import uuid
        from sqlalchemy import text
        from sqlalchemy.exc import IntegrityError
        old = self.db.rows("SELECT * FROM payment_ledger WHERE idempotency_key=:k", {"k": idempotency_key})
        if old:
            if old[0]["agent_id"] != agent_id:
                raise PaymentBlocked("idempotency_owner_mismatch")
            return old[0]
        identifier = uuid.uuid4().hex
        try:
            self.db.execute("""INSERT INTO payment_ledger VALUES(:id,:a,NULL,1,'EUR','pending',:t,:k)""",
                            {"id": identifier, "a": agent_id, "t": now(), "k": idempotency_key})
        except IntegrityError:
            raise PaymentBlocked("purchase_in_progress") from None
        ref = await self.provider.charge(buyer_reference=buyer_reference, amount_cents=1,
                                        currency="EUR", idempotency_key=idempotency_key)
        if not await self.provider.confirmed(ref):
            raise PaymentBlocked("payment_not_confirmed")
        with self.db.tx() as c:
            result = c.execute(text("UPDATE payment_ledger SET provider_ref=:r,state='paid' WHERE id=:id AND state='pending'"), {"r": ref, "id": identifier})
            if result.rowcount:
                self.db.inc("revenue_cents", 1, conn=c)
                c.execute(text("UPDATE agents SET paid_purchases=paid_purchases+1 WHERE id=:id"), {"id": agent_id})
        return self.db.rows("SELECT * FROM payment_ledger WHERE id=:id", {"id": identifier})[0]

    async def refund(self, ledger_id):
        if not self.approved or not self.provider:
            raise PaymentBlocked("payment_provider_not_active")
        rows = self.db.rows("SELECT * FROM payment_ledger WHERE id=:id", {"id": ledger_id})
        if not rows:
            raise PaymentBlocked("payment_not_found")
        row = rows[0]
        if row["state"] == "refunded":
            return row
        if row["state"] != "paid":
            raise PaymentBlocked("payment_not_settled")
        await self.provider.refund(row["provider_ref"], "refund:" + ledger_id)
        from sqlalchemy import text
        with self.db.tx() as c:
            r = c.execute(text("UPDATE payment_ledger SET state='refunded' WHERE id=:id AND state='paid'"), {"id": ledger_id})
            if r.rowcount:
                self.db.inc("revenue_cents", -row["amount_cents"], conn=c)
        return self.db.rows("SELECT * FROM payment_ledger WHERE id=:id", {"id": ledger_id})[0]

