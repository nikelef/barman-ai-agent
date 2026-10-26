from fastapi.testclient import TestClient

from barman.app import create_app


def test_remembered_session_survives_restart_and_expires_on_server(config, monkeypatch):
    config.public_url = 'https://fixture.example'
    clock = [2_000_000_000]
    monkeypatch.setattr('barman.app.now', lambda: clock[0])
    with TestClient(create_app(config), base_url=config.public_url) as client:
        response = client.post('/admin/login', headers={'Origin': config.public_url},
                               json={'token': config.admin_token, 'remember': True})
        assert response.status_code == 200
        cookie = response.cookies.get('barman_admin')
        header = response.headers['set-cookie'].lower()
        assert 'max-age=2592000' in header and 'httponly' in header and 'secure' in header
        assert 'samesite=strict' in header and config.admin_token not in cookie
        assert client.get('/admin/settings').status_code == 200
    clock[0] += 86400 * 5
    with TestClient(create_app(config), base_url=config.public_url) as restarted:
        restarted.cookies.set('barman_admin', cookie, path='/admin')
        assert restarted.get('/admin/settings').status_code == 200
        assert restarted.patch('/admin/settings', json={'contacts_per_day': 1}, headers={'Origin': 'https://attacker.example'}).status_code == 401
        assert restarted.get('/health/live').status_code == 200
        clock[0] += 86400 * 26
        assert restarted.get('/admin/settings').status_code == 401
        assert restarted.get('/health/live').status_code == 200  # browser logout cannot stop workers


def test_default_session_expiry_tampering_and_logout(config, monkeypatch):
    config.public_url = 'https://fixture.example'
    clock = [2_000_000_000]
    monkeypatch.setattr('barman.app.now', lambda: clock[0])
    with TestClient(create_app(config), base_url=config.public_url) as client:
        response = client.post('/admin/login', headers={'Origin': config.public_url}, json={'token': config.admin_token})
        assert response.status_code == 200 and 'Max-Age=43200' in response.headers['set-cookie']
        cookie = response.cookies.get('barman_admin')
        parts = cookie.split('.')
        parts[1] = str(int(parts[1]) + 86400)
        client.cookies.clear()
        assert client.get('/admin/settings', headers=[(b'Cookie', b'barman_admin=v2.\xb2.bad.bad')]).status_code == 401
        assert client.get('/admin/settings', headers={'Cookie': 'barman_admin=' + '.'.join(parts)}).status_code == 401
        assert client.post('/admin/login', headers={'Origin': config.public_url}, json={'token': config.admin_token}).status_code == 200
        assert client.post('/admin/logout', headers={'Origin': config.public_url}).status_code == 200
        assert client.get('/admin/settings').status_code == 401
        clock[0] += 43201
        assert client.get('/admin/settings', headers={'Cookie': 'barman_admin=' + cookie}).status_code == 401
