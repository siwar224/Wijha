"""Try a failed call again, when waiting can help.

Used for both kinds of model: the one that reads messages and the one that
turns a recording into text.
"""

import time
from collections.abc import Callable
from typing import TypeVar

from app.llm.base import LLMRateLimited, LLMTimeout, LLMUnavailable

# The wait before each retry, so there are two retries.
RETRY_DELAYS = (1, 3)
# A rate limit can ask for a wait of minutes or hours. Nobody waits that long for
# a web page, so above this we give up at once.
MAX_WAIT_SECONDS = 20

Answer = TypeVar("Answer")


def call_with_retries(
    call: Callable[[], Answer], sleep: Callable[[float], None] = time.sleep
) -> Answer:
    for delay in RETRY_DELAYS:
        try:
            return call()
        except LLMRateLimited as error:
            wait = delay if error.retry_after is None else error.retry_after
            if wait > MAX_WAIT_SECONDS:
                raise
        except (LLMTimeout, LLMUnavailable):
            wait = delay
        # Any other error, such as a wrong API key, would fail again: no retry.
        sleep(wait)

    # The last attempt: if it fails too, the error goes to the caller.
    return call()
