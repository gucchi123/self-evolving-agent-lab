"""127.0.0.1 以外の bind を拒否する起動時 self-check。

コンソール (8880) とタスク配信 (8881) は起動前に必ずこれを通す。外部へは何も送らない。
"""

LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


class NonLoopbackBindError(SystemExit):
    pass


def assert_loopback(host: str) -> str:
    """host が loopback でなければ起動を止める。戻り値は正規化した host。"""
    h = (host or "").strip()
    if h not in LOOPBACK_HOSTS:
        raise NonLoopbackBindError(
            f"[net_guard] 拒否: {host!r} は loopback ではない。"
            " このキットは 127.0.0.1 のみに bind する (外部公開しない)。"
        )
    return h


def is_loopback(host: str) -> bool:
    return (host or "").strip() in LOOPBACK_HOSTS
