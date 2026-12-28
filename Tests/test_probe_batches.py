from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import unittest

from features import auto, change


def check_private_batches(command):
    sizes = [10, 10, 3]
    gates = [Barrier(n, timeout=4) for n in sizes]
    deleted = []

    def tg(method, payload):
        assert payload["chat_id"] == 7
        if method == "forwardMessage":
            mid = payload["message_id"]
            assert len(deleted) == mid // 10
            gates[mid // 10].wait()
            return {"ok": True, "result": {"message_id": 100 + mid, "video": {"file_id": str(mid)}}}
        assert method == "deleteMessages"
        deleted.append(payload["message_ids"])
        return {"ok": True}

    if command == "change":
        rows = list(change._change_probes(tg, -123, 0, 22, 7, False))
    else:
        rows = []
        with patch.object(auto, "_check_cancel"), ThreadPoolExecutor(max_workers=10) as pool:
            for start in range(0, 23, 10):
                rows.extend(change._probe_batch(
                    tg, 7, pool, range(start, min(start + 10, 23)),
                    lambda mid: auto._inspect_one(tg, 7, -123, mid),
                    lambda msg, mid: msg))
    assert [r[1]["message_id"] for r in rows] == list(range(100, 123))
    assert deleted == [list(range(100, 110)), list(range(110, 120)), list(range(120, 123))]


def check_failed_analysis(test):
    deleted = []

    def tg(method, payload):
        deleted.extend(payload["message_ids"])
        return {"ok": True}

    def analyse(msg, mid):
        if mid == 1:
            raise ValueError("invalid metadata")

    with ThreadPoolExecutor(max_workers=10) as pool, test.assertRaisesRegex(ValueError, "invalid metadata"):
        change._probe_batch(tg, 7, pool, range(10),
                            lambda mid: (mid, {"message_id": 100 + mid}, None), analyse)
    assert deleted == list(range(100, 110))


class ProbeTests(unittest.TestCase):
    def test_change_batches(self):
        check_private_batches("change")

    def test_auto_batches(self):
        check_private_batches("auto")

    def test_failed_analysis_still_cleans_batch(self):
        check_failed_analysis(self)
