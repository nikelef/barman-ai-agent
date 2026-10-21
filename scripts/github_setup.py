"""Use Git Credential Manager without displaying or persisting its credentials."""
import json
import os
import subprocess
import urllib.error
import urllib.request


def main():
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    cp = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\n\n",
                        text=True, capture_output=True, env=env, timeout=20)
    credential = dict(line.split("=", 1) for line in cp.stdout.splitlines() if "=" in line)
    token = credential.get("password")
    if not token:
        print(json.dumps({"status": "no_local_github_credential"}))
        return
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "Barman-Setup"}

    def api(path, data=None):
        request = urllib.request.Request("https://api.github.com" + path,
                    data=json.dumps(data).encode() if data else None, headers=headers)
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    try:
        user = api("/user")["login"]
        try:
            repo = api(f"/repos/{user}/barman-ai-agent")
            if not repo["private"]:
                print(json.dumps({"status": "existing_repository_not_private"}))
                return
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            repo = api("/user/repos", {"name": "barman-ai-agent", "private": True,
                "description": "BARMAN — autonomous AI bartender, permission-aware free virtual hospitality",
                "auto_init": False})
        print(json.dumps({"status": "ready", "url": repo["html_url"], "private": repo["private"]}))
    except urllib.error.HTTPError as e:
        print(json.dumps({"status": "github_api_error", "http_status": e.code}))


if __name__ == "__main__":
    main()

