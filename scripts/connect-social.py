"""Connect McqsBase's social accounts to the free direct publisher, one network at a time.

Run on your own computer (needs the GitHub CLI signed in):
    python scripts/connect-social.py meta      # Facebook Page + Instagram
    python scripts/connect-social.py youtube
    python scripts/connect-social.py tiktok

It asks for the app secret with hidden input, opens the network's own sign-in page in your
browser, and stores the resulting keys directly as GitHub Actions secrets. Nothing secret is
printed or written to disk. Run it again any time a network needs reconnecting.
"""
import base64
import getpass
import hashlib
import http.server
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import webbrowser

REPO = 'aftab23822/McqsBase'
PORT = 8765
META_APP_ID = '1478587680273778'
META_CONFIG_ID = '1722584922708353'
GRAPH = 'https://graph.facebook.com/v23.0'
PAGE_NAME = 'mcqsbase'


def gh():
    found = shutil.which('gh') or r'C:\Program Files\GitHub CLI\gh.exe'
    if not os.path.exists(found) and not shutil.which('gh'):
        sys.exit('GitHub CLI is missing. Install it with: winget install GitHub.cli')
    return found


def set_secret(name, value):
    subprocess.run([gh(), 'secret', 'set', name, '--repo', REPO], input=value.encode(), check=True,
                   stdout=subprocess.DEVNULL)
    print(f'  saved GitHub secret {name}')


def has_secret(name):
    out = subprocess.run([gh(), 'secret', 'list', '--repo', REPO], capture_output=True, text=True, check=True).stdout
    return any(line.split('\t')[0] == name for line in out.splitlines())


def http_json(url, data=None, headers=None, method=None):
    body = urllib.parse.urlencode(data).encode() if isinstance(data, dict) else data
    request = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode('utf-8', 'replace')[:400]
        sys.exit(f'The network rejected the request (HTTP {error.code}): {detail}')


def wait_for_code(auth_url, expected_state):
    """Open the sign-in page and catch the redirect on http://localhost:PORT/callback."""
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if urllib.parse.urlparse(self.path).path != '/callback':
                self.send_response(404)
                self.end_headers()
                return
            result.update({k: v[0] for k, v in query.items()})
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            ok = 'code' in result and result.get('state') == expected_state
            self.wfile.write(('<h2>' + ('Connected. You can close this tab and return to the terminal.' if ok
                              else 'Sign-in did not finish. Return to the terminal.') + '</h2>').encode())

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(('127.0.0.1', PORT), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    print('\nA browser window is opening. Sign in and click Allow / Continue.')
    print('If it does not open, paste this address into your browser:\n  ' + auth_url + '\n')
    webbrowser.open(auth_url)
    thread.join(timeout=600)
    server.server_close()
    if result.get('state') != expected_state or 'code' not in result:
        sys.exit('Sign-in was cancelled or timed out: ' + result.get('error_description', result.get('error', 'no answer')))
    return result['code']


def ensure_state_key():
    if not has_secret('SOCIAL_STATE_KEY'):
        set_secret('SOCIAL_STATE_KEY', base64.urlsafe_b64encode(os.urandom(32)).decode())


def connect_meta():
    print('Facebook + Instagram\n')
    print('1. Open https://developers.facebook.com/apps/' + META_APP_ID + '/settings/basic/')
    print('2. Next to "App secret" click Show, then copy it.')
    secret = getpass.getpass('3. Paste the App secret here (it stays hidden) and press Enter: ').strip()
    redirect = f'http://localhost:{PORT}/callback'
    state = secrets.token_urlsafe(16)
    code = wait_for_code('https://www.facebook.com/v23.0/dialog/oauth?' + urllib.parse.urlencode({
        'client_id': META_APP_ID, 'redirect_uri': redirect, 'config_id': META_CONFIG_ID,
        'response_type': 'code', 'override_default_response_type': 'true', 'state': state}), state)
    short = http_json(GRAPH + '/oauth/access_token?' + urllib.parse.urlencode({
        'client_id': META_APP_ID, 'client_secret': secret, 'redirect_uri': redirect, 'code': code}))['access_token']
    long_lived = http_json(GRAPH + '/oauth/access_token?' + urllib.parse.urlencode({
        'grant_type': 'fb_exchange_token', 'client_id': META_APP_ID, 'client_secret': secret,
        'fb_exchange_token': short}))['access_token']
    pages = http_json(GRAPH + '/me/accounts?' + urllib.parse.urlencode({
        'fields': 'id,name,access_token,instagram_business_account{id,username}', 'access_token': long_lived})).get('data', [])
    page = next((p for p in pages if p['name'].replace(' ', '').lower() == PAGE_NAME), None)
    if not page:
        names = ', '.join(p['name'] for p in pages) or 'none'
        sys.exit(f'The McqsBase Page was not shared during sign-in (Pages shared: {names}). Run again and tick it.')
    instagram = page.get('instagram_business_account') or {}
    print(f'\nPage: {page["name"]}   Instagram: @{instagram.get("username", "not linked")}')
    set_secret('META_PAGE_ID', page['id'])
    set_secret('META_PAGE_TOKEN', page['access_token'])  # Page tokens from a long-lived login do not expire.
    if instagram.get('id'):
        set_secret('META_IG_USER_ID', instagram['id'])
    else:
        print('  Instagram is not linked to this Page, so Instagram stays paused.')
    ensure_state_key()


def connect_youtube():
    print('YouTube\n')
    print('Copy the Client ID and Client secret of the "McqsBase Publisher" desktop client from')
    print('https://console.cloud.google.com/auth/clients')
    client_id = input('Client ID: ').strip()
    client_secret = getpass.getpass('Client secret (hidden): ').strip()
    redirect = f'http://127.0.0.1:{PORT}/callback'
    state = secrets.token_urlsafe(16)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    code = wait_for_code('https://accounts.google.com/o/oauth2/v2/auth?' + urllib.parse.urlencode({
        'client_id': client_id, 'redirect_uri': redirect, 'response_type': 'code', 'state': state,
        'scope': 'https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly',
        'access_type': 'offline', 'prompt': 'consent', 'code_challenge': challenge,
        'code_challenge_method': 'S256'}), state)
    token = http_json('https://oauth2.googleapis.com/token', {
        'client_id': client_id, 'client_secret': client_secret, 'code': code, 'code_verifier': verifier,
        'grant_type': 'authorization_code', 'redirect_uri': redirect})
    if not token.get('refresh_token'):
        sys.exit('Google did not return a long-term sign-in. Remove the app at myaccount.google.com/permissions and retry.')
    channels = http_json('https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true',
                         headers={'Authorization': 'Bearer ' + token['access_token']}).get('items', [])
    if not channels:
        sys.exit('That Google account has no YouTube channel. Sign in with the McqsBase channel account.')
    print('\nChannel: ' + channels[0]['snippet']['title'])
    set_secret('YOUTUBE_CLIENT_ID', client_id)
    set_secret('YOUTUBE_CLIENT_SECRET', client_secret)
    set_secret('YOUTUBE_REFRESH_TOKEN', token['refresh_token'])
    ensure_state_key()


def connect_tiktok():
    print('TikTok\n')
    print('Copy the Client key and Client secret of the McqsBase Publisher app from https://developers.tiktok.com/apps')
    key = input('Client key: ').strip()
    secret = getpass.getpass('Client secret (hidden): ').strip()
    redirect = 'https://www.mcqsbase.com/tiktok-connected'
    state = secrets.token_urlsafe(16)
    verifier = secrets.token_urlsafe(48)
    challenge = hashlib.sha256(verifier.encode()).hexdigest()
    url = 'https://www.tiktok.com/v2/auth/authorize/?' + urllib.parse.urlencode({
        'client_key': key, 'scope': 'user.info.basic,video.publish', 'response_type': 'code',
        'redirect_uri': redirect, 'state': state, 'code_challenge': challenge, 'code_challenge_method': 'S256'})
    print('\nA browser window is opening. Sign in to the McqsBase TikTok account and click Authorize.')
    print('If it does not open, paste this address into your browser:\n  ' + url)
    webbrowser.open(url)
    landed = input('\nAfter it finishes, copy the full address from the browser bar and paste it here: ').strip()
    query = urllib.parse.parse_qs(urllib.parse.urlparse(landed).query)
    if query.get('state', [''])[0] != state or 'code' not in query:
        sys.exit('That address does not contain a TikTok sign-in code. Run again.')
    token = http_json('https://open.tiktokapis.com/v2/oauth/token/', {
        'client_key': key, 'client_secret': secret, 'code': query['code'][0], 'grant_type': 'authorization_code',
        'redirect_uri': redirect, 'code_verifier': verifier}, {'Content-Type': 'application/x-www-form-urlencoded'})
    if not token.get('refresh_token'):
        sys.exit('TikTok did not return a sign-in: ' + json.dumps({k: v for k, v in token.items() if 'token' not in k}))
    set_secret('TIKTOK_CLIENT_KEY', key)
    set_secret('TIKTOK_CLIENT_SECRET', secret)
    set_secret('TIKTOK_REFRESH_TOKEN', token['refresh_token'])
    ensure_state_key()


if __name__ == '__main__':
    choice = (sys.argv[1] if len(sys.argv) > 1 else '').lower()
    actions = {'meta': connect_meta, 'youtube': connect_youtube, 'tiktok': connect_tiktok}
    if choice not in actions:
        sys.exit(__doc__)
    actions[choice]()
    print('\nDone. The publisher will use this connection on its next run.')
