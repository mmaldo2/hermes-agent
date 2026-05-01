CREATE TABLE IF NOT EXISTS instruments (
  symbol TEXT PRIMARY KEY,
  venue TEXT NOT NULL,
  status TEXT NOT NULL,
  base_asset TEXT,
  quote_asset TEXT,
  price_precision INTEGER,
  size_precision INTEGER,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS engine_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT NOT NULL,
  completed_at TEXT,
  mode TEXT NOT NULL,
  event_source TEXT NOT NULL,
  status TEXT NOT NULL,
  symbols_json TEXT DEFAULT '[]',
  notes_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS market_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  engine_run_id INTEGER,
  sequence_num INTEGER NOT NULL,
  symbol TEXT NOT NULL,
  event_type TEXT NOT NULL,
  price REAL NOT NULL,
  event_time TEXT NOT NULL,
  source TEXT NOT NULL,
  payload_json TEXT DEFAULT '{}',
  FOREIGN KEY(engine_run_id) REFERENCES engine_runs(id)
);

CREATE TABLE IF NOT EXISTS strategy_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  strategy_name TEXT NOT NULL,
  run_at TEXT NOT NULL,
  mode TEXT NOT NULL,
  status TEXT NOT NULL,
  notes_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS signals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  strategy_run_id INTEGER NOT NULL,
  symbol TEXT NOT NULL,
  signal_type TEXT NOT NULL,
  strength REAL NOT NULL,
  features_json TEXT DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY(strategy_run_id) REFERENCES strategy_runs(id)
);

CREATE TABLE IF NOT EXISTS trade_intents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  strategy_run_id INTEGER,
  symbol TEXT NOT NULL,
  side TEXT NOT NULL,
  intent_type TEXT NOT NULL,
  confidence REAL NOT NULL,
  reason TEXT NOT NULL,
  size_notional_usd REAL,
  size_units REAL,
  expires_at TEXT,
  approval_state TEXT NOT NULL,
  policy_state TEXT NOT NULL,
  execution_state TEXT NOT NULL,
  metadata_json TEXT DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY(strategy_run_id) REFERENCES strategy_runs(id)
);

CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  trade_intent_id INTEGER NOT NULL,
  venue TEXT NOT NULL,
  venue_order_id TEXT,
  symbol TEXT NOT NULL,
  side TEXT NOT NULL,
  order_type TEXT NOT NULL,
  limit_price REAL,
  quantity REAL NOT NULL,
  status TEXT NOT NULL,
  submitted_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT DEFAULT '{}',
  FOREIGN KEY(trade_intent_id) REFERENCES trade_intents(id)
);

CREATE TABLE IF NOT EXISTS fills (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id INTEGER NOT NULL,
  venue_fill_id TEXT,
  symbol TEXT NOT NULL,
  side TEXT NOT NULL,
  price REAL NOT NULL,
  quantity REAL NOT NULL,
  fee REAL DEFAULT 0,
  filled_at TEXT NOT NULL,
  raw_json TEXT DEFAULT '{}',
  FOREIGN KEY(order_id) REFERENCES orders(id)
);

CREATE TABLE IF NOT EXISTS positions (
  symbol TEXT PRIMARY KEY,
  quantity REAL NOT NULL,
  avg_cost REAL NOT NULL,
  market_price REAL,
  market_value REAL,
  unrealized_pnl REAL,
  opened_at TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS closed_trades (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL,
  entry_opened_at TEXT,
  exit_filled_at TEXT NOT NULL,
  quantity REAL NOT NULL,
  entry_avg_cost REAL NOT NULL,
  exit_price REAL NOT NULL,
  realized_pnl_usd REAL NOT NULL,
  realized_return_pct REAL NOT NULL,
  entry_order_id INTEGER,
  entry_fill_id INTEGER,
  exit_order_id INTEGER NOT NULL,
  exit_fill_id INTEGER NOT NULL,
  close_reason TEXT,
  metadata_json TEXT DEFAULT '{}',
  FOREIGN KEY(entry_order_id) REFERENCES orders(id),
  FOREIGN KEY(entry_fill_id) REFERENCES fills(id),
  FOREIGN KEY(exit_order_id) REFERENCES orders(id),
  FOREIGN KEY(exit_fill_id) REFERENCES fills(id)
);

CREATE TABLE IF NOT EXISTS account_snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  captured_at TEXT NOT NULL,
  cash_usd REAL NOT NULL,
  equity_usd REAL NOT NULL,
  gross_exposure_usd REAL NOT NULL,
  net_exposure_usd REAL NOT NULL,
  drawdown_pct REAL,
  raw_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS risk_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  severity TEXT NOT NULL,
  event_type TEXT NOT NULL,
  symbol TEXT,
  message TEXT NOT NULL,
  context_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS operator_actions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  source TEXT NOT NULL,
  action TEXT NOT NULL,
  payload_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS service_state (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS wallet_transfer_previews (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  status TEXT NOT NULL,
  wallet_address TEXT NOT NULL,
  to_address TEXT NOT NULL,
  amount_wei TEXT NOT NULL,
  chain_id INTEGER NOT NULL,
  nonce INTEGER NOT NULL,
  gas_limit INTEGER NOT NULL,
  gas_price_wei TEXT NOT NULL,
  value_eth REAL NOT NULL,
  max_total_debit_eth REAL NOT NULL,
  tx_json TEXT DEFAULT '{}',
  send_tx_hash TEXT,
  sent_at TEXT
);
