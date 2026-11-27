
from fastapi import FastAPI, HTTPException
from pydantic import ValidationError

from app.order_parser import parse_order
from app.schemas import Order, OrderPreviewRequest, order_from_parse_result

app = FastAPI(
    title="LocalVoice API",
    description="Voice-first neighbourhood commerce platform",
    version="0.1.0"
)

@app.get("/")
def read_root():
    return {
        "application": "LocalVoice",
        "message": "Welcome to LocalVoice!",
        "status": "running"
    }

@app.get("/health")
def health_check():
    return {"status": "healthy"}


@app.post("/orders/preview", response_model=Order)
def preview_order(request: OrderPreviewRequest) -> Order:
    """Parse and validate a customer's order preview."""
    parse_result = parse_order(request.text)

    try:
        return order_from_parse_result(parse_result)
    except (ValueError, ValidationError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
