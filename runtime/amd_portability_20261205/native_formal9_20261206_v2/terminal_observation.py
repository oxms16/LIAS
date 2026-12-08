"""Keep a normal end-of-work observation without inventing a classification/action."""
REASONS={'LC_completed_before_resource_request','LC_completed_before_actuator','LC_completed_during_RF_observation'}


def censor_ticket(control,ticket,prediction,ledger,seconds,reason):
    assert control.mode in ('I','C') and control.pending==ticket
    assert reason in REASONS
    ledger.append(dict(ticket=dict(ticket),prediction=prediction,observed_seconds=seconds,
        reason=reason,normal_LC_completion=True,resource_action_applied=False))
    control.finish(ticket,None)
