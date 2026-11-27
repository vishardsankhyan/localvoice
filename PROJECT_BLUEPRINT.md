# LocalVoice — Project Blueprint v1.0
** Speak your needs. Let neighbourhood stores coordinate the rest.**
A voice-first neighbourhood commerce platform that converts customer voice requests into structured shopping orders, distributes items across local stores, and coordinates fulfilment.

## 1. Problem and solution ##
### Problem	                                        LocalVoice solution 
Customers manually contact multiple shops	        One voice-based shopping request
Small shops lack digital inventory	                Simple shopkeeper inventory confirmation
Orders require manual coordination	                Automated order splitting and tracking
Language creates friction	                        Voice-first multilingual interface

## 2. Core architecture
CUSTOMER UI
Voice / Text
    |
    v
VOICE + SPEECH-TO-TEXT
    |
    v
ORDER UNDERSTANDING
LLM / Python Parser
    |
    v
ORDER VALIDATION
Product Catalogue
    |
    v
ALLOCATION ENGINE
Inventory + Store Selection
    |
    v
FASTAPI BACKEND
    |
    +------ DATABASE
    |       Orders / Stores / Inventory
    |
    +------ SHOPKEEPER UI
    |       Accept / Reject / Prepare
    |
    +------ CUSTOMER UI
            Order Status / Notifications


### Architecture principle:
LLM understands customer language; Python enforces business rules; database maintains the source of truth.

## 3.Technology stack
### Layer	        Technology
    Language	    Python 3.13
    Backend	        FastAPI + Uvicorn
    Frontend	    HTML, CSS, JavaScript
    Voice input	    Browser Speech API
    Voice output	SpeechSynthesis API
    AI extraction	Gemini API (optional)
    Database	    Supabase PostgreSQL
    Authentication	Supabase Auth
    Realtime	    Supabase Realtime
    Version control	Git + GitHub
    IDE	            VS Code
    Development	    Local Mac

Start with free/local tools. Add external services only when necessary.

## 4. MVP functional scope
### Module	        Required functionality
    Customer	    Speak/type shopping list
    Order parser	Extract products and quantities
    Catalogue	    Match products and units
    Allocation	    Split orders across stores
    Shopkeeper	    Accept/reject items
    Inventory	    Confirm availability
    Notifications	Audio + visual alerts
    Tracking	    Consolidated order status
    Admin	        Manage stores and catalogue

### Out of scope for MVP:### 
Payments, delivery logistics, GPS tracking, advanced analytics and autonomous multi-agent systems.


### 5. Development roadmap
Indicative roadmap — deliverable-driven, not deadline-driven.
1. M1 — Development environment
   Completed
   - Python environment and virtualenv
   - FastAPI application
   - Git and GitHub integration
   - Basic API health endpoints
2. M2 — Order understanding
   Next
   - Product catalogue
   - Python parser
   - Pydantic validation
   - Order creation API
3. M3 — Inventory and stores
   - Store and product data models
   - Inventory management
   - Availability validation
4. M4 — Allocation engine
   - Multi-store allocation
   - Store prioritisation
   - Partial availability handling
   - Reallocation rules
5. M5 — Shopkeeper interface
   - Order notifications
   - Accept/reject
   - Substitutions
   - Preparation status
6. M6 — Customer voice interface
   - Microphone integration
   - Speech-to-text
   - Multilingual input
   - Voice responses
7. M7 — Database and realtime
   - PostgreSQL persistence
   - Authentication
   - Realtime order updates
8. M8 — Integration and demo
   - End-to-end testing
   - Failure scenarios
   - UI refinement
   - Hackathon demo


## 6. Repository structure
We'll grow this structure gradually rather than creating empty files upfront.

localvoice/
├── app/
│   ├── main.py
│   ├── api/
│   ├── models/
│   ├── schemas/
│   ├── services/
│   ├── templates/
│   └── static/
├── tests/
├── requirements.txt
├── .gitignore
└── README.md

## 7. Development rules
These are our working agreements:
1. Learn by building: Understand every module before moving forward.
2. Baby steps: One small implementation task at a time.
3. No unnecessary complexity: No microservices, Kubernetes or Kafka for MVP.
4. Security first: Validate input, protect credentials and enforce access controls.
5. Business rules in Python: Never delegate inventory or order-state decisions to an LLM.
6. Git checkpoints: Commit after every meaningful milestone.
7. Demonstrable progress: Test each module before starting the next.
8. Honest implementation: Clearly distinguish simulated inventory from real inventory.

## 8. MVP success criteria
The demo is successful when:
- [ ] Customer submits a voice shopping request.
- [ ] Products and quantities are correctly extracted.
- [ ] Items are distributed across at least two stores.
- [ ] Shopkeepers can accept or reject items.
- [ ] Customer sees consolidated order updates without refreshing.
- [ ] Unavailable items and partial fulfilment are handled correctly.


## 9. Current project state
LocalVoice development
M1 complete

Component	Current state
Python 3.13.5	Ready
FastAPI	Installed
Uvicorn	Working
GitHub	Connected
app/main.py	Working
Product catalogue	Not started
Order parser	Not started
Database	Not started

Next task: M2.1 — Define the initial product catalogue and supported units.

## 10. Our next implementation task
We'll begin with a small catalogue:
PRODUCTS = {
    "milk": ["litre", "ml"],
    "bread": ["packet", "piece"],
    "apple": ["piece", "kg"],
    "rice": ["kg", "packet"],
    "eggs": ["piece", "dozen"]
}