class Rejected(Exception):
    def __init__(self, code, status=409):
        self.status = status
        self.payload = {
            "code": code,
            "message": code.replace("_", " ").capitalize(),
            "retryable": False,
        }
        super().__init__(code)


def require(condition, code="INVALID_REQUEST", status=409):
    if not condition:
        raise Rejected(code, status)
