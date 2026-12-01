"""Causal signed IIE; no driver QPS or latency is available to this controller."""
import math


class SignedIIE:
    def __init__(self, features, baseline_frames, floor, tau, consecutive):
        self.features, self.n, self.floor = list(features), baseline_frames, floor
        self.tau, self.k = tau, consecutive
        self.history, self.baseline, self.streak, self.expanded = [], None, 0, False

    def update(self, rates):
        if rates is None or any(p not in rates or not math.isfinite(rates[p]) or rates[p] < 0 for p in self.features):
            self.streak = 0
            return {"state": "invalid", "streak": 0}
        if self.baseline is None:
            self.history.append({p: rates[p] for p in self.features})
            if len(self.history) < self.n:
                return {"state": "fitting", "baseline_frames": len(self.history)}
            self.baseline = {p: sum(row[p] for row in self.history) / self.n for p in self.features}
            return {"state": "baseline_ready", "baseline": self.baseline,
                    "floored_features": [p for p in self.features if self.baseline[p] < self.floor]}
        terms = {p: (rates[p] - self.baseline[p]) / max(self.baseline[p], self.floor) for p in self.features}
        value = sum(terms.values()) / len(terms)
        self.streak = self.streak + 1 if value > self.tau else 0
        return {"state": "observed", "iie": value, "absolute_diagnostic": sum(abs(x) for x in terms.values()) / len(terms),
                "terms": terms, "streak": self.streak, "trigger": not self.expanded and self.streak >= self.k}


class PerfFrames:
    def __init__(self, path, events, min_runtime):
        self.path, self.events, self.min_runtime = path, list(events), min_runtime
        self.offset, self.tail, self.pending, self.last_time = 0, "", {}, 0.0

    def poll(self):
        if not self.path.exists():
            return []
        with self.path.open() as handle:
            handle.seek(self.offset)
            text = self.tail + handle.read()
            self.offset = handle.tell()
        lines = text.split("\n")
        self.tail = lines.pop()
        ready = []
        for line in lines:
            fields = line.split(";")
            if len(fields) < 6 or line.startswith("#"):
                continue
            try:
                t = float(fields[0])
            except ValueError:
                continue
            event = fields[3].strip()
            if event not in self.events:
                continue
            try:
                count, runtime = float(fields[1]), float(fields[5])
                valid = math.isfinite(count) and count >= 0 and runtime >= self.min_runtime
            except ValueError:
                count, runtime, valid = None, None, False
            bucket = self.pending.setdefault(t, {})
            bucket[event] = {"count": count, "runtime_percent": runtime, "valid": valid}
            if all(p in bucket for p in self.events):
                delta = t - self.last_time
                valid = delta > 0 and all(bucket[p]["valid"] for p in self.events)
                ready.append({"perf_seconds": t, "interval_seconds": delta, "valid": valid, "events": bucket,
                              "rates": {p: bucket[p]["count"] / delta for p in self.events} if valid else None})
                self.last_time = t
                del self.pending[t]
        return ready
