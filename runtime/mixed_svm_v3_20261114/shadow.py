"""Verbatim accepted routing table, shadow observations only; no actions."""
def route(e,a,i,mode):
    if mode=='R':return bool(e),False,'original_EIE_only' if e else 'none'
    assert mode=='C'
    if a:return True,i is True,'aux_confirmed'
    if e and i is False:return True,False,'original_without_confirmed_internal'
    if e and i is True:return False,True,'original_deferred_internal_priority'
    if i is True:return False,True,'internal_only'
    return False,False,'original_pending_internal' if e else 'none'


def observe(channels,iie):
    e=channels['original10'];a=channels['stall2_per_instruction']
    state=True if iie['alarm'] else False if iie['ready'] and not iie['above'] else None
    rf,ii,reason=route(bool(e.get('alarm')),bool(a.get('alarm')),state,'C')
    rf=bool(rf and (e.get('ready',False) or a.get('ready',False)))
    return dict(iie_state=state,would_request_classifier=rf,would_request_iie_cpu=bool(ii),reason=reason,
                actual_alarm_classifier_call=None,actual_resource_action=None,
                scope='Shadow permission only; continuous same-interval diagnostic is not a fresh alarm-triggered call.')
