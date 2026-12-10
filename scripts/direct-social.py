"""Free direct publishing to Facebook, Instagram, TikTok and YouTube with the networks' own APIs.

Replaces the paid Studio scheduler. Every write is preceded by a durable "uncertain" receipt,
so an interrupted run never posts the same video twice: an uncertain receipt is held for a
person instead of being retried. Credentials come only from environment variables and are
never printed.

Delivery model (all times come from the batch's frozen same-day schedule):
- YouTube: uploaded at once as private with publishAt = slot; YouTube makes it public.
- Facebook: Reel uploaded at once with video_state=SCHEDULED; Facebook publishes it.
- Instagram and TikTok have no API scheduling: they are posted by the first run at or after
  the slot (the delivery workflow runs every 15 minutes).
"""
from datetime import datetime, timedelta, timezone
import json
import os
import re
import time

NETWORKS = ('facebook', 'instagram', 'tiktok', 'youtube')
GRAPH = 'https://graph.facebook.com/v23.0'
IG_GRAPH = 'https://graph.instagram.com/v23.0'
INSTAGRAM_NAME = 'mcqs'  # Only post to an Instagram account whose username contains this.
RUPLOAD = 'https://rupload.facebook.com'
TIKTOK = 'https://open.tiktokapis.com/v2'
YOUTUBE = 'https://www.googleapis.com/youtube/v3'
YOUTUBE_UPLOAD = 'https://www.googleapis.com/upload/youtube/v3/videos'
GOOGLE_TOKEN = 'https://oauth2.googleapis.com/token'
# Native schedulers need some lead time; closer slots are published immediately instead.
NATIVE_LEAD = timedelta(minutes=20)
# A post that could not be delivered within this long after its slot is reported, not posted late.
LATE_LIMIT = timedelta(hours=6)
DONE = ('PUBLISHED',)
WAITING = ('QUEUE',)
# 'held' networks (for example TikTok before its app audit) are reported but are not failures.
NOT_FAILURES = DONE + WAITING + ('held',)


class SocialError(RuntimeError):
    """A provider answered and rejected the request (definite: nothing was created)."""

    def __init__(self, network, status, message):
        self.network, self.status = network, status
        super().__init__(f'{network} HTTP {status}: {message}')


def _clean(text, secrets=()):
    text = str(text)
    for secret in secrets:
        if secret:
            text = text.replace(secret, '[redacted]')
    return re.sub(r'access_token=[^&\s]+', 'access_token=[redacted]', text)[:400]


class Http:
    """Thin requests wrapper: redacts secrets and separates rejections from uncertain failures."""

    def __init__(self, session=None, secrets=(), sleep=time.sleep):
        if session is None:
            import requests
            session = requests.Session()
        self.session, self.secrets, self.sleep = session, [s for s in secrets if s], sleep

    def request(self, network, method, url, retry=False, **kwargs):
        kwargs.setdefault('timeout', 180)
        kwargs.setdefault('allow_redirects', False)
        for attempt in range(3 if retry else 1):
            try:
                response = self.session.request(method, url, **kwargs)
            except Exception as error:  # Connection problems: the outcome of a write is unknown.
                if retry and attempt < 2:
                    self.sleep(2 ** attempt)
                    continue
                raise RuntimeError(f'{network} connection failed: {_clean(type(error).__name__, self.secrets)}') from None
            if retry and response.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                self.sleep(2 ** attempt * 3)
                continue
            if 200 <= response.status_code < 300:
                return response
            try:
                body = response.json()
                error = body.get('error', body)
                message = error.get('message') or error.get('error_user_msg') or json.dumps(error)[:300] \
                    if isinstance(error, dict) else str(error)
            except ValueError:
                message = response.text[:300]
            if response.status_code >= 500:
                raise RuntimeError(f'{network} HTTP {response.status_code}: {_clean(message, self.secrets)}')
            raise SocialError(network, response.status_code, _clean(message, self.secrets))
        raise RuntimeError(f'{network} did not answer after retries.')

    def json(self, network, method, url, retry=False, **kwargs):
        return self.request(network, method, url, retry=retry, **kwargs).json()


def _env(name, environ):
    return (environ.get(name) or '').strip()


class Meta:
    """Facebook Page Reels and Instagram Reels through one never-expiring Page token."""

    def __init__(self, http, page_id, page_token, ig_user_id, sleep=time.sleep):
        self.http, self.page_id, self.token, self.ig_user_id, self.sleep = http, page_id, page_token, ig_user_id, sleep
        self.graph = GRAPH

    def _auth(self):
        return {'Authorization': 'OAuth ' + self.token}

    def check(self):
        page = self.http.json('facebook', 'GET', f'{GRAPH}/{self.page_id}', retry=True,
                              params={'fields': 'id,name,instagram_business_account'}, headers=self._auth())
        linked = (page.get('instagram_business_account') or {}).get('id')
        if self.ig_user_id and linked != self.ig_user_id:
            raise ValueError('The Instagram account linked to the Page changed; reconnect the accounts.')
        return page

    # Facebook ---------------------------------------------------------------
    def facebook_schedule(self, data, description, publish_at, now):
        start = self.http.json('facebook', 'POST', f'{GRAPH}/{self.page_id}/video_reels',
                               data={'upload_phase': 'start'}, headers=self._auth())
        video_id = start['video_id']
        return video_id, lambda: self._facebook_finish(video_id, data, description, publish_at, now)

    def _facebook_finish(self, video_id, data, description, publish_at, now):
        self.http.json('facebook', 'POST', f'{RUPLOAD}/video-upload/v23.0/{video_id}', data=data,
                       headers={**self._auth(), 'offset': '0', 'file_size': str(len(data))})
        params = {'upload_phase': 'finish', 'video_id': video_id, 'description': description}
        if publish_at - now >= NATIVE_LEAD:
            params.update(video_state='SCHEDULED', scheduled_publish_time=str(int(publish_at.timestamp())))
            state = 'QUEUE'
        else:
            params['video_state'] = 'PUBLISHED'
            state = 'PUBLISHED'
        result = self.http.json('facebook', 'POST', f'{GRAPH}/{self.page_id}/video_reels',
                                data=params, headers=self._auth())
        if result.get('success') is not True:
            raise SocialError('facebook', 200, 'Facebook did not confirm the Reel.')
        return state

    def facebook_draft(self, data, description):
        """Upload a Reel that is never published (end-to-end upload test)."""
        video_id = self.http.json('facebook', 'POST', f'{GRAPH}/{self.page_id}/video_reels',
                                  data={'upload_phase': 'start'}, headers=self._auth())['video_id']
        self.http.json('facebook', 'POST', f'{RUPLOAD}/video-upload/v23.0/{video_id}', data=data,
                       headers={**self._auth(), 'offset': '0', 'file_size': str(len(data))})
        self.http.json('facebook', 'POST', f'{GRAPH}/{self.page_id}/video_reels', headers=self._auth(),
                       data={'upload_phase': 'finish', 'video_id': video_id, 'video_state': 'DRAFT',
                             'description': description})
        return video_id

    def facebook_delete(self, video_id):
        return self.http.json('facebook', 'DELETE', f'{GRAPH}/{video_id}', headers=self._auth()).get('success') is True

    def facebook_status(self, video_id):
        info = self.http.json('facebook', 'GET', f'{GRAPH}/{video_id}', retry=True,
                              params={'fields': 'permalink_url,published,status'}, headers=self._auth())
        status = info.get('status') or {}
        if status.get('video_status') == 'error' or (status.get('processing_phase') or {}).get('status') == 'error':
            return 'ERROR', None, 'Facebook could not process the video.'
        if info.get('published') is True and info.get('permalink_url'):
            url = info['permalink_url']
            if url.startswith('/'):
                url = 'https://www.facebook.com' + url
            return 'PUBLISHED', url, None
        return 'QUEUE', None, None

    def facebook_comment(self, video_id, text):
        return self.http.json('facebook', 'POST', f'{GRAPH}/{video_id}/comments',
                              data={'message': text}, headers=self._auth())['id']

    # Instagram --------------------------------------------------------------
    def instagram_container(self, caption):
        return self.http.json('instagram', 'POST', f'{self.graph}/{self.ig_user_id}/media', headers=self._auth(), data={
            'media_type': 'REELS', 'upload_type': 'resumable', 'caption': caption, 'share_to_feed': 'true'})['id']

    def instagram_publish(self, container_id, data, uploaded, publish=True):
        if not uploaded:
            self.http.json('instagram', 'POST', f'{RUPLOAD}/ig-api-upload/v23.0/{container_id}', data=data,
                           headers={**self._auth(), 'offset': '0', 'file_size': str(len(data))})
        for _ in range(60):  # Up to ten minutes of processing.
            status = self.http.json('instagram', 'GET', f'{self.graph}/{container_id}', retry=True,
                                    params={'fields': 'status_code,status'}, headers=self._auth())
            code = status.get('status_code')
            if code == 'FINISHED':
                break
            if code in ('ERROR', 'EXPIRED'):
                raise SocialError('instagram', 200, f'Instagram could not process the video ({code}).')
            self.sleep(10)
        else:
            raise RuntimeError('instagram: the video was still processing after ten minutes.')
        if not publish:
            return None  # Uploaded and processed; an unpublished container expires by itself in 24 hours.
        media_id = self.http.json('instagram', 'POST', f'{self.graph}/{self.ig_user_id}/media_publish',
                                  data={'creation_id': container_id}, headers=self._auth())['id']
        return media_id

    def instagram_permalink(self, media_id):
        return self.http.json('instagram', 'GET', f'{self.graph}/{media_id}', retry=True,
                              params={'fields': 'permalink'}, headers=self._auth()).get('permalink')


class Instagram(Meta):
    """Instagram Reels for an account not linked to the Facebook Page, signed in through the
    app's "Instagram API (unified login)" configuration, whose system-user token never expires."""

    def __init__(self, http, token, user_id=None, graph=IG_GRAPH, sleep=time.sleep):
        self.http, self.token, self.ig_user_id, self.graph, self.sleep = http, token, user_id, graph, sleep

    def check(self):
        if self.ig_user_id:
            me = self.http.json('instagram', 'GET', f'{self.graph}/{self.ig_user_id}', retry=True,
                                params={'fields': 'id,username'}, headers=self._auth())
        else:
            me = self.http.json('instagram', 'GET', f'{self.graph}/me', retry=True,
                                params={'fields': 'user_id,username'}, headers=self._auth())
            self.ig_user_id = str(me['user_id'])
        # The same Meta login also reaches the owner's other Instagram accounts (e.g. DramaLenz).
        if INSTAGRAM_NAME not in (me.get('username') or '').lower():
            raise ValueError(f"The connected Instagram account is @{me.get('username')}, not McqsBase; nothing will be posted.")
        return me

    def accounts(self):
        """Every Instagram account this token can reach, as (id, username), for choosing the right one."""
        found = {}
        def add(items):
            for item in items or []:
                item = item.get('instagram_business_account') or item
                if item.get('id') and item.get('username'):
                    found[str(item['id'])] = item['username']
        def get(path, fields):
            try:
                return self.http.json('instagram', 'GET', f'{GRAPH}/{path}', params={'fields': fields},
                                      headers=self._auth()).get('data')
            except (SocialError, RuntimeError):
                return None
        add(get('me/instagram_accounts', 'id,username'))
        add(get('me/accounts', 'instagram_business_account{id,username}'))
        for business in get('me/businesses', 'id,name') or []:
            for edge in ('owned_instagram_accounts', 'instagram_accounts', 'client_instagram_assets'):
                add(get(f"{business['id']}/{edge}", 'id,username'))
            add(get(f"{business['id']}/owned_pages", 'instagram_business_account{id,username}'))
            add(get(f"{business['id']}/client_pages", 'instagram_business_account{id,username}'))
        return sorted(found.items(), key=lambda pair: pair[1])


class TikTok:
    def __init__(self, http, client_key, client_secret, refresh_token, sleep=time.sleep):
        self.http, self.key, self.secret, self.refresh_token, self.sleep = http, client_key, client_secret, refresh_token, sleep
        self.access_token = None

    def authorize(self):
        token = self.http.json('tiktok', 'POST', f'{TIKTOK}/oauth/token/', data={
            'client_key': self.key, 'client_secret': self.secret,
            'grant_type': 'refresh_token', 'refresh_token': self.refresh_token},
            headers={'Content-Type': 'application/x-www-form-urlencoded'})
        if not token.get('access_token'):
            raise ValueError('TikTok sign-in expired; reconnect TikTok with the connect script.')
        self.access_token = token['access_token']
        self.http.secrets.append(self.access_token)
        if token.get('refresh_token') and token['refresh_token'] != self.refresh_token:
            self.refresh_token = token['refresh_token']
            self.http.secrets.append(self.refresh_token)
            return self.refresh_token  # Rotated: the caller stores it encrypted.
        return None

    def _headers(self):
        return {'Authorization': 'Bearer ' + self.access_token, 'Content-Type': 'application/json; charset=UTF-8'}

    def creator(self):
        result = self.http.json('tiktok', 'POST', f'{TIKTOK}/post/publish/creator_info/query/',
                                retry=True, headers=self._headers(), json={})
        return result.get('data') or {}

    def start(self, title, data, comment_disabled, privacy='PUBLIC_TO_EVERYONE'):
        result = self.http.json('tiktok', 'POST', f'{TIKTOK}/post/publish/video/init/', headers=self._headers(), json={
            'post_info': {'title': title, 'privacy_level': privacy, 'disable_duet': True,
                          'disable_stitch': True, 'disable_comment': bool(comment_disabled),
                          'video_cover_timestamp_ms': 1000, 'brand_content_toggle': False,
                          'brand_organic_toggle': True, 'is_aigc': True},
            'source_info': {'source': 'FILE_UPLOAD', 'video_size': len(data), 'chunk_size': len(data),
                            'total_chunk_count': 1}})
        return result['data']['publish_id'], result['data']['upload_url']

    def upload(self, upload_url, data):
        if not upload_url.startswith('https://') or '.tiktokapis.com/' not in upload_url:
            raise ValueError('TikTok returned an unexpected upload address.')
        self.http.request('tiktok', 'PUT', upload_url, data=data, headers={
            'Content-Type': 'video/mp4', 'Content-Length': str(len(data)),
            'Content-Range': f'bytes 0-{len(data) - 1}/{len(data)}'})

    def status(self, publish_id):
        for _ in range(60):
            data = self.http.json('tiktok', 'POST', f'{TIKTOK}/post/publish/status/fetch/', retry=True,
                                  headers=self._headers(), json={'publish_id': publish_id}).get('data') or {}
            status = data.get('status')
            if status == 'PUBLISH_COMPLETE':
                ids = data.get('publicaly_available_post_id') or data.get('publicly_available_post_id') or []
                return 'PUBLISHED', ids[0] if ids else None, None
            if status == 'FAILED':
                return 'ERROR', None, 'TikTok rejected the video: ' + str(data.get('fail_reason', 'unknown'))[:120]
            self.sleep(10)
        return 'QUEUE', None, None


class YouTube:
    def __init__(self, http, client_id, client_secret, refresh_token):
        self.http, self.client_id, self.client_secret, self.refresh_token = http, client_id, client_secret, refresh_token
        self.access_token = None

    def authorize(self):
        token = self.http.json('youtube', 'POST', GOOGLE_TOKEN, retry=True, data={
            'client_id': self.client_id, 'client_secret': self.client_secret,
            'refresh_token': self.refresh_token, 'grant_type': 'refresh_token'})
        self.access_token = token['access_token']
        self.http.secrets.append(self.access_token)

    def _auth(self):
        return {'Authorization': 'Bearer ' + self.access_token}

    def channel(self):
        items = self.http.json('youtube', 'GET', f'{YOUTUBE}/channels', retry=True,
                               params={'part': 'id,snippet', 'mine': 'true'}, headers=self._auth()).get('items') or []
        return items[0] if items else {}

    def start(self, caption, data, publish_at, now, private_only=False):
        status = {'selfDeclaredMadeForKids': False, 'embeddable': True, 'license': 'youtube'}
        if private_only:
            status['privacyStatus'] = 'private'
        elif publish_at - now >= NATIVE_LEAD:
            status.update(privacyStatus='private', publishAt=publish_at.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
        else:
            status['privacyStatus'] = 'public'
        body = {'snippet': {'title': caption['title'][:100], 'description': caption['text'][:4900],
                            'tags': [tag.lstrip('#') for tag in caption.get('hashtags', [])][:15],
                            'categoryId': '27', 'defaultLanguage': 'en'}, 'status': status}
        session = self.http.request('youtube', 'POST', YOUTUBE_UPLOAD, params={'uploadType': 'resumable', 'part': 'snippet,status'},
                                    json=body, headers={**self._auth(), 'X-Upload-Content-Type': 'video/mp4',
                                                        'X-Upload-Content-Length': str(len(data))})
        location = session.headers.get('Location', '')
        if not location.startswith('https://www.googleapis.com/upload/youtube/v3/videos'):
            raise ValueError('YouTube returned an unexpected upload address.')
        return location, 'QUEUE' if status['privacyStatus'] == 'private' else 'PUBLISHED'

    def upload(self, location, data):
        video = self.http.json('youtube', 'PUT', location, data=data,
                               headers={**self._auth(), 'Content-Type': 'video/mp4'})
        return video['id']

    def status(self, video_id):
        items = self.http.json('youtube', 'GET', f'{YOUTUBE}/videos', retry=True,
                               params={'part': 'status', 'id': video_id}, headers=self._auth()).get('items') or []
        if not items:
            return 'ERROR', None, 'The YouTube video is missing or was removed.'
        status = items[0]['status']
        if status.get('uploadStatus') in ('failed', 'rejected'):
            return 'ERROR', None, 'YouTube rejected the upload: ' + str(status.get('rejectionReason') or status.get('failureReason'))
        if status.get('privacyStatus') == 'public':
            return 'PUBLISHED', f'https://www.youtube.com/shorts/{video_id}', None
        return 'QUEUE', None, None


def clients(environ=None, session=None, sleep=time.sleep, stored_tiktok_token=None):
    """Build the configured clients. A network without credentials is held, not failed."""
    environ = os.environ if environ is None else environ
    names = ('META_PAGE_TOKEN', 'INSTAGRAM_TOKEN', 'TIKTOK_CLIENT_SECRET', 'TIKTOK_REFRESH_TOKEN', 'YOUTUBE_CLIENT_SECRET', 'YOUTUBE_REFRESH_TOKEN')
    http = Http(session=session, secrets=[_env(n, environ) for n in names] + [stored_tiktok_token or ''], sleep=sleep)
    result, held = {}, {}
    if _env('META_PAGE_TOKEN', environ) and _env('META_PAGE_ID', environ):
        meta = Meta(http, _env('META_PAGE_ID', environ), _env('META_PAGE_TOKEN', environ),
                    _env('META_IG_USER_ID', environ), sleep=sleep)
        result['facebook'] = meta
        if _env('META_IG_USER_ID', environ):
            result['instagram'] = meta
        else:
            held['instagram'] = 'Instagram is not connected yet.'
    else:
        held['facebook'] = 'Facebook is not connected yet.'
        held['instagram'] = 'Instagram is not connected yet.'
    # A separate Instagram account (unified login) takes precedence over a Page-linked one.
    if _env('INSTAGRAM_TOKEN', environ):
        graph = GRAPH if _env('INSTAGRAM_API', environ) == 'facebook' else IG_GRAPH
        result['instagram'] = Instagram(http, _env('INSTAGRAM_TOKEN', environ), _env('INSTAGRAM_USER_ID', environ) or None,
                                        graph=graph, sleep=sleep)
        held.pop('instagram', None)
    if all(_env(n, environ) for n in ('TIKTOK_CLIENT_KEY', 'TIKTOK_CLIENT_SECRET')) and (
            stored_tiktok_token or _env('TIKTOK_REFRESH_TOKEN', environ)):
        result['tiktok'] = TikTok(http, _env('TIKTOK_CLIENT_KEY', environ), _env('TIKTOK_CLIENT_SECRET', environ),
                                  stored_tiktok_token or _env('TIKTOK_REFRESH_TOKEN', environ), sleep=sleep)
    else:
        held['tiktok'] = 'TikTok is not connected yet.'
    if 'tiktok' in result and _env('TIKTOK_APP_APPROVED', environ).lower() != 'true':
        # TikTok rejects public posts from apps that have not passed its review; hold instead of failing daily.
        del result['tiktok']
        held['tiktok'] = 'TikTok public posting awaits TikTok app review.'
    if all(_env(n, environ) for n in ('YOUTUBE_CLIENT_ID', 'YOUTUBE_CLIENT_SECRET', 'YOUTUBE_REFRESH_TOKEN')):
        result['youtube'] = YouTube(http, _env('YOUTUBE_CLIENT_ID', environ), _env('YOUTUBE_CLIENT_SECRET', environ),
                                    _env('YOUTUBE_REFRESH_TOKEN', environ))
    else:
        held['youtube'] = 'YouTube is not connected yet.'
    return result, held


def prepare(networks, held):
    """Sign in to each configured network once per run. Returns (rotated TikTok token, extra holds)."""
    rotated, problems = None, dict(held)
    if 'facebook' in networks:
        try:
            networks['facebook'].check()
        except (SocialError, RuntimeError, ValueError, KeyError) as error:
            problems['facebook'] = str(error)
            if networks.get('instagram') is networks['facebook']:
                problems['instagram'] = str(error)
    if isinstance(networks.get('instagram'), Instagram):
        try:
            networks['instagram'].check()
        except (SocialError, RuntimeError, ValueError, KeyError) as error:
            problems['instagram'] = 'Instagram sign-in failed; reconnect Instagram. ' + str(error)
    if 'youtube' in networks:
        try:
            networks['youtube'].authorize()
        except (SocialError, RuntimeError, ValueError, KeyError) as error:
            problems['youtube'] = 'YouTube sign-in failed; reconnect YouTube. ' + str(error)
    if 'tiktok' in networks:
        try:
            rotated = networks['tiktok'].authorize()
            creator = networks['tiktok'].creator()
            if 'PUBLIC_TO_EVERYONE' not in (creator.get('privacy_level_options') or []):
                # Unaudited TikTok apps may only post privately; hold instead of posting hidden videos.
                problems['tiktok'] = 'TikTok public posting awaits TikTok app approval.'
            elif (creator.get('max_video_post_duration_sec') or 0) < 89:
                problems['tiktok'] = 'TikTok currently allows only shorter videos for this account.'
            else:
                networks['tiktok'].creator_info = creator
        except (SocialError, RuntimeError, ValueError, KeyError) as error:
            problems['tiktok'] = 'TikTok sign-in failed; reconnect TikTok. ' + str(error)
    return rotated, problems


def _caption(part, network):
    caption = part['captions'][network]
    text = caption['text']
    if network != 'facebook' and caption['sourceUrl'] not in text:
        text += '\nFull practice set: ' + caption['sourceUrl']
    return caption, text


def deliver(record, networks, problems, read_video, save, now=None):
    """Advance every network of every part by at most one step. Returns a list of attention messages."""
    now = now or datetime.now(timezone.utc)
    attention = []
    cache = {}

    def video(part):
        if part['part'] not in cache:
            cache[part['part']] = read_video(part)
        return cache[part['part']]

    for part in record['parts']:
        slot = datetime.fromisoformat(part['scheduledAt'])
        receipts = part.setdefault('receipts', {})
        for network in NETWORKS:
            receipt = receipts.get(network) or {}
            status = receipt.get('status')
            if status in DONE and (network != 'facebook' or receipt.get('sourceCommentId')
                                   or receipt.get('commentStatus') == 'failed'):
                continue
            if status == 'uncertain':
                attention.append(f'part {part["part"]} {network}: an earlier write has an unknown outcome; '
                                 'check the account before clearing it (never re-post automatically).')
                continue
            if status == 'ERROR':
                attention.append(f'part {part["part"]} {network}: {receipt.get("providerError")}')
                continue
            if network in problems:
                if status is None or status == 'held':
                    receipts[network] = {'status': 'held', 'reason': problems[network]}
                    save()
                continue
            client = networks[network]
            try:
                if status == 'QUEUE' or (status in DONE and network == 'facebook'):
                    _check(network, client, part, receipt, now, save)
                elif now - slot > LATE_LIMIT and network in ('instagram', 'tiktok'):
                    receipts[network] = {'status': 'ERROR', 'providerError': 'Missed its slot by more than six hours; not posted late.'}
                    save()
                    attention.append(f'part {part["part"]} {network}: slot missed')
                elif network in ('facebook', 'youtube') or now >= slot:
                    _create(network, client, part, receipts, slot, now, video, save)
            except SocialError as error:
                # A definite rejection: keep any ID for diagnosis, nothing was half-published.
                receipts[network] = {**receipts.get(network, {}), 'status': 'ERROR', 'providerError': str(error)}
                save()
                attention.append(f'part {part["part"]} {network}: {error}')
            except (RuntimeError, ValueError, KeyError, TypeError) as error:
                current = receipts.get(network, {})
                if current.get('status') == 'uncertain':
                    current['lastError'] = str(error)[:300]
                    save()
                attention.append(f'part {part["part"]} {network}: {str(error)[:300]}')
    summarize(record, now)
    save()
    return attention


def _create(network, client, part, receipts, slot, now, video, save):
    caption, text = _caption(part, network)
    intent = {'status': 'uncertain', 'attemptedAt': now.isoformat(), 'scheduledAt': slot.isoformat()}
    if network == 'youtube':
        receipts[network] = intent
        save()
        data = video(part)
        location, state = client.start(caption, data, slot, now)
        video_id = client.upload(location, data)
        receipts[network] = {'status': state, 'postId': video_id, 'scheduledAt': slot.isoformat(),
                             'url': f'https://www.youtube.com/shorts/{video_id}' if state in DONE else None,
                             'publicUrlVerified': state in DONE, 'verification': 'provider-post-url'}
    elif network == 'facebook':
        data = video(part)
        receipts[network] = intent
        save()
        video_id, finish = client.facebook_schedule(data, text, slot, now)
        receipts[network]['postId'] = video_id
        save()
        state = finish()
        receipts[network] = {'status': state, 'postId': video_id, 'scheduledAt': slot.isoformat()}
    elif network == 'instagram':
        data = video(part)
        if not receipts.get(network, {}).get('containerId'):
            receipts[network] = intent
            save()
            receipts[network]['containerId'] = client.instagram_container(text)
            save()
        container = receipts[network]['containerId']
        media_id = client.instagram_publish(container, data, uploaded=receipts[network].get('uploaded', False))
        url = client.instagram_permalink(media_id)
        receipts[network] = {'status': 'PUBLISHED', 'postId': media_id, 'containerId': container, 'url': url,
                             'scheduledAt': slot.isoformat(), 'publicUrlVerified': bool(url and 'instagram.com/' in url),
                             'verification': 'provider-post-url'}
    elif network == 'tiktok':
        data = video(part)
        receipts[network] = intent
        save()
        publish_id, upload_url = client.start(caption['title'][:90] + ' ' + ' '.join(caption.get('hashtags', [])),
                                              data, getattr(client, 'creator_info', {}).get('comment_disabled'))
        receipts[network]['postId'] = publish_id
        save()
        client.upload(upload_url, data)
        state, post_id, error = client.status(publish_id)
        receipts[network] = {'status': state, 'postId': publish_id, 'scheduledAt': slot.isoformat(),
                             'providerError': error}
        if post_id:
            receipts[network].update(url=f'https://www.tiktok.com/@mcqsbase/video/{post_id}',
                                     publicUrlVerified=True, verification='provider-post-url')
    save()


def _check(network, client, part, receipt, now, save):
    if network == 'facebook':
        if receipt['status'] != 'PUBLISHED':
            state, url, error = client.facebook_status(receipt['postId'])
            receipt.update(status=state, providerError=error)
            if url:
                receipt.update(url=url, publicUrlVerified=True, verification='provider-post-url')
            save()
        if receipt['status'] == 'PUBLISHED' and not receipt.get('sourceCommentId') and receipt.get('commentStatus') != 'failed':
            receipt['commentStatus'] = 'uncertain'
            save()
            try:
                receipt['sourceCommentId'] = client.facebook_comment(receipt['postId'], part['captions']['facebook']['firstCommentText'])
                receipt['commentStatus'] = 'posted'
            except SocialError:
                receipt['commentStatus'] = 'failed'  # The video is live; a missing link comment is not worth a retry loop.
            save()
    elif network == 'youtube':
        state, url, error = client.status(receipt['postId'])
        if state == 'QUEUE' and now > datetime.fromisoformat(receipt['scheduledAt']) + timedelta(hours=2):
            state, error = 'ERROR', 'YouTube kept the video private after its publish time; check the channel.'
        receipt.update(status=state, providerError=error)
        if url:
            receipt.update(url=url, publicUrlVerified=True, verification='provider-post-url')
        save()
    elif network == 'tiktok':
        state, post_id, error = client.status(receipt['postId'])
        receipt.update(status=state, providerError=error)
        if post_id:
            receipt.update(url=f'https://www.tiktok.com/@mcqsbase/video/{post_id}', publicUrlVerified=True,
                           verification='provider-post-url')
        save()


def summarize(record, now):
    receipts = [part.get('receipts', {}).get(n, {}) for part in record['parts'] for n in NETWORKS]
    statuses = [r.get('status') for r in receipts]
    last_slot = max(datetime.fromisoformat(p['scheduledAt']) for p in record['parts'])
    problems = [s for s in statuses if s not in NOT_FAILURES and s is not None]
    if any(s in ('ERROR', 'uncertain') for s in statuses):
        record['status'] = 'publication-needs-attention' if now > last_slot else 'partially-scheduled'
    elif problems or None in statuses or any(s in WAITING for s in statuses) or any(
            part.get('receipts', {}).get('facebook', {}).get('status') in DONE
            and part['receipts']['facebook'].get('commentStatus') not in ('posted', 'failed')
            for part in record['parts']):
        record['status'] = 'scheduled'
    else:
        live = [r for r in receipts if r.get('status') in DONE]
        if not live:
            record['status'] = 'publication-held'  # Every network was unavailable; nothing was posted.
        else:
            record['status'] = 'published' if all(r.get('publicUrlVerified') for r in live) else 'provider-published'
    record['blockedNetworks'] = {n: part['receipts'][n].get('reason') for part in record['parts']
                                 for n in NETWORKS if part.get('receipts', {}).get(n, {}).get('status') == 'held'}
