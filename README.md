# HolidayHub – Reservation & Revenue Management System (Variant C: Chandigarh)

A Python, SQLite (3NF), and Pandas backend for **HolidayHub**, a 10-hotel chain in **Chandigarh** handling ~3,500 reservations/month across Website, Agent, and Walk-in channels.

## Key Features
- **3NF SQLite Schema (`sql/schema.sql`)**: 6 normalized tables (`hotels`, `rooms`, `guests`, `reservations`, `payments`, `exchange_rates`) with `PRAGMA foreign_keys = ON`, `UNIQUE`, and `CHECK` constraints.
- **OOP & Loyalty Inheritance (`holidayhub/models.py`)**: `Guest` base class extended by `RegularGuest` (0% discount) and `MemberGuest` (Silver 10%, Gold 15%, Platinum 20%).
- **Menu-Driven CLI (`main.py`)**: Safe CRUD operations with parameterized queries, `commit()`/`rollback()` transactions, and double-booking prevention.
- **Re-Runnable ETL Pipeline (`holidayhub/etl.py`)**: Fetches live FX rates from the **Frankfurter API**, cleans 1,200+ dirty records with **Pandas** (deduplication, overlap resolution, mixed-currency normalization, feature engineering), and upserts idempotently into SQLite.
- **SQL & Pandas Cross-Check (`sql/analysis.sql`, `holidayhub/analytics.py`)**: Answers *"Which guests stay repeatedly, and what is their lifetime spend?"* using a SQL `VIEW`, CTE + `RANK()` window function, Pandas `groupby`/`merge`, and `EXPLAIN QUERY PLAN` index benchmarking.

## Running on macOS Terminal

1. **Unzip and enter the project folder**:
   ```bash
   cd holidayhub_project
   ```

2. **Create and activate a virtual environment**:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

3. **Install dependencies and configure `.env`**:
   ```bash
   pip install -r requirements.txt
   cp .env.example .env
   ```

4. **Seed the database (10 Chandigarh hotels, 200 rooms, 1,200+ bookings)**:
   ```bash
   python3 scripts/seed.py
   ```

5. **Run the interactive CLI**:
   ```bash
   python3 main.py
   ```

6. **Run analysis, idempotency check, tests, and linting**:
   ```bash
   python3 scripts/run_analysis.py
   pytest -v
   flake8 holidayhub tests scripts main.py
   ```
