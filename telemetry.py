"""Logging frequency independent of execution frequency. No automatic history deletion."""
PROFILES={
    'Balanced': (60, (30,60,120), 10),
    'Lightweight': (120,(60,120,240), 0),
    'Research': (5,(30,60,120),30),
}
def profile(config):
    return PROFILES.get(config.get('logging_profile'),PROFILES['Balanced'])

def compact_decision(d):
    """Keep actual reason and numerical evidence, omit repetitive feature dumps."""
    keys=('action','reason','running','side','prob_up','display_prob_up','forecast_status',
          'forecast_source','forecast_at','baseline_up','candidate_probability','edge_per_share',
          'spread','book_age_s','remaining_s','target','target_source','entry_type','threshold',
          'spot_proxy','up_ask','down_ask','fee_rate','choices','allocation','exit_checks','policy','memory','value_checks','opportunity_rank','opportunity_score','conservative_probability','feed_health','target_health','profile','forward_plan','forward_plans')
    return {k:d[k] for k in keys if k in d}

def compact_context(context):
    if not context:return context
    return {'signals':context.get('signals',{}),'periods':[
        {k:v for k,v in p.items() if k in ('slug','minutes','remaining','target','prob','baseline','reason','side','edge','UP','DOWN')}
        for p in context.get('periods',[])]}

def event_detail(detail):
    # Full entry evidence remains in the ledger; retain compact metadata in duplicate BUY log.
    return {k:v for k,v in detail.items() if k not in ('context','decision','market_flow')}
