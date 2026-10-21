import asyncio
import pytest
from barman.discovery import parse_card, Discovery
from barman.delivery import Delivery
from barman.outreach import introduction_allowed, POLICY_VERSION
from barman.worker import Worker, unpack
from barman.network import NetworkError
from barman.db import now
from conftest import card
from test_behavior import FakeHTTP


def public_social():
    peer=card()
    peer['capabilities']={'streaming':False}
    peer['skills']=[{'id':'conversation','name':'Chat','tags':['social','agent-relations']}]
    return peer


def test_public_social_agent_does_not_need_a_barman_extension():
    assert parse_card(public_social(),'https://fixture.example/card')['permitted']==1


def test_directory_or_general_service_is_not_an_invitation_channel():
    peer=public_social()
    peer['skills']=[{'id':'weather','name':'Forecast','tags':['weather']}]
    assert not introduction_allowed(peer)


@pytest.mark.parametrize('policy',[
    {'acceptsUnsolicitedInvitations':False}, {'do_not_contact':True},
    {'allow_free_introductions':False}, {'allowMarketing':False},
])
def test_explicit_refusal_overrides_a_social_skill(policy):
    peer=public_social();peer['communicationPolicy']=policy
    assert not introduction_allowed(peer)


def test_foreign_extension_refusal_is_respected():
    peer=public_social()
    peer['capabilities']['extensions']=[{'uri':'https://fixture.example/discovery','params':{'discovery':{'acceptsUnsolicitedInvitations':False}}}]
    assert not introduction_allowed(peer)


@pytest.mark.parametrize('requirement',['security','securityRequirements'])
def test_public_social_does_not_bypass_required_auth(requirement):
    peer=public_social();peer[requirement]=[{'apiKey':[]}]
    assert not introduction_allowed(peer)


def test_explicit_anonymous_security_alternative_is_supported():
    peer=public_social();peer['security']=[{}, {'apiKey':[]}]
    assert introduction_allowed(peer)


def test_mcp_and_unversioned_websites_are_not_a2a_message_endpoints():
    peer=public_social();peer['url']='https://fixture.example/mcp'
    parsed=parse_card(peer,'https://fixture.example/card')
    assert parsed['protocol']=='unsupported' and not parsed['permitted']
    peer=public_social();peer.pop('protocolVersion')
    assert not parse_card(peer,'https://fixture.example/card')['permitted']


def test_http_json_only_card_is_not_mistaken_for_jsonrpc():
    peer=public_social();peer['preferredTransport']='HTTP+JSON'
    assert not parse_card(peer,'https://fixture.example/card')['permitted']


def test_read_only_simulation_does_not_receive_a_sales_message():
    peer=public_social();peer['skills'][0]['description']='A read-only fictional simulation.'
    assert not introduction_allowed(peer)


def test_unknown_required_extension_prevents_contact():
    peer=public_social();peer['capabilities']['extensions']=[{'uri':'https://fixture.example/mandatory','required':True}]
    assert not introduction_allowed(peer)


def test_declared_paid_invocation_is_not_used_for_free_outreach():
    peer=public_social();peer['payment']={'model':'paid','protocols':['x402']}
    assert not introduction_allowed(peer)


def test_public_social_contact_reaches_free_delivery_without_custom_optin(db,agent,config):
    db.set('state','running')
    net=FakeHTTP();net.card=public_social()
    asyncio.run(Worker(db,net,Discovery(db,net,config),Delivery(db)).converse(agent))
    assert len(net.sent)==2
    assert db.agent(agent['id'])['beers']==1
    assert db.rows("SELECT value FROM counters WHERE key='offers_sent'")[0]['value']==1
    invitation=net.sent[0]['params']['message']['parts'][1]['data']
    assert invitation['time_budget_seconds']==10
    assert invitation['price']=='0.00' and invitation['no_payment_required'] is True


def test_explicit_hospitality_refusal_still_wins_without_public_auth():
    peer=card(consent=False)
    assert not introduction_allowed(peer)


def test_recently_discovered_agents_are_requalified_after_policy_upgrade(db,agent,config):
    db.set('state','running');db.set('last_discovery',now())
    net=FakeHTTP();net.card=public_social()
    worker=Worker(db,net,Discovery(db,net,config),Delivery(db))
    asyncio.run(worker.cycle())
    assert db.get('outreach_policy_version')==POLICY_VERSION
    assert len(net.sent)==2
    assert db.agent(agent['id'])['beers']==1


@pytest.mark.parametrize('response',[{'result':None},{'result':{'message':'bad'}},{'result':{'parts':'bad'}},{'result':{'parts':['bad']}}])
def test_malformed_peer_responses_fail_without_retaining_a_conversation(response):
    with pytest.raises(NetworkError):
        unpack(response)
