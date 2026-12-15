import time
from threading import Lock, Thread
from urllib.parse import urlparse

import requests

CHECK_SECONDS = 2


class RoundRobin:
    """Shares requests between replicas in turn, skipping any that are down."""

    def __init__(self, urls):
        self.urls = [url.strip().rstrip("/") for url in urls.split(",")]
        self.is_up = {url: True for url in self.urls}
        self.handled = {url: 0 for url in self.urls}
        self.next_turn = 0
        self.lock = Lock()

        # One checker per replica, so a slow check does not delay the others
        for url in self.urls:
            Thread(target=self.check_forever, args=(url,), daemon=True).start()

    def choose(self):
        """Return the replicas to try, starting with the one whose turn it is."""
        with self.lock:
            # If all seem down, try them all rather than give up
            replicas = [u for u in self.urls if self.is_up[u]] or self.urls

            first = self.next_turn % len(replicas)
            self.next_turn += 1

            return replicas[first:] + replicas[:first]

    def mark(self, url, is_up):
        with self.lock:
            self.is_up[url] = is_up

    def count(self, url):
        with self.lock:
            self.handled[url] += 1

    def check_forever(self, url):
        while True:
            try:
                response = requests.get(f"{url}/health", timeout=2)
                self.mark(url, response.status_code == 200)
            except requests.RequestException:
                self.mark(url, False)

            time.sleep(CHECK_SECONDS)

    def status(self):
        with self.lock:
            return {
                replica_name(url): {
                    "up": self.is_up[url], "handled": self.handled[url]
                }
                for url in self.urls
            }


def replica_name(url):
    return urlparse(url).netloc
