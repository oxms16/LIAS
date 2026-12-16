"""Deterministic admission of complete LC requests from a shared spare pool."""


def allocate(old, target, peers, reserved, total_cores=10, total_ways=20):
    """Keep existing shares in place and extend only into unallocated resources.

    A rejected request leaves both resources unchanged. Call in request
    confirmation order and commit only after verified hardware read-back.
    """
    cpus, mask = old
    target_cores, target_ways = target
    if target_cores < len(cpus) or target_ways < mask.bit_count():
        raise ValueError("This supplement supports expansion requests only")
    busy_cpus, busy_mask = set(reserved[0]), reserved[1]
    for other_cpus, other_mask in peers:
        busy_cpus.update(other_cpus)
        busy_mask |= other_mask
    free_cpus = sorted(set(range(total_cores)) - busy_cpus - cpus)
    extra = target_cores - len(cpus)
    if extra > len(free_cpus):
        return None, "insufficient_free_cores"
    for low in range(total_ways - target_ways + 1):
        grown = ((1 << target_ways) - 1) << low
        if grown & mask == mask and not grown & busy_mask:
            return (cpus | set(free_cpus[:extra]), grown), None
    return None, "insufficient_contiguous_llc"
