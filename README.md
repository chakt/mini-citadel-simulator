# Mini Citadel Simulator

A local financial data extraction and analysis prototype for stock, option, charting, and future portfolio / trading-plan analysis.

The current app focuses on:

1. **Stock Screener / Stock Price Download**
2. **Option Contract Discovery**
3. **Option Price Bar Download**
4. **Grapher for Saved Stock and Option Price Data**

The project is designed around reusable market-data artifacts. API responses should not be treated as one-time UI output. Downloaded data should be saved, inspected, reused, charted, and later consumed by portfolio, trading-plan, and PnL tools.

> Current status: prototype / local research tool.  
> This is not an automated trading system and does not provide financial advice.

---
## Quick Start

```bash
pip install -r requirements.txt
```
---

### Create `.env`

Create a local `.env` file in the project root:

```text
MASSIVE_API_KEY=your_key_here
MASSIVE_MAX_CALLS_PER_MINUTE=5
```

---

### Run the web UI

```bash
python scripts/run_web_ui.py
```

Then open:

```text
http://127.0.0.1:5000
```

The app should remain manual and user-controlled. It is not intended to automatically trade or make investment decisions.
