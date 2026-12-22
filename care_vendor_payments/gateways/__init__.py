from .base import ManualGateway, PayoutRefused, PayoutUnknown, TestGateway
from .razorpayx import RazorpayXGateway

GATEWAYS = {"manual": ManualGateway, "test": TestGateway, "razorpayx": RazorpayXGateway}
GATEWAY_NAMES = [("manual", "By hand, on the bank's website"), ("test", "Test mode (no money moves)"), ("razorpayx", "RazorpayX")]
