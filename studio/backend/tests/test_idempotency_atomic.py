import threading

from studio.backend.idempotency import IdempotencyStore


def test_put_if_absent_reserves_key_atomically():
    store = IdempotencyStore()
    values = []

    def reserve(value):
        values.append(store.put_if_absent("same", value))

    threads = [threading.Thread(target=reserve, args=(value,)) for value in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert values.count(None) == 1
    assert store.get("same") in ("a", "b")
