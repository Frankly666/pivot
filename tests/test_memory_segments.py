from types import SimpleNamespace

from pivot_app.compression import compress, segments
from pivot_ledger import Ledger
from pivot_ledger.memory import memory, pick, save
from pivot_ledger.turn_commit import TurnCommit


async def test_oversize_leader_atomic_segments(database):
    ledger = Ledger(database)
    sid = 'daily:segmented'
    original = 'a' * 3650 + '修订后使用新单位'
    reply = 'b' * 31000 + '最后一段'
    for i in range(3):
        msg = ledger.accept_message(sid, str(i), original if not i else str(i), channel='web')
        c = ledger.claim_turn(msg.turn_id, 'x')
        ledger.commit_turn(TurnCommit(msg.turn_id, 'x', c.attempt, reply if not i else '收到'))
    data, cursor, pairs = pick(ledger)
    parts = list(segments(pairs))
    assert all(sum(len(text) for _, text in group) <= 6000 for group in parts)
    assert ''.join(text for group in parts for _, text in group) == original + reply
    requests = []

    async def stream(_system, messages, _tools):
        requests.append(messages)
        yield SimpleNamespace(kind='text_delta', text='阶段摘要')
        yield SimpleNamespace(kind='error' if len(requests) == 2 else 'message_end')

    runner = SimpleNamespace(_ledger=ledger, _turn_stream=lambda _: (stream, None))
    await compress(runner, data, cursor, pairs)
    with ledger.readonly() as db:
        assert not memory(db, sid).get('cursor')
    assert len(requests) == 2
    assert save(ledger, data, cursor, '模型漏掉了尾部')
    with ledger.readonly() as db:
        assert '修订后使用新单位' in memory(db, sid)['user_excerpts'][0]
        assert not memory(db, 'other')
    ledger.dispose()
