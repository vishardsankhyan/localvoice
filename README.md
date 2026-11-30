# LocalVoice

### Voice-first Neighbourhood Commerce

**One shopping list. Multiple local shops. One seamless experience.**

LocalVoice is a voice-first neighbourhood shopping assistant built for the Scaler × Wispr Flow Hackathon. It helps customers express a grocery list naturally, allocates eligible items across nearby kirana stores, and provides a consolidated order-tracking experience.

The project demonstrates how voice input, deterministic product parsing, multi-store allocation, and simple shopkeeper workflows can make neighbourhood commerce easier to coordinate.

---

## The Problem

Customers often purchase everyday groceries from multiple neighbourhood shops. Coordinating one shopping list across different stores can involve:

- Contacting shopkeepers individually
- Checking product availability
- Managing separate orders
- Tracking preparation and pickup across stores

LocalVoice aims to simplify this process through a single customer-facing shopping list.

## The Solution

LocalVoice allows a customer to:

1. Speak or type a shopping list.
2. Review the parsed products and quantities.
3. Submit one customer order.
4. Have the order automatically allocated across eligible stores.
5. Track the resulting store orders together.
6. Collect the items directly from the assigned shops.

Shopkeepers can view orders assigned to their store and progress them through the order lifecycle.

---

## Key Features

### Voice-first ordering
- Works with Wispr Flow system-level dictation.
- Supports typing as a fallback.
- Customer reviews the order before submission.
- No embedded speech-recognition API is required.

### Multilingual product parsing
- Supports configured English, Romanized Hinglish, and selected Devanagari product aliases.
- Recognizes supported quantities and units.
- Reports unsupported or ambiguous order expressions for correction.

### Intelligent multi-store allocation
- Allocates eligible order lines across participating stores.
- Uses deterministic allocation rules.
- Prioritizes fulfilling more requested lines, then fewer stores, then lower combined store distance.
- Uses stable tie-breaking for repeatable results.
- Does not split a requested product line across multiple stores.

### Shopkeeper workflow
- Store selector for switching between demo shops.
- Store-scoped order visibility.
- Order acceptance and preparation workflow.
- Ready-for-pickup and collection status.

### Customer tracking
- Consolidated tracking for the customer order.
- Displays the status of individual store orders.
- Supports customer collection confirmation.

---

## Demo Environment

The MVP uses seeded demo data.

**Demo location:** Hamirpur, Himachal Pradesh, India

Sample stores include:

- Sharma Kirana
- Gupta General Store
- Fresh Mart

The customer demo uses a fixed illustrative location. It does not use live GPS.

### Example order

Try entering the following order in the customer interface:

`2 L दूध, 5 kg चावल, 2 packets bread, 2 kg सेब aur 2 piece अंडे.`

The parser recognizes the configured products and units. The allocator then assigns eligible items according to the seeded inventory and allocation rules. Items that cannot be fulfilled are reported rather than silently removed.

---

## Technology Stack

- Python
- FastAPI
- Pydantic
- HTML, CSS and JavaScript
- Wispr Flow for system-level dictation
- Python `unittest` for automated testing

---

## Run Locally

### Prerequisites

- Python 3.13 or compatible Python version
- Git
- A terminal
- Wispr Flow installed separately for voice dictation (optional)

### 1. Clone the repository

```bash
git clone https://github.com/vishardsankhyan/localvoice
cd localvoice
```

Replace the placeholder with your actual GitHub repository URL.

### 2. Create a virtual environment

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Start the application

```bash
uvicorn app.main:app --reload
```

### 5. Open the application

| Page | URL |
|---|---|
| Customer interface | http://127.0.0.1:8000/customer/ |
| Shopkeeper dashboard | http://127.0.0.1:8000/shopkeeper/ |
| API documentation | http://127.0.0.1:8000/docs |
| Health check | http://127.0.0.1:8000/health |

---

## Run Tests

Run the complete test suite:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -v
```

The project has a comprehensive automated test suite covering parsing, allocation, order lifecycle, inventory reservations, API behavior, and related workflows.

---

## How the Order Lifecycle Works

A customer order can produce multiple store orders.

Each store order follows a lifecycle such as:

`Pending Acceptance → Accepted → Preparing → Ready for Pickup → Collected`

The customer order is completed when all its store orders have been collected.

### Inventory safety

- Initial allocation is provisional.
- Order submission does not deduct stock.
- Store acceptance creates an inventory reservation.
- Cancellation releases the reservation.
- Collection consumes the reservation and deducts inventory.
- Repeated collection confirmation does not deduct stock again.

---

## Architecture Overview

```text
Customer
   |
   | Speak or type shopping list
   v
Customer UI
   |
   | Preview and confirm
   v
Order Parser
   |
   | Structured products and quantities
   v
Multi-Store Allocator
   |
   | Provisional store assignments
   v
Customer Order
   |
   +---- Store Order: Sharma Kirana
   |
   +---- Store Order: Gupta General Store
   |
   +---- Store Order: Fresh Mart
             |
             v
      Shopkeeper Dashboard
             |
             | Accept / Prepare / Ready
             v
      Customer Tracking
             |
             | Confirm collection
             v
       Order Completed
```

---

## Current MVP Scope

The current implementation is designed for a controlled hackathon demonstration.

### Implemented

- Customer order preview and submission
- Configured English, Hinglish and Devanagari parsing
- Deterministic multi-store allocation
- Store order lifecycle
- Inventory reservation and collection logic
- Customer order tracking
- Shopkeeper order management
- Browser audio announcements
- Fixed Hamirpur demo location

### Current limitations

- Application state is stored in memory.
- Restarting or redeploying the application resets demo state.
- Inventory is based on seeded data and is not synchronized with real stores.
- The inventory review/update dashboard is currently hidden while unfinished.
- Shopkeeper authentication is not implemented.
- Customer collection is supported; delivery is outside the current MVP.
- Wispr Flow is an external dictation tool, not an embedded speech-recognition service.

These limitations are intentional boundaries of the hackathon MVP and should be addressed before production use.

---

## Launch Plan

1. **Demo readiness:** Rehearse the complete customer-to-shopkeeper workflow.
2. **Store discovery:** Validate product names, stock practices and pickup expectations with local shopkeepers.
3. **Controlled neighbourhood pilot:** Start with a small group of participating stores and customers.
4. **Improve and expand:** Add persistent storage, inventory management, operational safeguards and feedback-driven improvements.

---

## Project Status

**Hackathon MVP — working local demonstration**

LocalVoice is built to demonstrate the core workflow end to end. The next milestone is a controlled live demo and, if hosting is successful, a public evaluation link.

---

## Hackathon

Built for the **Scaler × Wispr Flow Hackathon**.

**LocalVoice — One Shopping List. Multiple Local Shops. One Seamless Experience.**