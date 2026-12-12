"""Pin comparisons to a single published simulation or the unbound source."""
import json


def round_id(c, plan_id):
    rows = c.execute("""SELECT a.detail FROM energy_plan p LEFT JOIN energy_action a
        ON a.object_id=p.bundle_id AND a.kind='simulation_bundle_bound'
        WHERE p.id=?""", (plan_id,)).fetchall()
    ids = {json.loads(r[0])['session_id'] if r[0] else None for r in rows}
    if len(ids) != 1:
        raise ValueError('无法确认所选方案的唯一运行轮次')
    return ids.pop()


def same_round(c, plan_id, baseline_id):
    if round_id(c, plan_id) != round_id(c, baseline_id):
        raise ValueError('基准与当前方案不在同一运行轮次，请重新选择')
