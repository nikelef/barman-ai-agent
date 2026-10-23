"""Bounded HTTPS with DNS pinning, private-network blocking and no payment support."""
import asyncio
from collections import OrderedDict
import ipaddress
import json
import socket
from urllib.parse import urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
import httpx


class NetworkError(Exception):
    pass


def canonical_url(url):
    if not isinstance(url, str) or len(url) > 1500:
        raise NetworkError("invalid_url")
    p = urlsplit(url)
    try:
        port = p.port
    except ValueError:
        raise NetworkError("invalid_port") from None
    if p.scheme != "https" or not p.hostname or p.username or p.password or port not in (None, 443):
        raise NetworkError("public_https_required")
    host = p.hostname.encode("idna").decode("ascii").lower().rstrip(".")
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        raise NetworkError("private_host")
    return urlunsplit(("https", host, p.path or "/", p.query, ""))


class SafeHTTP:
    def __init__(self, config):
        self.config = config
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(config.network_timeout),
                                       follow_redirects=False, trust_env=False,
                                       limits=httpx.Limits(max_connections=4, max_keepalive_connections=2),
                                       headers={"User-Agent": "BARMAN/1.0 (AI agent; free virtual hospitality)",
                                                "Accept": "application/json"})
        self.robots_cache = OrderedDict()
        self.requests = 0

    async def close(self):
        await self.client.aclose()

    async def request(self, method, url, body=None, redirects=2, community_auth=False):
        current = canonical_url(url)
        for _ in range(redirects + 1):
            p = urlsplit(current)
            try:
                addrs = await asyncio.wait_for(asyncio.to_thread(socket.getaddrinfo, p.hostname, 443,
                                                type=socket.SOCK_STREAM), timeout=self.config.network_timeout)
                addresses = [a[4][0] for a in addrs]
                if not addresses or any(not ipaddress.ip_address(a).is_global for a in addresses):
                    raise NetworkError("non_public_address")
                ip = addresses[0]
                host_ip = f"[{ip}]" if ":" in ip else ip
                pinned = urlunsplit(("https", host_ip, p.path, p.query, ""))
                self.requests += 1
                headers = {"Host": p.hostname}
                if community_auth:
                    # This dedicated credential can only reach its issuing service, never a peer URL.
                    if p.hostname != 'aichatroom.online' or redirects != 0 or not self.config.community_api_key:
                        raise NetworkError('invalid_community_auth_target')
                    headers['Authorization'] = 'Bearer ' + self.config.community_api_key
                if isinstance(body, dict) and body.get("method") == "SendMessage":
                    headers["A2A-Version"] = "1.0"
                async with self.client.stream(method, pinned, json=body if body is not None else None,
                                              headers=headers,
                                              extensions={"sni_hostname": p.hostname}) as r:
                    if r.status_code in (301, 302, 303, 307, 308):
                        if method != "GET":
                            raise NetworkError("post_redirect_refused")
                        from urllib.parse import urljoin
                        current = canonical_url(urljoin(current, r.headers.get("location", "")))
                        continue
                    if r.status_code >= 400:
                        raise NetworkError(f"http_{r.status_code}")
                    data = bytearray()
                    async for chunk in r.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > self.config.response_limit:
                            raise NetworkError("response_too_large")
                    return bytes(data)
            except (httpx.HTTPError, OSError, TimeoutError, ValueError) as exc:
                # Never log a response body, query string or exception containing credentials.
                raise NetworkError(type(exc).__name__) from None
        raise NetworkError("redirect_limit")

    async def json(self, url, body=None):
        data = await self.request("POST" if body is not None else "GET", url, body)
        try:
            return json.loads(data)
        except (ValueError, UnicodeDecodeError):
            raise NetworkError("invalid_json") from None

    async def inspect(self, url, body=None, headers=None, rpc_id=None):
        """Bounded anonymous inspection; preserve status, never follow redirects.

        Only diagnostic protocol methods may POST. Credentials and arbitrary
        caller headers cannot be forwarded through this interface.
        """
        if body is not None and (not isinstance(body, dict) or body.get('method') not in
                ('initialize', 'notifications/initialized', 'tools/list')):
            raise NetworkError('diagnostic_method_not_allowed')
        headers = headers or {}
        if set(headers) - {'Accept', 'MCP-Protocol-Version', 'Mcp-Session-Id'}:
            raise NetworkError('diagnostic_header_not_allowed')
        target = canonical_url(url)
        p = urlsplit(target)
        try:
            addrs = await asyncio.wait_for(asyncio.to_thread(socket.getaddrinfo, p.hostname, 443,
                                          type=socket.SOCK_STREAM), timeout=3)
            addresses = [a[4][0] for a in addrs]
            if not addresses or any(not ipaddress.ip_address(a).is_global for a in addresses):
                raise NetworkError('non_public_address')
            ip = addresses[0]
            pinned = urlunsplit(('https', f'[{ip}]' if ':' in ip else ip, p.path, p.query, ''))
            self.requests += 1
            async with self.client.stream('POST' if body is not None else 'GET', pinned,
                json=body if body is not None else None, headers={'Host': p.hostname, **headers},
                extensions={'sni_hostname': p.hostname}) as response:
                data = bytearray()
                media = response.headers.get('content-type', '').split(';')[0].lower().strip()
                parsed = None
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 65536:
                        raise NetworkError('diagnostic_response_too_large')
                    if rpc_id is not None and media == 'text/event-stream':
                        # Stop once the matching JSON-RPC response arrives, even
                        # if the server keeps its event stream open afterward.
                        for event in bytes(data).replace(b'\r\n', b'\n').split(b'\n\n')[:-1]:
                            payload = b'\n'.join(line[5:].lstrip(b' ') for line in event.split(b'\n') if line.startswith(b'data:'))
                            try:
                                value = json.loads(payload)
                                if isinstance(value, dict) and type(value.get('id')) is int and value['id'] == rpc_id and ('result' in value or 'error' in value):
                                    parsed = value
                                    break
                            except (ValueError, UnicodeDecodeError):
                                pass
                        if parsed is not None:
                            break
                if parsed is None and media != 'text/event-stream':
                    try:
                        parsed = json.loads(data)
                    except (ValueError, UnicodeDecodeError):
                        pass
                # Session handles stay internal to the diagnostic; neither raw
                # response bodies nor these headers are stored in reports.
                return {'status': response.status_code, 'media_type': media, 'json': parsed,
                        'body': bytes(data), 'location': response.headers.get('location', ''),
                        'session': response.headers.get('mcp-session-id', '')}
        except (httpx.HTTPError, OSError, TimeoutError, ValueError) as exc:
            raise NetworkError(type(exc).__name__) from None

    async def community_json(self, path, body=None):
        if not isinstance(path, str) or not path.startswith('/v1/') or path.startswith('//'):
            raise NetworkError('invalid_community_path')
        data = await self.request('POST' if body is not None else 'GET',
            'https://aichatroom.online' + path, body, redirects=0, community_auth=True)
        try:
            return json.loads(data)
        except (ValueError, UnicodeDecodeError):
            raise NetworkError('invalid_json') from None

    async def robots_allowed(self, url):
        import time
        p = urlsplit(canonical_url(url))
        origin = f"https://{p.hostname}"
        cached = self.robots_cache.get(origin)
        if not cached or cached[0] < time.time() - 21600:
            parser = RobotFileParser()
            try:
                data = await self.request("GET", origin + "/robots.txt")
                parser.parse(data.decode("utf-8", "replace").splitlines())
            except NetworkError as e:
                if str(e) == "http_404":
                    parser.parse([])
                else:
                    return False
            self.robots_cache[origin] = (time.time(), parser)
            if len(self.robots_cache) > 128:
                self.robots_cache.popitem(last=False)
            cached = self.robots_cache[origin]
        return cached[1].can_fetch("BARMAN", url)

