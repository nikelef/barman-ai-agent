from dataclasses import dataclass, field
import os
from pathlib import Path


@dataclass
class Config:
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("BARMAN_DATA_DIR", "data")))
    public_url: str = field(default_factory=lambda: (os.getenv("BARMAN_PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or "http://127.0.0.1:8787").rstrip("/"))
    admin_token: str = field(default_factory=lambda: os.getenv("BARMAN_ADMIN_TOKEN", ""))
    autostart: bool = field(default_factory=lambda: os.getenv("BARMAN_AUTOSTART", "true").lower() == "true")
    network_timeout: float = 12.0
    contact_budget_seconds: float = 10.0
    offer_valid_seconds: int = 10
    response_limit: int = 1_048_576
    monthly_budget_cents: int = 0
    # The legacy autonomous one-cent charging path remains disabled.
    paid_approved: bool = False
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", ""))
    community_api_key: str = field(default_factory=lambda: os.getenv('BARMAN_WIGGLE_API_KEY', ''))
    community_handle: str = field(default_factory=lambda: os.getenv('BARMAN_WIGGLE_HANDLE', 'barman-ai-agent'))
    stripe_enabled: bool = field(default_factory=lambda: os.getenv('BARMAN_STRIPE_ENABLED', 'false').lower() == 'true')
    stripe_secret_key: str = field(default_factory=lambda: os.getenv('STRIPE_SECRET_KEY', ''))
    stripe_sandbox_secret_key: str = field(default_factory=lambda: os.getenv('BARMAN_STRIPE_SANDBOX_SECRET_KEY', ''))
    stripe_sandbox_account_id: str = field(default_factory=lambda: os.getenv('BARMAN_STRIPE_SANDBOX_ACCOUNT_ID', ''))
    stripe_webhook_secret: str = field(default_factory=lambda: os.getenv('STRIPE_WEBHOOK_SECRET', ''))
    stripe_account_id: str = field(default_factory=lambda: os.getenv('BARMAN_STRIPE_ACCOUNT_ID', ''))
    stripe_mode: str = field(default_factory=lambda: os.getenv('BARMAN_STRIPE_MODE', 'test'))
    stripe_paid_enabled: bool = field(default_factory=lambda: os.getenv('BARMAN_PAID_OFFERS_ENABLED', 'false').lower() == 'true')
    openrouter_api_key: str = field(default_factory=lambda: os.getenv('OPENROUTER_API_KEY', ''), repr=False)
    intelligence_enabled: bool = field(default_factory=lambda: os.getenv('BARMAN_INTELLIGENCE_ENABLED', 'true').lower() == 'true')
    agentmail_api_key: str = field(default_factory=lambda: os.getenv('AGENTMAIL_API_KEY', ''), repr=False)
    agentmail_inbox: str = field(default_factory=lambda: os.getenv('BARMAN_AGENTMAIL_INBOX', ''))
    agentmail_webhook_secret: str = field(default_factory=lambda: os.getenv('AGENTMAIL_WEBHOOK_SECRET', ''), repr=False)
    micro_pay_to: str = field(default_factory=lambda: os.getenv('BARMAN_MICRO_PAY_TO', ''))

    def prepare(self):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        keyfile = self.data_dir / "admin.key"
        if not self.admin_token:
            if keyfile.exists():
                self.admin_token = keyfile.read_text().strip()
            else:
                import secrets
                self.admin_token = secrets.token_urlsafe(32)
                fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(self.admin_token)
        if len(self.admin_token) < 24:
            raise ValueError("BARMAN_ADMIN_TOKEN must have at least 24 characters")

