"""The AI layer. A model may read and may write a note. It never acts.

Everything here follows three rules. The model sees identifiers, numbers, states and our own
runbook text, and never a name, an email, a handle, a token or text a person typed. What it
writes is checked by plain code before a person sees it. And nothing it proposes runs until a
person with the right role approves it.
"""
