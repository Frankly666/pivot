from pivot_app.decision import Lookup
from pivot_app.turns import make_plan
from pivot_ledger import Ledger, TaskSpec
from pivot_ledger.turn_commit import TurnCommit


def test_previous_conversation_and_card(database):
    ledger = Ledger(database)
    session = 'user:primary'
    for index, (text,reply) in enumerate([
        ('溪谷分站，统计两个班次。','一共15人。'),
        ('溪谷分站，只保留早班，给我最新口径。','只计早班，共6人。'),
        ('另一个问题。','无关消息。')]):
        m = ledger.accept_message(session, f'u{index}', text, channel='web')
        c = ledger.claim_turn(m.turn_id,'owner')
        ledger.commit_turn(TurnCommit(m.turn_id,'owner',c.attempt,reply))
    card = ledger.create_task('history',TaskSpec('湖滨分站','核算','research'))
    message = ledger.accept_message(session,'mixed','请回顾溪谷分站最新口径及湖滨分站进度。',channel='web')
    plan = make_plan(message.turn_id,'owner',1,Lookup(task_id=card.id),None,ledger=ledger,message=message)
    assert not plan.effects and card.id in plan.reply
    assert '只计早班，共6人' in plan.reply
    assert '15人' not in plan.reply and '无关消息' not in plan.reply
    ledger.dispose()
