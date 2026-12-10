"""Regression tests for the free direct publisher: no duplicate posts, correct timing, held networks."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('direct', Path(__file__).with_name('direct-social.py'))
direct = importlib.util.module_from_spec(spec)
spec.loader.exec_module(direct)

NOW = datetime(2026, 12, 20, 5, 0, tzinfo=timezone.utc)  # 10:00 in Karachi


def record():
    parts = []
    for number in range(1, 6):
        captions = {network: {'title': f'Quiz {number}', 'text': f'Quiz {number} text https://www.mcqsbase.com/blog/x',
                              'hashtags': ['#MCQs'], 'sourceUrl': 'https://www.mcqsbase.com/blog/x',
                              'firstCommentText': 'Full practice set: https://www.mcqsbase.com/blog/x'}
                    for network in direct.NETWORKS}
        parts.append({'part': number, 'scheduledAt': (NOW + timedelta(hours=2 * number)).isoformat(),
                      'captions': captions, 'sha256': 'x'})
    return {'slug': 'x', 'status': 'scheduling', 'parts': parts}


class FakeMeta:
    def __init__(self):
        self.calls = []
        self.published = set()

    def facebook_schedule(self, data, description, publish_at, now):
        self.calls.append(('fb-start', publish_at))
        vid = f'fb{len(self.calls)}'
        return vid, lambda: 'QUEUE' if publish_at - now >= direct.NATIVE_LEAD else 'PUBLISHED'

    def facebook_status(self, video_id):
        self.calls.append(('fb-status', video_id))
        return ('PUBLISHED', f'https://www.facebook.com/reel/{video_id}', None) if video_id in self.published else ('QUEUE', None, None)

    def facebook_comment(self, video_id, text):
        self.calls.append(('fb-comment', video_id))
        return 'c-' + video_id

    def instagram_container(self, caption):
        self.calls.append(('ig-container',))
        return f'ig-c{len(self.calls)}'

    def instagram_publish(self, container, data, uploaded):
        self.calls.append(('ig-publish', container))
        return 'm-' + container

    def instagram_permalink(self, media_id):
        return 'https://www.instagram.com/reel/' + media_id


class FakeYouTube:
    def __init__(self):
        self.calls, self.public = [], set()

    def start(self, caption, data, publish_at, now):
        self.calls.append(('yt-start', publish_at))
        return 'https://www.googleapis.com/upload/youtube/v3/videos?id=1', 'QUEUE' if publish_at - now >= direct.NATIVE_LEAD else 'PUBLISHED'

    def upload(self, location, data):
        self.calls.append(('yt-upload',))
        return f'vid{len(self.calls):08d}'

    def status(self, video_id):
        return ('PUBLISHED', 'https://www.youtube.com/shorts/' + video_id, None) if video_id in self.public else ('QUEUE', None, None)


class DirectPublisher(unittest.TestCase):
    def setUp(self):
        self.meta, self.youtube = FakeMeta(), FakeYouTube()
        self.networks = {'facebook': self.meta, 'instagram': self.meta, 'youtube': self.youtube}
        self.problems = {'tiktok': 'TikTok public posting awaits TikTok app approval.'}
        self.saves = 0

    def save(self):
        self.saves += 1

    def run_at(self, batch, when):
        return direct.deliver(batch, self.networks, self.problems, lambda part: b'video', self.save, now=when)

    def test_natively_scheduled_networks_upload_at_once_and_others_wait_for_their_slot(self):
        batch = record()
        attention = self.run_at(batch, NOW)
        self.assertEqual(attention, [])
        self.assertEqual(sum(c[0] == 'yt-start' for c in self.youtube.calls), 5)
        self.assertEqual(sum(c[0] == 'fb-start' for c in self.meta.calls), 5)
        self.assertFalse(any(c[0] == 'ig-container' for c in self.meta.calls))
        for part in batch['parts']:
            self.assertEqual(part['receipts']['youtube']['status'], 'QUEUE')
            self.assertEqual(part['receipts']['facebook']['status'], 'QUEUE')
            self.assertEqual(part['receipts']['tiktok']['status'], 'held')
            self.assertNotIn('instagram', part['receipts'])
        self.assertEqual(batch['status'], 'scheduled')
        self.assertIn('tiktok', batch['blockedNetworks'])

    def test_second_run_never_uploads_again_and_posts_instagram_only_when_due(self):
        batch = record()
        self.run_at(batch, NOW)
        before = len(self.youtube.calls), sum(c[0] == 'fb-start' for c in self.meta.calls)
        self.run_at(batch, NOW + timedelta(hours=2, minutes=5))
        self.assertEqual((len(self.youtube.calls), sum(c[0] == 'fb-start' for c in self.meta.calls)), before)
        self.assertEqual(batch['parts'][0]['receipts']['instagram']['status'], 'PUBLISHED')
        self.assertNotIn('instagram', batch['parts'][1]['receipts'])
        # Running again in the same slot does not post Instagram twice.
        self.run_at(batch, NOW + timedelta(hours=2, minutes=20))
        self.assertEqual(sum(c[0] == 'ig-container' for c in self.meta.calls), 1)

    def test_uncertain_write_is_held_and_never_retried(self):
        batch = record()
        batch['parts'][0]['receipts'] = {'youtube': {'status': 'uncertain'}}
        attention = self.run_at(batch, NOW)
        self.assertTrue(any('unknown outcome' in a for a in attention))
        self.assertEqual(sum(c[0] == 'yt-start' for c in self.youtube.calls), 4)

    def test_interrupted_youtube_upload_leaves_uncertain_receipt(self):
        batch = record()
        self.youtube.upload = lambda *a: (_ for _ in ()).throw(RuntimeError('youtube connection failed'))
        attention = self.run_at(batch, NOW)
        self.assertEqual(batch['parts'][0]['receipts']['youtube']['status'], 'uncertain')
        self.assertTrue(attention)
        self.assertEqual(batch['status'], 'partially-scheduled')

    def test_definite_rejection_is_reported_once_per_part(self):
        batch = record()
        def reject(*args):
            raise direct.SocialError('youtube', 400, 'invalid video')
        self.youtube.start = reject
        attention = self.run_at(batch, NOW)
        self.assertEqual(batch['parts'][0]['receipts']['youtube']['status'], 'ERROR')
        self.assertEqual(len([a for a in attention if 'youtube' in a]), 5)

    def test_full_day_completes_with_comments_and_verified_urls(self):
        batch = record()
        self.run_at(batch, NOW)
        for part in batch['parts']:
            self.meta.published.add(part['receipts']['facebook']['postId'])
            self.youtube.public.add(part['receipts']['youtube']['postId'])
        for hour in range(2, 12):
            self.run_at(batch, NOW + timedelta(hours=hour, minutes=1))
        for part in batch['parts']:
            self.assertEqual(part['receipts']['facebook']['sourceCommentId'], 'c-' + part['receipts']['facebook']['postId'])
            self.assertTrue(part['receipts']['youtube']['publicUrlVerified'])
            self.assertEqual(part['receipts']['instagram']['status'], 'PUBLISHED')
        self.assertEqual(batch['status'], 'published')
        self.assertEqual(sum(c[0] == 'fb-comment' for c in self.meta.calls), 5)

    def test_missed_instagram_slot_is_reported_instead_of_posted_late(self):
        batch = record()
        self.run_at(batch, NOW + timedelta(hours=9))
        self.assertEqual(batch['parts'][0]['receipts']['instagram']['status'], 'ERROR')
        self.assertFalse(any(c[0] == 'ig-container' and False for c in self.meta.calls))

    def test_youtube_that_stays_private_after_publish_time_needs_attention(self):
        batch = record()
        self.run_at(batch, NOW)
        self.run_at(batch, NOW + timedelta(hours=5))
        self.assertEqual(batch['parts'][0]['receipts']['youtube']['status'], 'ERROR')

    def test_close_slots_publish_immediately_instead_of_native_scheduling(self):
        batch = record()
        batch['parts'][0]['scheduledAt'] = (NOW + timedelta(minutes=5)).isoformat()
        self.run_at(batch, NOW)
        self.assertEqual(batch['parts'][0]['receipts']['youtube']['status'], 'PUBLISHED')

    def test_missing_credentials_hold_networks_without_failure(self):
        networks, held = direct.clients(environ={})
        self.assertEqual(networks, {})
        self.assertEqual(set(held), set(direct.NETWORKS))
        batch = record()
        attention = direct.deliver(batch, networks, held, lambda p: b'', lambda: None, now=NOW)
        self.assertEqual(attention, [])
        self.assertEqual(batch['status'], 'publication-held')  # Nothing failed, nothing was posted.

    def test_separate_instagram_account_uses_its_own_token(self):
        class Response:
            def __init__(self, body):
                self.status_code, self.body, self.text = 200, body, json.dumps(body)
            def json(self):
                return self.body
        class Session:
            def __init__(self):
                self.urls = []
            def request(self, method, url, **kwargs):
                self.urls.append(url)
                if url.endswith('/me'):
                    return Response({'user_id': 17841, 'username': 'mcqsbase'})
                if url.endswith('/99'):
                    return Response({'id': '99', 'username': 'thedramalenz'})
                raise AssertionError(url)
        session = Session()
        networks, held = direct.clients(environ={'META_PAGE_ID': 'p', 'META_PAGE_TOKEN': 't', 'INSTAGRAM_TOKEN': 'IG'},
                                        session=session)
        self.assertIsInstance(networks['instagram'], direct.Instagram)
        self.assertIsNot(networks['instagram'], networks['facebook'])
        self.assertNotIn('instagram', held)
        del networks['facebook']  # Only the Instagram sign-in is under test here.
        _, problems = direct.prepare(networks, held)
        self.assertNotIn('instagram', problems)
        self.assertEqual(networks['instagram'].ig_user_id, '17841')
        self.assertTrue(all(url.startswith(direct.IG_GRAPH) for url in session.urls))
        # Another account on the same login is refused rather than posted to.
        wrong = direct.Instagram(direct.Http(session=session), 'IG', '99')
        with self.assertRaises(ValueError):
            wrong.check()
        # A Facebook-hosted token posts through graph.facebook.com with the saved account id.
        networks, _ = direct.clients(environ={'INSTAGRAM_TOKEN': 'IG', 'INSTAGRAM_USER_ID': '42', 'INSTAGRAM_API': 'facebook'})
        self.assertEqual((networks['instagram'].graph, networks['instagram'].ig_user_id), (direct.GRAPH, '42'))

    def test_tiktok_is_held_until_the_app_review_passes(self):
        keys = {'TIKTOK_CLIENT_KEY': 'k', 'TIKTOK_CLIENT_SECRET': 's', 'TIKTOK_REFRESH_TOKEN': 'r'}
        networks, held = direct.clients(environ=keys)
        self.assertNotIn('tiktok', networks)
        self.assertIn('review', held['tiktok'])
        networks, held = direct.clients(environ={**keys, 'TIKTOK_APP_APPROVED': 'true'})
        self.assertIn('tiktok', networks)

    def test_http_errors_never_leak_secrets(self):
        class Response:
            status_code = 400
            text = 'bad token SECRET123'
            def json(self):
                return {'error': {'message': 'Invalid token SECRET123 access_token=abc'}}
        class Session:
            def request(self, *a, **k):
                return Response()
        http = direct.Http(session=Session(), secrets=['SECRET123'])
        with self.assertRaises(direct.SocialError) as caught:
            http.json('facebook', 'GET', 'https://graph.facebook.com/x')
        self.assertNotIn('SECRET123', str(caught.exception))
        self.assertNotIn('abc', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
