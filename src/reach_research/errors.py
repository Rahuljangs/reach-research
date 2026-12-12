class ResearchError(Exception):
    """Fetch or parse failed; no partial result is silently returned."""
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable
