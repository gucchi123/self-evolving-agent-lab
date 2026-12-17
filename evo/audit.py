"""監査ログ: 1 行 1 操作・ハッシュの鎖。承認・引用の検査・期限の計算を記録。"""
import hashlib
import json
import time


def _canon(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class AuditChain:
    def __init__(self):
        self.entries = []

    def append(self, actor, action, data, ts=None):
        prev = self.entries[-1]["hash"] if self.entries else "0" * 64
        entry = {
            "seq": len(self.entries),
            "ts": ts if ts is not None else round(time.time(), 3),
            "actor": actor,
            "action": action,
            "data": data,
            "prev_hash": prev,
        }
        entry["hash"] = hashlib.sha256((prev + _canon({
            "seq": entry["seq"], "ts": entry["ts"], "actor": actor,
            "action": action, "data": data})).encode("utf-8")).hexdigest()
        self.entries.append(entry)
        return entry

    def verify(self):
        prev = "0" * 64
        for e in self.entries:
            h = hashlib.sha256((prev + _canon({
                "seq": e["seq"], "ts": e["ts"], "actor": e["actor"],
                "action": e["action"], "data": e["data"]})).encode("utf-8")).hexdigest()
            if h != e["hash"] or e["prev_hash"] != prev:
                return False
            prev = e["hash"]
        return True

    def to_list(self):
        return list(self.entries)
