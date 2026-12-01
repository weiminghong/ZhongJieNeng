"""Explicit synthetic research assumptions for isolated tests, never product defaults."""
def research_parameters(**changes):
    return dict(mode="manual",negative_power_handling="clip_zero",bid_ratio=1,fee_yuan_mwh=0,min_ratio=0,max_ratio=1.5,spread_threshold=None,ratio_step=None,max_bid_mwh=None,**{}) | changes

def research_scope():
    return dict(usage="research",research_confirmed=True,assumption_basis="明确合成的隔离测试假设，仅核对程序，不是官方费率或真实场站事实。")
