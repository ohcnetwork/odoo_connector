class PayoutRefused(Exception):
    """The gateway said no. Nothing was paid."""


class PayoutUnknown(Exception):
    """The gateway didn't answer, so the payment may or may not have been made."""


class ManualGateway:
    """Someone makes the payment at the bank and enters its reference."""

    def __init__(self, company):
        self.company = company

    def send(self, payment):
        return {"state": "processing"}

    def status(self, payment):
        return {"state": "processing"}


class TestGateway(ManualGateway):
    """Answers like a bank that pays at once, for demos and training. No money moves."""

    def send(self, payment):
        return {"state": "paid", "id": f"test_{payment.id}_{payment.attempt}", "reference": f"TEST{payment.id:08d}"}
