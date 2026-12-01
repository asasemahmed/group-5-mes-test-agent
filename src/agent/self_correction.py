"""Self-correction policy (design section 6.4).

An attempt is one model decision plus its execution. With max_retries = R a step gets
one attempt plus at most R retries: 4 attempts for R = 3, exactly 1 for R = 0.
Transport retries and JSON re-asks happen inside the model client and are counted
separately; they are not step retries.
"""


def attempts_allowed(max_retries: int) -> int:
    if max_retries < 0:
        raise ValueError("max_retries must be 0 or more")
    return 1 + max_retries


def may_retry(attempt: int, max_retries: int) -> bool:
    """After failed attempt number `attempt` (1-based), may the step be tried again?"""
    return attempt < attempts_allowed(max_retries)
