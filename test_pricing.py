from app.services.pricing_service import calculate_cost

cost = calculate_cost(
    model="gpt-4o-mini",
    input_tokens=10000,
    output_tokens=5000
)

print("Request cost in INR:", cost)