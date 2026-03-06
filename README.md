# PriceSense AI 🧠💰

> Intelligent Competitive Pricing System for E-Commerce

---

## Overview

PriceSense AI helps sellers automatically monitor competitor prices, detect trends, forecast price movements, and receive AI-driven repricing recommendations.

---

## Tech Stack

| Layer       | Technology                          |
|-------------|-------------------------------------|
| Backend     | Python 3.11, FastAPI                |
| Database    | PostgreSQL 15, SQLAlchemy 2.0       |
| Auth        | JWT (python-jose), bcrypt           |
| Scraping    | httpx, BeautifulSoup (Week 2)       |
| Scheduler   | APScheduler (Week 2)                |
| ML Engine   | scikit-learn, pandas, numpy (Week 3)|
| Frontend    | React + Vite + Tailwind (Week 4)    |
| DevOps      | Docker, docker-compose              |

---

## Getting Started

### Prerequisites
- Docker Desktop installed and running
- Git

### 1. Clone the repository
```bash
git clone <your-repo-url>
cd pricesense
```

### 2. Set up environment variables
```bash
cp .env.example .env
# Edit .env and set secure values for:
# - POSTGRES_PASSWORD
# - SECRET_KEY (use a long random string)
```

### 3. Start the application
```bash
docker-compose up --build
```

### 4. Verify it's running
- API Docs: http://localhost:8000/docs
- Health check: http://localhost:8000/health
- ReDoc: http://localhost:8000/redoc

---

## API Endpoints (Phase 1)

### Authentication
| Method | Endpoint                  | Description        |
|--------|---------------------------|--------------------|
| POST   | /api/v1/auth/register     | Register new user  |
| POST   | /api/v1/auth/login        | Login (get token)  |
| GET    | /api/v1/auth/me           | Get current user   |

### Products
| Method | Endpoint                      | Description        |
|--------|-------------------------------|--------------------|
| POST   | /api/v1/products/             | Create product     |
| GET    | /api/v1/products/             | List my products   |
| GET    | /api/v1/products/{id}         | Get product        |
| PATCH  | /api/v1/products/{id}         | Update product     |
| DELETE | /api/v1/products/{id}         | Delete product     |

### Competitors
| Method | Endpoint                                    | Description               |
|--------|---------------------------------------------|---------------------------|
| POST   | /api/v1/competitors/                        | Add competitor URL        |
| GET    | /api/v1/competitors/product/{product_id}    | List competitors          |
| GET    | /api/v1/competitors/{id}                    | Get competitor            |
| PATCH  | /api/v1/competitors/{id}                    | Update competitor         |
| DELETE | /api/v1/competitors/{id}                    | Remove competitor         |

### Price Logs
| Method | Endpoint                                         | Description            |
|--------|--------------------------------------------------|------------------------|
| GET    | /api/v1/price-logs/competitor/{competitor_id}    | Get price history      |

---

## Project Structure

```
pricesense/
├── docker-compose.yml
├── .env.example
├── .gitignore
└── backend/
    ├── Dockerfile
    ├── requirements.txt
    └── app/
        ├── main.py              # FastAPI app entry point
        ├── api/
        │   ├── router.py        # Route aggregator
        │   └── endpoints/
        │       ├── auth.py
        │       ├── products.py
        │       ├── competitors.py
        │       └── price_logs.py
        ├── core/
        │   ├── config.py        # Settings (env vars)
        │   └── security.py      # JWT + password hashing
        ├── db/
        │   ├── session.py       # SQLAlchemy engine + session
        │   └── init_db.py       # Table creation on startup
        ├── models/              # SQLAlchemy ORM models
        │   ├── user.py
        │   ├── product.py
        │   ├── competitor.py
        │   └── price_log.py
        ├── schemas/             # Pydantic request/response schemas
        │   ├── user.py
        │   ├── product.py
        │   ├── competitor.py
        │   └── price_log.py
        └── services/
            └── auth.py          # Auth dependencies
```

---

## Development Plan

- [x] **Week 1** — Backend, DB schema, Auth, Product/Competitor APIs
- [ ] **Week 2** — Scraping engine + APScheduler automation
- [ ] **Week 3** — AI engine: trend detection, volatility, forecasting
- [ ] **Week 4** — React frontend, charts, deployment

---

## Security Notes

- Never commit `.env` — it is gitignored
- Rotate `SECRET_KEY` before production deployment
- CORS is set to `*` in development — restrict in production
- All routes are user-scoped (users only see their own data)
