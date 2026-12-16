"""Construct per-channel rates from the existing perf frame records."""


def complete_pair(first, second):
    """Require adjacent full half-second frames from the same perf session."""
    return (
        first['kind'] == second['kind']
        and first['segment'] == second['segment']
        and first['full_interval']
        and second['full_interval']
        and abs(second['begin_seconds'] - first['end_seconds']) <= 0.05
        and 0.8 <= second['end_seconds'] - first['begin_seconds'] <= 1.5
    )


def counter_rates(frames, features):
    """Use scaled counts from the parser, weighted by measured interval length."""
    if not frames or not all(frame['full_interval'] for frame in frames):
        return None
    seconds = sum(frame['interval_seconds'] for frame in frames)
    if seconds <= 0:
        return None
    rates = {}
    for feature in features:
        events = [frame['events'].get(feature) for frame in frames]
        if any(event is None or not event['valid'] for event in events):
            return None
        rates[feature] = sum(event['count'] for event in events) / seconds
    return rates
