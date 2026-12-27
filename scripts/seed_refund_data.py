from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.core.database import SessionLocal
from app.models.order import Order


def seed():
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        samples = [
            Order(order_id="ORD1001", customer_id="CUST001", customer_name="Aarav", product_name="Wireless Headphones", amount=Decimal("2499.00"), currency="INR", status="delivered", ordered_at=now-timedelta(days=8), delivered_at=now-timedelta(days=5)),
            Order(order_id="ORD1002", customer_id="CUST002", customer_name="Maya", product_name="Smart Watch", amount=Decimal("4999.00"), currency="INR", status="shipped", ordered_at=now-timedelta(days=2)),
            Order(order_id="ORD1003", customer_id="CUST003", customer_name="Kabir", product_name="Bluetooth Speaker", amount=Decimal("1799.00"), currency="INR", status="delivered", ordered_at=now-timedelta(days=45), delivered_at=now-timedelta(days=42)),
            Order(order_id="ORD1004", customer_id="CUST004", customer_name="Diya", product_name="Mechanical Keyboard", amount=Decimal("3299.00"), currency="INR", status="delivered", ordered_at=now-timedelta(days=4), delivered_at=now-timedelta(days=2)),
        ]
        for order in samples:
            exists = db.query(Order).filter(Order.order_id == order.order_id).first()
            if not exists:
                db.add(order)
        db.commit()
        print("Seeded sample refund orders.")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
