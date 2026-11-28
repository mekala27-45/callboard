"""What a call costs. The numbers are the published prices of the one model in use."""

from __future__ import annotations

from decimal import Decimal

MODEL = "claude-haiku-5-5"

# Cents per token. Ten cents per million tokens in and fifty out while the prompt stays at or
# under 100,000 tokens, and five times that for a longer prompt.
LONG_PROMPT = 100_000
SHORT_RATES = (Decimal("0.00001"), Decimal("0.00005"))
LONG_RATES = (Decimal("0.00005"), Decimal("0.00025"))
PLACES = Decimal("0.000001")


def cost_cents(input_tokens: int, output_tokens: int) -> Decimal:
    """The cost of one call in cents, to six places. A call costs far less than one cent."""
    into, out = LONG_RATES if input_tokens > LONG_PROMPT else SHORT_RATES
    return (input_tokens * into + output_tokens * out).quantize(PLACES)
