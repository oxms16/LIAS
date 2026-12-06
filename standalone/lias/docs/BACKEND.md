# Connecting a hardware backend

`LiasService(config, backend).step()` executes one synchronous acquisition and
decision step. The caller owns repetition, stop conditions and error recovery.
See `examples/run_service.py` for an executable in-memory implementation.

| Method | Contract |
|---|---|
| `collect_detection(features, interval_seconds)` | Collect precisely the requested duration; return scaled event rates, `valid`, `full_interval`, `begin_seconds`, `end_seconds`, `observed_seconds` |
| `collect_classification(features, interval_seconds)` | Pause detection; acquire a fresh independent complete raw-count interval after the request; return `counts` and the same validity/timestamp fields |
| `read_allocation()` | Return `Allocation(cores, ways)` from verified actual resources |
| `apply(target)` | Enforce ownership and global budgets, change CPU/cache resources, and maintain complementary BE partitions |
| `monotonic()` | Return the same monotonic clock used for all collection timestamps |

The time ordering is `0 <= begin_seconds < end_seconds <= observed_seconds`.
`observed_seconds` is the timestamp at which the sample became available, not
the interval duration. No overlapping or reordered intervals are accepted.
Validate event-runtime ratios, process identity and physical interval completeness
in the collector. Set invalid flags when acquisition fails; never replace missing
counters by zero. The initial read-back must match the configured initial allocation.

The default acquisition interval is 1 s. In I/C mode, a verified resource change
starts 10 valid 0.5 s IIE samples. Adjacent half-frames are combined into complete
normal frames for EIE/A/reference updates. The engine requests the interval;
the adapter must honor it rather than sleeping at a fixed cadence.

If RF is requested, use the configured ordered `rf_features` and raw counts,
not the rates used by detection. Example models require their corresponding
hardware events; changing feature order or hardware requires validation.

`complete` requires agreement between target and read-back, and an action
verification timestamp after relevant collection. Resource execution belongs
entirely to the backend. `cancel` only clears pending algorithm state; it cannot
undo a partially applied hardware change. On an exception, stop the service,
restore and verify resources before deciding how to create/resume an engine.
Do not silently retry a possibly partial action.

The bundled simulated backend demonstrates I-only control, so RF collection is
deliberately unused there. B/C adapters must implement independent RF collection
and configure a frozen model. This package does not arbitrate multiple apps.
