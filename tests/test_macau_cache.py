import os
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock, patch

from macau_cache import TTLCache


class TTLCacheTest(unittest.TestCase):
    def test_expiry_and_lru(self):
        clock = Mock(return_value=1000)
        cache = TTLCache(max_entries=2, clock=clock)
        loader = Mock(return_value="result")
        cache.get("search", "a", loader)
        cache.get("search", "b", loader)
        clock.return_value = 1500
        self.assertEqual(cache.get("search", "a", loader)[1],
                         {"hit": True, "age_seconds": 500, "ttl_seconds": 600})
        cache.get("search", "c", loader)
        self.assertFalse(cache.get("search", "b", loader)[1]["hit"])
        clock.return_value = 2100
        self.assertFalse(cache.get("search", "b", loader)[1]["hit"])
        self.assertEqual(len(cache._entries), 1)
        self.assertEqual(loader.call_count, 5)

    def test_byte_budget_and_oversized_entries(self):
        cache = TTLCache(max_bytes=8192)
        small = Mock(return_value=b"a" * 4096)
        big = Mock(return_value={"nested": [b"b" * 8192]})
        cache.get("search", "a", small)
        cache.get("search", "b", small)
        self.assertFalse(cache.get("search", "a", small)[1]["hit"])
        for _ in range(2):
            self.assertFalse(cache.get("search", "big", big)[1]["hit"])
        self.assertEqual(big.call_count, 2)
        self.assertTrue(cache.get("search", "a", small)[1]["hit"])

    def test_environment_override_and_disabled(self):
        with patch.dict(os.environ, {"CACHE_DEFAULT_TTL": "900", "CACHE_SEARCH_TTL": "100",
                                     "CACHE_MAX_ENTRIES": "30", "CACHE_MAX_BYTES": "2000"}, clear=True):
            cache = TTLCache.from_environment()
        self.assertEqual(cache.ttls["search"], 600)
        self.assertEqual(cache.ttls["bus_network"], 900)
        self.assertEqual((cache.max_entries, cache.max_bytes), (30, 2000))
        with patch.dict(os.environ, {"CACHE_ENABLED": "false"}, clear=True):
            disabled = TTLCache.from_environment()
        loader = Mock(return_value="result")
        for _ in range(2):
            self.assertEqual(disabled.get("search", "key", loader)[1],
                             {"hit": False, "age_seconds": 0, "ttl_seconds": 0})
        self.assertEqual(loader.call_count, 2)

    def test_concurrent_loads_share_success_or_failure_then_allow_retry(self):
        for fails in (False, True):
            with self.subTest(fails=fails):
                self.check_concurrent_load(fails)

    def check_concurrent_load(self, fails):
        cache = TTLCache()
        started, joined, release = Event(), Event(), Event()

        class ObservedFlight(Future):
            def result(self):
                joined.set()
                return super().result()

        def load():
            started.set()
            if not release.wait(5):
                raise TimeoutError("Loader was not released")
            if fails:
                raise ValueError("upstream failed")
            return "result"

        loader = Mock(side_effect=load)
        with patch("macau_cache.Future", ObservedFlight), ThreadPoolExecutor(2) as pool:
            leader = pool.submit(cache.get, "search", "same", loader)
            try:
                self.assertTrue(started.wait(5))
                follower = pool.submit(cache.get, "search", "same", loader)
                self.assertTrue(joined.wait(5))
                self.assertEqual(cache.get("search", "different", lambda: "independent")[0], "independent")
            finally:
                release.set()
            for request in (leader, follower):
                if fails:
                    with self.assertRaisesRegex(ValueError, "upstream failed"):
                        request.result(timeout=5)
                else:
                    self.assertEqual(request.result(timeout=5)[0], "result")
            loader.assert_called_once_with()
        value, cache_info = cache.get("search", "same", lambda: "retried")
        self.assertEqual((value, cache_info["hit"]), ("retried", False) if fails else ("result", True))
