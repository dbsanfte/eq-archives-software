"""Fair sharing of a bounded pool of persistent Wayback connections.

Worker contexts opt in; standalone operator commands retain their own client.
Each turn is one bounded downloader command, never an entire site or campaign.
"""
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from common import CrawlError

current_transport = ContextVar('wayback_transport', default=None)


class TransportUnavailable(CrawlError):
    """A stopped worker must pause, rather than skip sites or start paid work."""


class SharedWayback:
    def __init__(self, stop, origin=None, *, streams=1):
        self.stop = stop
        self.origin = origin  # Only the Ruby client's loopback fixture is allowed.
        self.condition = threading.Condition()
        self.waiters = deque()
        self.processes = [None] * streams
        self.available = deque(range(streams))
        self.local = threading.local()
        self.cooldown = None
        self.failed = False

    @contextmanager
    def bind(self):
        token = current_transport.set(self)
        try:
            yield
        finally:
            current_transport.reset(token)

    @contextmanager
    def turn(self, deadline):
        ticket = object()
        slot = None
        with self.condition:
            self.waiters.append(ticket)
        try:
            with self.condition:
                while True:
                    self.require_available()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise CrawlError('Wayback wall-clock budget reached while waiting for transport')
                    if self.available and self.waiters[0] is ticket:
                        slot = self.available.popleft()
                        self.waiters.popleft()
                        self.condition.notify_all()
                        break
                    self.condition.wait(min(remaining, 1))
            self.local.slot = slot
            yield
        finally:
            with self.condition:
                if slot is None:
                    self.waiters.remove(ticket)
                else:
                    del self.local.slot
                    self.available.appendleft(slot)
                self.condition.notify_all()

    def request(self, job):
        """Called only by the turn holder; limits and accounting belong to it."""
        # Match upstream PR #280: persistent serial requests, no fixed sleeps.
        # The portal's connection policy also applies to resumed legacy plans.
        # Their saved cumulative budgets and source approvals remain unchanged.
        job = {**job, 'transport': {**job['transport'], 'delay': 0, 'bytes_per_second': 0}}
        try:
            slot = self.local.slot
            process = self.processes[slot]
            if process is None:
                with self.condition:
                    if len(self.processes) > 1 and self.cooldown is None:
                        self.cooldown = tempfile.NamedTemporaryFile(prefix='eqarchives-wayback-cooldown-')
                        self.cooldown.write(b'0')
                        self.cooldown.flush()
                    env = {**os.environ, 'EQARCHIVES_WAYBACK_COOLDOWN_FILE': self.cooldown.name} if self.cooldown else None
                process = subprocess.Popen(['ruby', str(Path(__file__).with_name('downloader.rb'))],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)
                self.processes[slot] = process
            if self.origin:
                job = {**job, 'transport': {**job['transport'], 'origin': self.origin}}
            process.stdin.write(json.dumps(job) + '\n')
            process.stdin.flush()
            response = json.loads(process.stdout.readline())
            if not isinstance(response, dict) or type(response.get('ok')) is not bool or not isinstance(response.get('transport'), dict):
                raise ValueError('Invalid transport response')
            return response
        except (OSError, ValueError):
            # Stop new turns if one child's usage is uncertain. In-flight work
            # can still report receipts before the lease holder shuts down.
            self.failed = True
            self.wake()
            raise TransportUnavailable('Shared Wayback transport stopped; upstream output omitted') from None

    def require_available(self):
        if self.stop.is_set():
            raise TransportUnavailable('Worker stopped; resume explicitly')
        if not self.healthy():
            raise TransportUnavailable('Shared Wayback transport stopped; resume explicitly after worker recovery')

    def healthy(self):
        return not self.failed and all(process is None or process.poll() is None for process in self.processes)

    def wake(self):
        with self.condition:
            self.condition.notify_all()

    def close(self):
        # The process lease holder calls this only after every worker stopped.
        for slot, process in enumerate(self.processes):
            if process is None:
                continue
            try:
                process.stdin.close()
            except OSError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)
            process.stdout.close()
            self.processes[slot] = None
        if self.cooldown is not None:
            self.cooldown.close()
            self.cooldown = None
