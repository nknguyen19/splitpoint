class HarnessAbort(Exception):
    """Raised by an agent when no later sample can succeed either, so the whole run stops.

    Examples: the usage limit is reached, or the agent's tools failed to start.
    """


class UsageLimitReached(HarnessAbort):
    pass
