"""Real HTTP/Ruby regressions for independent workers sharing one connection."""
import io
from pathlib import Path
import ssl
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from acquisition import Downloader
from common import CrawlError, Store
from test_downloader import FixtureServer, Handler
from wayback_transport import SharedWayback, current_transport


class RelayTransportTests(unittest.TestCase):
    def test_loopback_relay_rotates_shared_connection_and_preserves_wayback_tls(self):
        with tempfile.TemporaryDirectory() as temporary, FixtureServer() as server:
            root = Path(temporary)
            key, cert = root / 'key.pem', root / 'cert.pem'
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256',
                            '-nodes', '-subj', '/CN=web.archive.org', '-addext', 'subjectAltName=DNS:web.archive.org',
                            '-keyout', str(key), '-out', str(cert), '-days', '1'], check=True, capture_output=True)
            names = []
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            context.set_servername_callback(lambda sock, name, context: names.append(name))
            server.socket = context.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            shared = SharedWayback(threading.Event())
            store = Store(root / 'capture')
            try:
                args = SimpleNamespace(delay=0, bytes_per_second=0, max_requests=33,
                                       max_page_bytes=4096, max_bytes=8192, max_seconds=20)
                job = {'op': 'capture_file', 'url': 'http://guild.example/', 'timestamp': '20000101000000',
                       'from': '19990101000000', 'to': '20061231235959', 'destination': str(root / 'capture.html')}
                with patch.dict('os.environ', {'EQARCHIVES_WAYBACK_RELAY_PORT': str(server.server_port),
                                               'SSL_CERT_FILE': str(cert)}), shared.bind():
                    client = Downloader(store, args)
                    for _ in range(33):
                        client.call(job)
                    client.close()
                self.assertEqual((root / 'capture.html').read_bytes(), server.body)
                self.assertEqual(store.get('wayback_transport')['requests'], 33)
                self.assertEqual(store.get('wayback_transport')['connections'], 2)
                self.assertEqual(names, ['web.archive.org'] * 2)
                self.assertEqual(server.hosts, ['web.archive.org'] * 33)
            finally:
                store.close()
                shared.close()
                server.shutdown()
                thread.join(2)


class SharedTransportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.server = FixtureServer()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.stop = threading.Event()
        self.shared = SharedWayback(self.stop, 'http://127.0.0.1:' + str(self.server.server_port))
        self.addCleanup(self.close)

    def close(self):
        self.shared.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        self.temporary.cleanup()

    def args(self, **overrides):
        # Simulate saved plans with the previous connection policy. The shared
        # portal must apply its current policy without rewriting their budgets.
        return SimpleNamespace(**{'delay': 3, 'bytes_per_second': 131072, 'max_requests': 2,
            'max_page_bytes': 4096, 'max_bytes': 8192, 'max_seconds': 30, **overrides})

    def job(self, name):
        return {'op': 'capture_file', 'url': f'http://{name}.example/', 'timestamp': '20000101000000',
                'from': '19990101000000', 'to': '20061231235959', 'destination': str(self.root / (name + '.html'))}

    def test_workers_take_fair_turns_and_keep_one_connection_with_separate_durable_budgets(self):
        entered, release = threading.Event(), threading.Event()
        errors, usage = [], {}
        original = self.shared.request

        def gated(job):
            if not entered.is_set():
                entered.set()
                assert release.wait(5)
            return original(job)

        def work(name, count):
            store = Store(self.root / name)
            try:
                with self.shared.bind():
                    client = Downloader(store, self.args(max_requests=count))
                    for _ in range(count):
                        client.call(self.job(name))
                    with self.assertRaisesRegex(CrawlError, 'Cumulative Wayback budget'):
                        client.call(self.job(name))
                    client.close()
                    with self.assertRaisesRegex(CrawlError, 'session is closed'):
                        client.call(self.job(name))
                    usage[name] = store.get('wayback_transport')
                    with self.assertRaisesRegex(CrawlError, 'Cumulative Wayback budget'):
                        Downloader(store, self.args(max_requests=count))
            except BaseException as error:
                errors.append(error)
            finally:
                store.close()

        with patch.object(self.shared, 'request', side_effect=gated):
            capture = threading.Thread(target=work, args=('capture', 2))
            candidate = threading.Thread(target=work, args=('candidate', 1))
            capture.start()
            self.assertTrue(entered.wait(5))
            candidate.start()
            limit = time.monotonic() + 5
            while not self.shared.waiters and time.monotonic() < limit:
                time.sleep(.01)
            self.assertEqual(len(self.shared.waiters), 1)
            release.set()
            capture.join(5)
            candidate.join(5)
        self.assertFalse(capture.is_alive() or candidate.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual([url.split('http://')[1] for url, _ in self.server.requests],
                         ['capture.example/', 'candidate.example/', 'capture.example/'])
        self.assertEqual(self.server.connections, 1)
        self.assertEqual(usage['capture']['requests'], 2)
        self.assertEqual(usage['candidate']['requests'], 1)
        self.assertEqual(usage['candidate']['bytes'], len(self.server.body))
        self.assertEqual(usage['capture']['bytes'], 2 * len(self.server.body))
        # Three serial requests finish without fixed one/three-second sleeps,
        # even though both sessions carry legacy pacing settings.
        self.assertLess(self.server.requests[-1][1] - self.server.requests[0][1], 1.5)
        self.assertIsNone(current_transport.get())
        self.assertTrue(self.shared.healthy())

    def test_two_requests_can_arrive_before_either_finishes_and_a_third_waits(self):
        self.shared = SharedWayback(self.stop, self.shared.origin, streams=2)
        arrivals, errors = [], []
        changed = threading.Condition()
        release = threading.Event()

        class GatedHandler(Handler):
            def do_GET(self):
                with changed:
                    arrivals.append(self.path)
                    changed.notify_all()
                if release.wait(5):
                    super().do_GET()

        self.server.RequestHandlerClass = GatedHandler

        def capture(name):
            store = Store(self.root / name)
            try:
                with self.shared.bind():
                    client = Downloader(store, self.args())
                    client.call(self.job(name))
                    client.close()
                self.assertEqual(store.get('wayback_transport')['requests'], 1)
            except BaseException as error:
                errors.append(error)
            finally:
                store.close()

        threads = [threading.Thread(target=capture, args=(f'site{n}',)) for n in range(3)]
        threads[0].start()
        threads[1].start()
        try:
            with changed:
                self.assertTrue(changed.wait_for(lambda: len(arrivals) == 2, timeout=5))
            threads[2].start()
            deadline = time.monotonic() + 2
            while not self.shared.waiters and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual(len(self.shared.waiters), 1)
            self.assertEqual(len(arrivals), 2)
        finally:
            release.set()
            for thread in threads:
                if thread.ident is not None:
                    thread.join(5)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(errors, [])
        self.assertEqual(self.server.connections, 2)
        self.assertEqual(len(arrivals), 3)

    def test_rate_limit_on_one_stream_stops_a_request_on_the_other(self):
        self.shared = SharedWayback(self.stop, self.shared.origin, streams=2)
        self.server.statuses = [429, 200]
        config = {'max_seconds': 1, 'max_requests': 4, 'max_response_bytes': 4096, 'max_total_bytes': 8192}
        responses = []

        def limited():
            with self.shared.turn(time.monotonic() + 5):
                responses.append(self.shared.request({**self.job('limited'), 'transport': config}))

        # Reserve the other slot throughout so both requests use different Ruby clients.
        with self.shared.turn(time.monotonic() + 5):
            peer = threading.Thread(target=limited)
            peer.start()
            peer.join(4)
            self.assertFalse(peer.is_alive())
            after = self.shared.request({**self.job('other'), 'transport': config})
        self.assertFalse(responses[0]['ok'])
        self.assertEqual(responses[0]['transport']['requests'], 1)
        self.assertFalse(after['ok'])
        self.assertIn('wall-clock budget', after['error'])
        self.assertEqual(after['transport']['requests'], 0)
        self.assertEqual(len(self.server.requests), 1)

    def test_resumed_plan_uses_unlimited_bandwidth_and_retains_saved_limits_and_usage(self):
        self.server.body = b'x' * (2 * 1024**2)
        store = Store(self.root / 'capture')
        legacy = self.args(bytes_per_second=100, max_requests=7, max_page_bytes=3 * 1024**2,
                           max_bytes=5 * 1024**2, max_seconds=6)
        store.set('saved_limits', vars(legacy))
        store.set('wayback_transport', {'requests': 5, 'bytes': 50, 'seconds': 2})
        try:
            with self.shared.bind():
                client = Downloader(store, legacy)
                result = client.call(self.job('capture'))
                client.close()
            self.assertEqual((self.root / 'capture.html').read_bytes(), self.server.body)
            self.assertEqual(result['bytes'], len(self.server.body))
            self.assertEqual(store.get('saved_limits'), vars(legacy))
            usage = store.get('wayback_transport')
            self.assertEqual(usage['requests'], 6)
            self.assertEqual(usage['bytes'], 50 + len(self.server.body))
            self.assertGreaterEqual(usage['seconds'], 2)
            self.assertLess(usage['seconds'], 6)
        finally:
            store.close()

    def test_shared_backoff_survives_a_session_hitting_its_time_budget(self):
        self.server.statuses = [429, 200]
        store = Store(self.root / 'capture')
        other = Store(self.root / 'candidate')
        try:
            with self.shared.bind():
                first = Downloader(store, self.args(max_seconds=.2))
                with self.assertRaisesRegex(CrawlError, 'wall-clock budget'):
                    first.call(self.job('capture'))
                first.close()
                second = Downloader(other, self.args())
                second.call(self.job('candidate'))
                second.close()
            self.assertGreaterEqual(self.server.requests[1][1] - self.server.requests[0][1], 4.9)
            self.assertEqual(self.server.connections, 1)
            self.assertEqual(store.get('wayback_transport')['requests'], 1)
            self.assertEqual(other.get('wayback_transport')['requests'], 1)
        finally:
            store.close()
            other.close()

    def test_waiting_counts_toward_deadline_without_charging_other_jobs_requests(self):
        self.waiting_client(stopping=False)

    def test_shutdown_wakes_waiters_without_starting_another_request(self):
        self.waiting_client(stopping=True)

    def waiting_client(self, stopping):
        errors, usage = [], []
        def work():
            store = Store(self.root / 'candidate')
            try:
                with self.shared.bind():
                    client = Downloader(store, self.args(max_seconds=.15 if not stopping else 20))
                    try:
                        client.call(self.job('candidate'))
                    except CrawlError as error:
                        errors.append(str(error))
                    usage.append(store.get('wayback_transport'))
                    client.close()
            finally:
                store.close()
        with self.shared.turn(time.monotonic() + 10):
            thread = threading.Thread(target=work)
            thread.start()
            if stopping:
                self.stop.set()
                self.shared.wake()
            thread.join(3)
            self.assertFalse(thread.is_alive())
        self.assertIn('Worker stopped' if stopping else 'wall-clock budget', errors[0])
        self.assertEqual(self.server.requests, [])
        self.assertEqual(usage[0].get('requests', 0), 0)
        if not stopping:
            self.assertGreaterEqual(usage[0]['seconds'], .15)
        self.assertEqual(list(self.shared.waiters), [])

    def test_lost_response_pauses_every_worker_and_preserves_uncertain_reservation(self):
        process = Mock(stdout=io.StringIO('invalid output\n'))
        process.poll.return_value = None
        store = Store(self.root / 'candidate')
        try:
            with patch('wayback_transport.subprocess.Popen', return_value=process), self.shared.bind():
                client = Downloader(store, self.args())
                with self.assertRaisesRegex(CrawlError, 'upstream output omitted'):
                    client.call(self.job('candidate'))
                self.assertFalse(self.shared.healthy())
                saved = store.get('wayback_transport')
                self.assertEqual((saved['requests'], saved['bytes']), (2, 8192))
                with self.assertRaisesRegex(CrawlError, 'worker recovery'):
                    client.call(self.job('candidate'))
                self.assertEqual(process.stdin.write.call_count, 1)
                client.close()
        finally:
            store.close()


if __name__ == '__main__':
    unittest.main()
