class RetrievalUnavailableError(RuntimeError):
    """A failed retrieval component must not be reported as an empty successful search."""

    def __init__(self, message, code="retrieval_unavailable"):
        super().__init__(message)
        self.code = code
