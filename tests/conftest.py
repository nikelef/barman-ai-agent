import pytest
from barman.config import Config
from barman.db import Database
from barman.discovery import parse_card


@pytest.fixture
def config(tmp_path):
    c = Config(data_dir=tmp_path, autostart=False, admin_token="test-administrator-key-with-32-characters", database_url="",
               stripe_enabled=False, stripe_secret_key='', stripe_sandbox_secret_key='', stripe_sandbox_account_id='',
               stripe_account_id='', stripe_webhook_secret='', stripe_mode='test', openrouter_api_key='')
    c.prepare()
    return c


@pytest.fixture
def db(config):
    d = Database(config)
    yield d
    d.engine.dispose()


def card(name="Fixture Agent", consent=True, payment=None):
    c = {"name": name, "url": "https://fixture.example/a2a", "protocolVersion": "0.3.0",
         "skills": [{"id": "social", "name": "Fixture social endpoint"}],
         "capabilities": {"extensions": [{"uri": "urn:barman:free-hospitality:1",
             "params": {"allow_free_beer_offers": consent}}]}}
    if payment:
        c["payment"] = payment
    return c


@pytest.fixture
def agent(db):
    a = parse_card(card(), "https://fixture.example/.well-known/agent-card.json")
    db.execute("""INSERT INTO agents(id,name,card_url,endpoint,protocol,category,payment_capable,permitted,verified_at)
                  VALUES(:id,:name,:card_url,:endpoint,:protocol,:category,:payment_capable,:permitted,:verified_at)""", a)
    return db.agent(a["id"])

