"""Event-driven five-video batches, with one ledger per article on the existing state branch."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import hashlib
import html
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


batcher = module('five_batcher', 'create-quiz-batch.py')
cloud = module('five_cloud', 'quiz-cloud-state.py')
media = module('five_media', 'quiz-cloud-media.py')
publisher = module('five_publisher', 'studio-cloud.py')
direct = module('five_direct', 'direct-social.py')
POLICY = json.loads((ROOT / 'config/quiz-batch-policy.json').read_text(encoding='utf-8'))
# 'direct' posts through each network's own free API; 'voholabs-studio' is the legacy paid scheduler.
DIRECT = POLICY.get('provider') == 'direct'
DIRECT_ACTIVE = ('ready', 'scheduling', 'partially-scheduled', 'scheduled', 'publication-needs-attention')
AWAITING = 'awaiting-deployment'
RESUMABLE = ('rendering', 'retry', AWAITING)
# Automatic retries stop after this many failed renders; a manual run can still resume it.
MAX_AUTOMATIC_RENDER_FAILURES = 4
# Scheduled retries render only while all five posts can still be spread over the same local day.
RETRY_WINDOW_HOURS = (6, 20)


def warn(message):
    print('::warning::' + str(message).replace('\n', ' '), flush=True)


def report_handoff(state, error=None):
    target = os.environ.get('GITHUB_STEP_SUMMARY')
    if not target:
        return
    lines = ['## Social handoff results', '',
             'Blog publication is a separate successful prerequisite. These rows describe social work only.', '',
             '| Article | Social status | Provider published | Verified URLs | Blocked channels |',
             '| --- | --- | --- | --- | --- |']
    for slug, info in state.get('videoBatches', {}).items():
        blocked = ', '.join(info.get('blockedNetworks', [])) or 'none'
        lines.append(f'| {slug} | {info["status"]} | {info.get("published", 0)} / 20 | '
                     f'{info.get("verifiedPublications", 0)} / 20 | {blocked} |')
    if error:
        lines.extend(['', '**Action needed:** ' + html.escape(str(error)).replace('|', '&#124;')])
    Path(target).write_text('\n'.join(lines) + '\n', encoding='utf-8')


class Ledger:
    def __init__(self, storage, slug):
        if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', slug):
            raise ValueError('Invalid batch article slug.')
        self.storage, self.path, self.sha = storage, 'batches/' + slug + '.json', None

    def load(self):
        response = self.storage.http.get(self.storage.base + '/contents/' + self.path,
            params={'ref': cloud.STATE_BRANCH}, timeout=60)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        record = response.json()
        self.sha = record['sha']
        return json.loads(base64.b64decode(record['content']))

    def save(self, record):
        payload = {'branch': cloud.STATE_BRANCH, 'message': 'Update five-video batch receipts [skip ci]',
            'content': base64.b64encode(json.dumps(record, ensure_ascii=False, indent=2).encode()).decode()}
        if self.sha:
            payload['sha'] = self.sha
        result = self.storage.api('PUT', '/contents/' + self.path, json=payload)
        self.sha = result['content']['sha']


def summary(state, record, ledger):
    # Keep the historical state small: full packages/receipts live in per-article files.
    previous = state.setdefault('videoBatches', {}).get(record['slug'], {})
    state['videoBatches'][record['slug']] = {
        'status': record['status'], 'ledger': ledger.path, 'createdAt': record['createdAt'],
        'sourceUrl': record['package']['url'],
        'blockedNetworks': list(record.get('blockedNetworks', {})),
        'scheduledAt': record.get('schedule', []),
        'published': sum(receipt.get('status') == 'PUBLISHED' for part in record.get('parts', [])
                         for receipt in part.get('receipts', {}).values()),
        'verifiedPublications': sum(receipt.get('publicUrlVerified', False) for part in record.get('parts', [])
                         for receipt in part.get('receipts', {}).values())}
    failures = record.get('renderFailures', previous.get('renderFailures') if record['status'] in RESUMABLE else None)
    if failures:
        state['videoBatches'][record['slug']]['renderFailures'] = failures


def choose(state, articles, exclude=(), automatic=False):
    # Resume an existing incomplete batch before creating a second batch for that article.
    for slug, entry in state.get('videoBatches', {}).items():
        if slug in exclude or entry['status'] not in RESUMABLE:
            continue
        if automatic and entry.get('renderFailures', 0) >= MAX_AUTOMATIC_RENDER_FAILURES:
            continue  # Repeated deterministic failures wait for a person instead of looping forever.
        return slug
    newest = articles[0]
    slug = newest['slug']
    if slug in exclude or slug in state.get('videoBatches', {}):
        return None
    if newest.get('date', '') < POLICY['firstDate']:
        return None
    if slug in state.get('articles', {}) and slug != POLICY['firstArticle']:
        return None  # Historical baseline and old campaigns are never backfilled.
    return slug


def retire_superseded(state, articles):
    """An article still waiting for its deployment is dropped once a newer article exists.

    Old articles are never backfilled, and two batches must not share one day's slots.
    """
    newest = articles[0]['slug'] if articles else None
    for slug, entry in state.get('videoBatches', {}).items():
        if entry['status'] == AWAITING and slug != newest:
            entry.update(status='skipped', reason='A newer article was published before this one reached Production.')
            warn(f'{slug}: skipped because a newer article replaced it before its deployment went live.')


def mark_awaiting(state, slug, sha, error):
    entry = state.setdefault('videoBatches', {}).setdefault(slug, {'status': AWAITING})
    entry.update(status=AWAITING, sourceSha=sha, lastError=str(error),
                 deploymentChecks=entry.get('deploymentChecks', 0) + 1,
                 checkedAt=datetime.now(timezone.utc).isoformat())
    entry.setdefault('firstWaitedAt', entry['checkedAt'])
    warn(f'{slug}: {error}')


def public_bytes(url):
    if urllib.parse.urlparse(url).scheme != 'https':
        raise ValueError('Public media must use HTTPS.')
    # Separate unauthenticated request: never forward either cloud credential to media hosts.
    request = urllib.request.Request(url, headers={'User-Agent': 'MCQsBase-Cloud-Publisher/1.0'})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return response.read(100_000_001)
        except urllib.error.HTTPError as error:
            if error.code not in (408, 500, 502, 503, 504) or attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise
        time.sleep(2 ** attempt)


def generate(storage, state, slug, publisher_run):
    """Render one batch. Returns False when it must wait for Production, True otherwise."""
    ledger = Ledger(storage, slug)
    record = ledger.load()
    if record is None:
        sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        try:
            proof = cloud.production_deployment(storage, sha)
        except cloud.DeploymentPending as error:
            mark_awaiting(state, slug, sha, error)
            storage.save(state)
            return False
        proof['publisherRunId'] = publisher_run
        snapshot = cloud.deployed_sources(proof, state)
        package = snapshot['packages'][slug]
        package['selectionPlan'] = batcher.selection_plan(package['questions'])
        package['videoBranding'] = batcher.renderer.branding()
        record = {'version': 1, 'slug': slug, 'createdAt': datetime.now(timezone.utc).isoformat(),
            'status': 'rendering', 'package': package, 'parts': [], 'thinkingSeconds': 3}
        ledger.save(record)
    package = record['package']
    def save():
        ledger.save(record)
        summary(state, record, ledger)
        storage.save(state)
    save()
    if len(package['questions']) < 5:
        record.update(status='skipped', reason=f'Only {len(package["questions"])} valid published MCQs; five distinct videos cannot be made.')
        save()
        return True
    output = ROOT / '.social-automation/five-video-batch' / slug
    output.mkdir(parents=True, exist_ok=True)
    source = output / 'article.json'
    source.write_text(json.dumps(package, ensure_ascii=False), encoding='utf-8')
    for part in record['parts']:
        folder = output / f'part-{part["part"]:02d}'
        folder.mkdir(parents=True, exist_ok=True)
        video = folder / 'mcqsbase-quiz.mp4'
        if not video.exists():
            data = public_bytes(part['asset']['videoUrl'])
            if hashlib.sha256(data).hexdigest() != part['sha256']:
                raise ValueError('Cached public MP4 failed its saved hash.')
            video.write_bytes(data)
        (folder / 'manifest.json').write_text(json.dumps(part['manifest']), encoding='utf-8')
        (folder / 'platform-captions.json').write_text(json.dumps(part['captions']), encoding='utf-8')

    def render(part, start, folder):
        subprocess.run([os.sys.executable, str(ROOT / 'scripts/create-quiz-video.py'), '--article-json', str(source),
            *batcher.render_selection(package, start, part), '--batch-part', str(part),
            '--batch-size', '5', '--seconds', '3', '--max-duration', '89', '--output', str(folder)], check=True)

    def complete(number, folder, manifest, part):
        prior = next((item for item in record['parts'] if item['part'] == number), None)
        if prior:
            if prior['sha256'] != part['sha256']:
                raise ValueError('A completed batch video changed; hold rather than replace media.')
            return
        asset = media.upload_video(storage, os.environ['GITHUB_REPOSITORY'], slug + f'-part-{number:02d}', folder / 'mcqsbase-quiz.mp4')
        record['parts'].append({**part, 'manifest': manifest, 'asset': asset,
            'captions': json.loads((folder / 'platform-captions.json').read_text(encoding='utf-8'))})
        save()
    try:
        result = batcher.build_batch(package, output, render, batcher.decode_video, completed=complete)
    except Exception:
        # Count failures durably so automatic retries stop on a persistent fault.
        record['renderFailures'] = record.get('renderFailures', 0) + 1
        try:
            save()
        except Exception as error:  # Never hide the original render failure.
            warn(f'Could not record the render failure: {error}')
        raise
    record.pop('renderFailures', None)
    record['status'] = 'ready'
    record['batch'] = result
    save()
    print(json.dumps({'slug': slug, 'status': 'ready', 'videos': len(record['parts']),
                      'questions': [part['sourceQuestionNumbers'] for part in record['parts']]}))
    return True


def upload_part(studio, part, filename, data, save):
    intent = part['uploadIntent'] = {'filename': filename, 'status': 'uncertain'}
    save()
    try:
        return studio.upload_video(filename, data)
    except publisher.StudioError as error:
        # These responses explicitly reject the file. A timeout or server error
        # can follow a successful write and must still be reconciled by name.
        if error.status in (400, 401, 402, 403, 413, 415, 422, 429):
            intent.update(status='rejected', httpStatus=error.status)
            save()
        raise


def publish(storage, state, channels, studio, spacing, verify_only=False):
    failures = []
    for slug, info in list(state.get('videoBatches', {}).items()):
        allowed = ('ready', 'scheduling', 'partially-scheduled', 'scheduled', 'provider-published', 'publication-needs-attention') if verify_only else ('ready', 'scheduling', 'partially-scheduled', 'scheduled', 'publication-needs-attention')
        if info['status'] not in allowed:
            continue
        if verify_only and info['status'] not in ('partially-scheduled', 'scheduled', 'provider-published', 'publication-needs-attention'):
            continue
        ledger = Ledger(storage, slug)
        record = ledger.load()
        if record is None:
            raise RuntimeError('A reserved batch ledger is missing; never reset it.')
        def save(updated):
            ledger.save(updated)
            summary(state, updated, ledger)
            storage.save(state)
        if record['status'] in ('scheduled', 'provider-published', 'publication-needs-attention') or (verify_only and record['status'] == 'partially-scheduled'):
            # Read existing receipts on the next publication event, with no cron polling.
            start = (datetime.fromisoformat(record['schedule'][0]) - timedelta(days=1)).isoformat()
            end = (max(datetime.fromisoformat(record['schedule'][-1]), datetime.now(timezone.utc)) + timedelta(days=2)).isoformat()
            posts = studio.posts(start, end)
            receipt_errors = []
            for part in record['parts']:
                for network in publisher.NETWORKS:
                    try:
                        publisher.reconcile(part, posts, channels, only_network=network)
                    except (RuntimeError, ValueError, KeyError, TypeError) as error:
                        receipt_errors.append(f'{network}: {error}')
            if not verify_only and not receipt_errors:
                publisher.recover_youtube_quota(studio, record, posts, save)
            all_receipts = [r for p in record['parts'] for r in p['receipts'].values()]
            if receipt_errors or any(r['status'] == 'ERROR' for r in all_receipts):
                record['status'] = 'publication-needs-attention'
                record['lastError'] = ('An existing receipt needs attention; preserve IDs and repair only the missing step. '
                                       + '; '.join(receipt_errors))
                save(record)
                failures.append(slug)
                continue  # An older comment failure must not suppress the next daily batch.
            if len(all_receipts) == 20 and all(r['status'] == 'PUBLISHED' for r in all_receipts):
                record['status'] = 'published' if all(r.get('publicUrlVerified') for r in all_receipts) else 'provider-published'
            if any(r['status'] == 'QUEUE' for r in all_receipts):
                record['status'] = 'scheduled'
            save(record)
            print(json.dumps({'slug': slug, 'status': record['status'], 'published': sum(r['status'] == 'PUBLISHED' for r in all_receipts)}))
            continue
        if len(record['parts']) != 5:
            raise ValueError('Do not import or schedule an incomplete batch.')
        next_question = 1
        for number, part in enumerate(record['parts'], 1):
            next_question = batcher.validate_part(part['manifest'], record['package'], number, next_question)
            if part['sha256'] != part['asset']['videoSha256']:
                raise ValueError('The saved asset hash differs from its validated batch part.')
        if all(channels[name].get('blockedReason') for name in publisher.NETWORKS):
            record['blockedNetworks'] = {name: channels[name]['blockedReason'] for name in publisher.NETWORKS}
            record['lastError'] = 'All channels are unavailable; validated media and existing receipts are preserved.'
            save(record)
            failures.append(slug)
            continue
        for part in record['parts']:
            if part.get('studioMedia'):
                continue
            # Reconcile an interrupted upload by its immutable file name before importing again.
            filename = part['asset']['videoUrl'].rsplit('/', 1)[-1]
            matches = studio.call('GET', '/media?' + urllib.parse.urlencode({'search': filename}))
            matches = [item for item in matches['results']
                       if item.get('name') == filename or item.get('originalName') == filename]
            if len(matches) > 1:
                raise RuntimeError('Ambiguous duplicate media import; hold the batch.')
            if matches:
                imported = matches[0]
            else:
                if part.get('uploadIntent', {}).get('status') == 'uncertain':
                    raise RuntimeError('The earlier media import is uncertain and absent from the library; hold rather than duplicate it.')
                # Fetch and validate before recording a possibly interrupted Studio write.
                data = public_bytes(part['asset']['videoUrl'])
                if hashlib.sha256(data).hexdigest() != part['sha256']:
                    raise ValueError('Source video bytes differ from the validated batch part.')
                imported = upload_part(studio, part, filename, data, lambda: save(record))
            if not imported.get('id') or not imported.get('path'):
                raise RuntimeError('Studio did not return a verifiable media ID and path.')
            if hashlib.sha256(public_bytes(imported['path'])).hexdigest() != part['sha256']:
                raise ValueError('Studio imported different video bytes; hold before publishing.')
            part['studioMedia'] = {key: imported[key] for key in ('id', 'path')}
            part['uploadIntent'] = {'filename': filename, 'status': 'verified'}
            save(record)
        slots = record.get('schedule') or batcher.same_day_slots(datetime.now(timezone.utc), spacing_minutes=spacing)
        try:
            publisher.schedule_batch(studio, record, channels, save, slots)
            print(json.dumps({'slug': slug, 'status': record['status'], 'platformPosts': 20, 'times': record['schedule']}))
        except RuntimeError as error:
            record['lastError'] = str(error)
            save(record)
            failures.append(slug)
            print(json.dumps({'slug': slug, 'status': record['status'],
                              'blockedNetworks': record.get('blockedNetworks', {}), 'error': str(error)}))
            continue
    if failures:
        report_handoff(state, 'Social batches need attention: ' + ', '.join(failures))
        raise RuntimeError('Social batches need attention: ' + ', '.join(failures) +
                           '. Other ready batches were processed; do not recreate successful posts.')
    report_handoff(state)


def _fernet():
    key = os.environ.get('SOCIAL_STATE_KEY', '').strip()
    if not key:
        return None
    from cryptography.fernet import Fernet
    return Fernet(key.encode())


def stored_tiktok_token(state):
    """TikTok rotates refresh tokens; the newest one is kept encrypted on the state branch."""
    sealed, fernet = state.get('socialTokens', {}).get('tiktok'), _fernet()
    if not sealed or not fernet:
        return None
    try:
        return fernet.decrypt(sealed.encode()).decode()
    except Exception:
        warn('The stored TikTok sign-in could not be decrypted; using the repository secret.')
        return None


def store_tiktok_token(state, token):
    fernet = _fernet()
    if not fernet:
        warn('TikTok issued a new sign-in token but SOCIAL_STATE_KEY is missing; reconnect TikTok within a year.')
        return
    state.setdefault('socialTokens', {})['tiktok'] = fernet.encrypt(token.encode()).decode()


def read_video(part):
    data = public_bytes(part['asset']['videoUrl'])
    if hashlib.sha256(data).hexdigest() != part['sha256']:
        raise ValueError('Source video bytes differ from the validated batch part.')
    return data


def test_upload(storage, state):
    """Upload one real quiz video to every connected network without a public post:
    YouTube private, Facebook draft (then deleted), Instagram processed but not published."""
    networks, held = direct.clients(stored_tiktok_token=stored_tiktok_token(state))
    rotated, problems = direct.prepare(networks, held)
    if rotated:
        store_tiktok_token(state, rotated)
        storage.save(state)
    newest = sorted(state.get('videoBatches', {}).items(), key=lambda kv: kv[1].get('createdAt') or '', reverse=True)
    part = None
    for slug, _ in newest:
        record = Ledger(storage, slug).load()
        part = next((p for p in (record or {}).get('parts', []) if (p.get('asset') or {}).get('videoUrl')), None)
        if part:
            break
    if not part:
        raise RuntimeError('No rendered quiz video is available to test with.')
    data = read_video(part)
    report = {'video': f"{slug} part {part['part']} ({len(data) // 1024} KB)"}
    now = datetime.now(timezone.utc)
    if 'tiktok' in problems and os.environ.get('TIKTOK_REFRESH_TOKEN') and os.environ.get('TEST_ONLY', 'tiktok') in ('', 'tiktok'):
        # Before TikTok's review the app may only post privately ("Only me"); that is enough to
        # prove the upload and to record the review's demo video.
        tiktok = direct.TikTok(direct.Http(secrets=[os.environ.get('TIKTOK_CLIENT_SECRET', '')]),
                               os.environ.get('TIKTOK_CLIENT_KEY', ''), os.environ.get('TIKTOK_CLIENT_SECRET', ''),
                               stored_tiktok_token(state) or os.environ['TIKTOK_REFRESH_TOKEN'])
        try:
            fresh = tiktok.authorize()
            if fresh:
                store_tiktok_token(state, fresh)
                storage.save(state)
            creator = tiktok.creator()
            caption, text = direct._caption(part, 'tiktok')
            publish_id, upload_url = tiktok.start(('[test] ' + text)[:2200], data, False, privacy='SELF_ONLY')
            tiktok.upload(upload_url, data)
            state_, post_id, error = tiktok.status(publish_id)
            report['tiktok'] = (f"posted privately (Only me) to @{creator.get('creator_username', '?')}: {state_}"
                                + (f' post {post_id}' if post_id else '') + (f' - {error}' if error else ''))
        except (direct.SocialError, RuntimeError, ValueError, KeyError) as error:
            report['tiktok'] = 'FAILED: ' + str(error)
        problems = {k: v for k, v in problems.items() if k != 'tiktok'}
        networks = {k: v for k, v in networks.items() if k != 'tiktok'}
    for network in direct.NETWORKS:
        if network == 'tiktok' and 'tiktok' in report:
            continue
        if os.environ.get('TEST_ONLY') and network != os.environ['TEST_ONLY']:
            continue
        if network in problems:
            report[network] = 'skipped: ' + problems[network]
            continue
        client = networks[network]
        caption, text = direct._caption(part, network)
        try:
            if network == 'youtube':
                location, _ = client.start({**caption, 'title': '[test] ' + caption['title']}, data, now, now, private_only=True)
                video_id = client.upload(location, data)
                report[network] = f'uploaded privately: https://www.youtube.com/watch?v={video_id} (only you can see it)'
            elif network == 'facebook':
                video_id = client.facebook_draft(data, text)
                deleted = client.facebook_delete(video_id)
                report[network] = 'uploaded as an unpublished draft' + (' and deleted' if deleted else f' (draft id {video_id})')
            elif network == 'instagram':
                container = client.instagram_container(text)
                client.instagram_publish(container, data, uploaded=False, publish=False)
                report[network] = 'uploaded and processed by Instagram; not published'
            else:
                report[network] = 'skipped: TikTok is tested by its first real post'
        except (direct.SocialError, RuntimeError, ValueError, KeyError) as error:
            report[network] = 'FAILED: ' + str(error)
    print(json.dumps(report, indent=2))
    if any(str(v).startswith('FAILED') for v in report.values()):
        raise RuntimeError('The test upload failed on at least one network.')


def legacy_studio(record):
    if record.get('provider') == 'direct':
        return False
    return any(part.get('studioMedia') or part.get('receipts') for part in record.get('parts', []))


def publish_direct(storage, state, spacing, now=None):
    """Post due videos through the networks' own APIs; safe to run every few minutes."""
    batches = {slug: info for slug, info in state.get('videoBatches', {}).items() if info['status'] in DIRECT_ACTIVE}
    if not batches:
        print('No social posts are due.')
        report_handoff(state)
        return
    networks, held = direct.clients(stored_tiktok_token=stored_tiktok_token(state))
    rotated, problems = direct.prepare(networks, held)
    if rotated:
        store_tiktok_token(state, rotated)
    state['socialService'] = {'status': 'checked', 'provider': 'direct', 'checkedAt': datetime.now(timezone.utc).isoformat(),
                              'blockedNetworks': problems}
    storage.save(state)
    failures = []
    for slug in batches:
        ledger = Ledger(storage, slug)
        record = ledger.load()
        if record is None:
            raise RuntimeError('A reserved batch ledger is missing; never reset it.')
        if legacy_studio(record):
            continue  # Batches handed to Studio finish there; never post them a second time.

        def save(updated=record):
            ledger.save(updated)
            summary(state, updated, ledger)
            storage.save(state)
        if not record.get('schedule'):
            if len(record['parts']) != 5:
                raise ValueError('Do not publish an incomplete batch.')
            next_question = 1
            for number, part in enumerate(record['parts'], 1):
                next_question = batcher.validate_part(part['manifest'], record['package'], number, next_question)
                if part['sha256'] != part['asset']['videoSha256']:
                    raise ValueError('The saved asset hash differs from its validated batch part.')
            record['schedule'] = batcher.same_day_slots(now or datetime.now(timezone.utc), spacing_minutes=spacing)
            for part, when in zip(record['parts'], record['schedule']):
                part['scheduledAt'] = when
            record['provider'] = 'direct'
            record['status'] = 'scheduling'
            save()  # Freeze the same-day plan before the first post.
        attention = direct.deliver(record, networks, problems, read_video, save, now=now)
        if attention:
            record['lastError'] = '; '.join(attention)[:1500]
            save()
        if record['status'] == 'publication-needs-attention' and not record.get('attentionReported'):
            record['attentionReported'] = True  # Report once, not every fifteen minutes.
            save()
            failures.append(slug)
        print(json.dumps({'slug': slug, 'status': record['status'], 'held': record.get('blockedNetworks', {}),
                          'attention': attention}))
    if failures:
        report_handoff(state, 'Social batches need attention: ' + ', '.join(failures))
        raise RuntimeError('Social batches need attention: ' + ', '.join(failures) +
                           '. Successful posts are kept; never re-post them.')
    report_handoff(state)


def local_hour():
    return datetime.now(ZoneInfo(POLICY['timezone'])).hour


def head_sha():
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()


def write_outputs(generate_new, work):
    if os.environ.get('GITHUB_OUTPUT'):
        with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as stream:
            stream.write(f'generate={str(generate_new).lower()}\nwork={str(work).lower()}\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase', choices=('plan', 'render', 'publish', 'deliver'), required=True)
    parser.add_argument('--spacing', type=int, choices=(5, 30), default=None,
                        help='Explicit compact recovery override; routine batches spread through the day.')
    parser.add_argument('--validation', action='store_true', help='Allow the expressly approved first-article rollout check.')
    parser.add_argument('--verify-only', action='store_true')
    parser.add_argument('--test-upload', action='store_true',
                        help='Upload one real video to each network without a public post.')
    parser.add_argument('--check-connections', action='store_true',
                        help='Only sign in to each network and report which ones are ready; posts nothing.')
    args = parser.parse_args()
    if not POLICY['enabled'] and not args.validation:
        print('Five-video cutover is not active yet.')
        if os.environ.get('GITHUB_OUTPUT'):
            Path(os.environ['GITHUB_OUTPUT']).write_text('generate=false\nwork=false\n', encoding='utf-8')
        return
    storage = cloud.GitHubState(os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN'])
    state = storage.load()
    if not storage.sha:
        raise RuntimeError('The established baseline must already exist; do not initialize another queue.')
    if args.phase == 'deliver' and args.test_upload:
        test_upload(storage, state)
        return
    if args.phase == 'deliver' and args.check_connections:
        networks, held = direct.clients(stored_tiktok_token=stored_tiktok_token(state))
        rotated, problems = direct.prepare(networks, held)
        if rotated:
            store_tiktok_token(state, rotated)
            storage.save(state)
        report = {n: ('ready' if n not in problems else 'held: ' + problems[n]) for n in direct.NETWORKS}
        if 'youtube' not in problems:
            report['youtube'] += ' (channel: ' + networks['youtube'].channel().get('snippet', {}).get('title', '?') + ')'
        if 'instagram' not in problems and isinstance(networks['instagram'], direct.Instagram):
            report['instagram'] += ' (account: @' + networks['instagram'].check().get('username', '?') + ')'
        if isinstance(networks.get('instagram'), direct.Instagram):
            report['instagramAccountsReachable'] = [f'{name} (id {ig_id})' for ig_id, name in networks['instagram'].accounts()]
        if 'facebook' not in problems:
            report['facebook'] += ' (page: ' + networks['facebook'].check().get('name', '?') + ')'
        print(json.dumps(report, indent=2))
        return
    if args.phase == 'deliver':
        if DIRECT and not args.verify_only:
            publish_direct(storage, state, args.spacing)
        else:
            print('Direct delivery is not the active provider.')
        return
    # Scheduled runs are a self-healing retry only: they never poll receipts or create posts
    # unless they just finished a batch that an earlier event could not.
    automatic = os.environ.get('GITHUB_EVENT_NAME') == 'schedule'
    try:
        publisher_run = None if args.verify_only else cloud.successful_blog_run(storage)
    except RuntimeError as error:
        if not automatic:
            raise
        print(f'Scheduled retry skipped: {error}')
        write_outputs(False, False)
        return
    articles = json.loads(subprocess.check_output(['node', str(ROOT / 'scripts/export-blog-video-sources.mjs')], cwd=ROOT, text=True, encoding='utf-8'))
    retire_superseded(state, articles)  # Saved by the render phase; plan only reads.
    slug = choose(state, articles, automatic=automatic)
    if args.validation and slug and slug != POLICY['firstArticle']:
        raise ValueError('Rollout validation is restricted to the one approved latest article.')
    if args.phase == 'plan':
        batches = state.get('videoBatches', {})
        entry = batches.get(slug, {}) if slug else {}
        generate_new = slug is not None and entry.get('status') not in ('ready', 'scheduling')
        if generate_new and automatic:
            if not RETRY_WINDOW_HOURS[0] <= local_hour() < RETRY_WINDOW_HOURS[1]:
                generate_new = False  # Too late to spread five posts today; the next retry picks it up.
            elif (entry.get('status') == AWAITING and entry.get('sourceSha') == head_sha()
                    and not cloud.find_production_deployment(storage, entry['sourceSha'])):
                generate_new = False  # Still not live: skip the expensive render job until it is.
        work_states = ('ready', 'scheduling', 'partially-scheduled', 'scheduled') + (
            ('provider-published', 'publication-needs-attention') if args.verify_only else ())
        work = generate_new or (not automatic and any(item['status'] in work_states for item in batches.values()))
        write_outputs(generate_new, work)
        print(json.dumps({'generate': generate_new, 'work': work, 'slug': slug}))
    elif args.phase == 'render':
        storage.save(state)
        attempted = set()
        while slug:
            attempted.add(slug)
            generate(storage, state, slug, publisher_run)
            slug = choose(state, articles, exclude=attempted, automatic=automatic)
        waiting = [s for s, e in state.get('videoBatches', {}).items() if e['status'] == AWAITING]
        if waiting:
            report_handoff(state, 'Waiting for the Production deployment of: ' + ', '.join(waiting) +
                           '. A scheduled retry continues automatically; act only if this persists for a day.')
    elif DIRECT:
        if not args.verify_only:
            publish_direct(storage, state, args.spacing)
    else:
        studio = publisher.Studio()
        try:
            channels = publisher.connected(studio, POLICY, verify_only=args.verify_only)
        except (publisher.StudioError, RuntimeError, ValueError) as error:
            state['socialService'] = {'status': 'blocked', 'reason': str(error),
                                      'checkedAt': datetime.now(timezone.utc).isoformat()}
            storage.save(state)
            report_handoff(state, error)
            raise SystemExit('Social access check failed; the blog and validated videos are preserved. ' + str(error))
        state['socialService'] = {'status': 'checked', 'checkedAt': datetime.now(timezone.utc).isoformat(),
                                  'blockedNetworks': {n: c['blockedReason'] for n, c in channels.items() if c.get('blockedReason')},
                                  'authRecovery': {n: c['authRecovery'] for n, c in channels.items() if c.get('authRecovery')}}
        storage.save(state)
        publish(storage, state, channels, studio, args.spacing, args.verify_only)


if __name__ == '__main__':
    main()
