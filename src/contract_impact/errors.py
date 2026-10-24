"""The one exception for input, configuration and run errors (R14, R15): it names the input role and a stable code,
never a value taken from the input."""

EXIT_ERROR = 3


class AnalysisError(Exception):
    """An error that ends the analysis with exit 3. The message is fixed per (role, code)."""

    exit_code = EXIT_ERROR

    def __init__(self, role, code):
        self.role, self.code = role, code
        super().__init__(f"{role}: {code}")
