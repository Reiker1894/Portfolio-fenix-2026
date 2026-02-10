import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.models import Settings
from core.services import daily_prices
from db.schema import Base


def make_session():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, future=True)()


def test_sync_daily_history_writes_and_reads_last(monkeypatch):
    s = make_session()
    settings = Settings(history_years=5, price_refresh_days=1, daily_price_refresh=True)

    # Fake yahoo download
    idx = pd.to_datetime(["2024-01-01", "2024-01-02"])
    df = pd.DataFrame({"Close": [100.0, 105.0], "Adj Close": [100.0, 105.0], "Volume": [1_000, 2_000]}, index=idx)

    def fake_download(_ticker, _years):
        return df

    monkeypatch.setattr(daily_prices, "_download_daily_history", fake_download)

    snaps = daily_prices.sync_daily_history_and_get_last(s, settings, ["AAPL"])
    assert snaps["AAPL"].last_close == 105.0
    assert snaps["AAPL"].source == "yfinance"

    # Second call should read from DB (still ok even if no fetch)
    snaps2 = daily_prices.sync_daily_history_and_get_last(s, settings, ["AAPL"])
    assert snaps2["AAPL"].last_close == 105.0

