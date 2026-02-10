from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy import select, delete

from sqlalchemy import select, delete
from sqlalchemy.orm import Session

from core.models import Settings, Trade, TradeTarget, PlanEvent
from db.schema import (
    TradeTable,
    TradeTargetTable,
    SettingsTable,
    PlanEventTable,
    PriceHistoryDailyTable, 
    PortfolioDailySnapshotTable,
)


def utc_now_str() -> str:
    return datetime.now(timezone.utc).isoformat()


# -----------------------
# Settings Repository
# -----------------------
class SettingsRepo:
    KEY_CURRENT = "current"

    def __init__(self, session: Session):
        self.session = session

    def get(self) -> Settings:
        row = self.session.get(SettingsTable, self.KEY_CURRENT)
        if row is None:
            settings = Settings()
            self.save(settings)
            return settings
        data = json.loads(row.value_json)
        # ---- Backward-compatible migrations (Settings JSON) ----
        # v0 -> v1: price_refresh_minutes -> daily settings
        if "price_refresh_minutes" in data:
            # We now use daily refresh, so convert minutes into 1 day refresh defaults
            data.pop("price_refresh_minutes", None)
            data.setdefault("daily_price_refresh", True)
            data.setdefault("price_refresh_days", 1)
            data.setdefault("history_years", 5)
        
        # Ensure new keys exist (for older DBs)
        data.setdefault("daily_price_refresh", True)
        data.setdefault("price_refresh_days", 1)
        data.setdefault("history_years", 5)

        settings = Settings(**data)

        # Persist migrated settings back to DB (so it won't fail again)
        self.save(settings)
        return settings

    def save(self, settings: Settings) -> None:
        payload = settings.model_dump()
        row = SettingsTable(
            key=self.KEY_CURRENT,
            value_json=json.dumps(payload),
            updated_at=utc_now_str(),
        )
        self.session.merge(row)
        self.session.commit()


# -----------------------
# Trades Repository
# -----------------------
class TradesRepo:
    def __init__(self, session: Session):
        self.session = session

    def upsert_trade(self, trade: Trade) -> None:
        row = TradeTable(
            id=trade.id,
            ticker=trade.ticker,
            asset_class=trade.asset_class.value,
            source=trade.source.value,
            trade_type=trade.trade_type.value,
            entry=trade.entry,
            stop=trade.stop,
            be=trade.be,
            capital_assigned_usd=trade.capital_assigned_usd,
            entered=1 if trade.entered else 0,
            status=trade.status.value,
            created_at=trade.created_at.isoformat(),
            entered_at=trade.entered_at.isoformat() if trade.entered_at else None,
            closed_at=trade.closed_at.isoformat() if trade.closed_at else None,
            notes=trade.notes,
            close_price=trade.close_price,
            realized_pnl_usd=trade.realized_pnl_usd,
        )
        self.session.merge(row)

        # Replace targets (simple approach for MVP)
        self.session.execute(delete(TradeTargetTable).where(TradeTargetTable.trade_id == trade.id))
        for t in trade.targets:
            tr = TradeTargetTable(
                id=t.id,
                trade_id=trade.id,
                target_name=t.target_name,
                price=t.price,
                size_pct=t.size_pct,
                hit=1 if t.hit else 0,
                hit_at=t.hit_at.isoformat() if t.hit_at else None,
                notes=t.notes,
            )
            self.session.add(tr)

        self.session.commit()

    def get_trade(self, trade_id: str) -> Optional[Trade]:
        row = self.session.get(TradeTable, trade_id)
        if row is None:
            return None

        trade = Trade(
            id=row.id,
            ticker=row.ticker,
            asset_class=row.asset_class,
            source=row.source,
            trade_type=row.trade_type,
            entry=row.entry,
            stop=row.stop,
            be=row.be,
            capital_assigned_usd=row.capital_assigned_usd,
            entered=bool(row.entered),
            status=row.status,
            created_at=datetime.fromisoformat(row.created_at),
            entered_at=datetime.fromisoformat(row.entered_at) if row.entered_at else None,
            closed_at=datetime.fromisoformat(row.closed_at) if row.closed_at else None,
            notes=row.notes,
            close_price=row.close_price,
            realized_pnl_usd=row.realized_pnl_usd,
            targets=[],
        )

        targets = self.session.execute(
            select(TradeTargetTable).where(TradeTargetTable.trade_id == trade_id)
        ).scalars().all()

        trade.targets = [
            TradeTarget(
                id=t.id,
                trade_id=t.trade_id,
                target_name=t.target_name,
                price=t.price,
                size_pct=t.size_pct,
                hit=bool(t.hit),
                hit_at=datetime.fromisoformat(t.hit_at) if t.hit_at else None,
                notes=t.notes or "",
            )
            for t in targets
        ]
        return trade

    def list_trades(self) -> List[Trade]:
        rows = self.session.execute(select(TradeTable)).scalars().all()
        trades: List[Trade] = []
        for r in rows:
            t = self.get_trade(r.id)
            if t:
                trades.append(t)
        return trades

    def delete_trade(self, trade_id: str) -> None:
        self.session.execute(delete(TradeTargetTable).where(TradeTargetTable.trade_id == trade_id))
        self.session.execute(delete(TradeTable).where(TradeTable.id == trade_id))
        self.session.commit()


# -----------------------
# Events Repository
# -----------------------
class EventsRepo:
    def __init__(self, session: Session):
        self.session = session

    def add_event(self, e: PlanEvent) -> None:
        row = PlanEventTable(
            id=e.id,
            event_type=e.event_type.value,
            amount_usd=e.amount_usd,
            milestone_value_usd=e.milestone_value_usd,
            created_at=e.created_at.isoformat(),
            notes=e.notes,
        )
        self.session.add(row)
        self.session.commit()

    def list_events(self) -> List[PlanEvent]:
        rows = self.session.execute(select(PlanEventTable)).scalars().all()
        out: List[PlanEvent] = []
        for r in rows:
            out.append(
                PlanEvent(
                    id=r.id,
                    event_type=r.event_type,
                    amount_usd=r.amount_usd,
                    milestone_value_usd=r.milestone_value_usd,
                    created_at=datetime.fromisoformat(r.created_at),
                    notes=r.notes or "",
                )
            )
        return out


class PriceHistoryRepo:
    def __init__(self, session: Session):
        self.session = session

    def upsert_daily_bars(self, ticker: str, rows: list[dict]) -> None:
        ticker = ticker.strip().upper()
        now = utc_now_str()

        for r in rows:
            row = PriceHistoryDailyTable(
                ticker=ticker,
                date=r["date"],  # YYYY-MM-DD
                close=float(r["close"]),
                adj_close=float(r["adj_close"]) if r.get("adj_close") is not None else None,
                volume=float(r["volume"]) if r.get("volume") is not None else None,
                updated_at=now,
            )
            self.session.merge(row)

        self.session.commit()

    def get_last_close(self, ticker: str) -> tuple[str | None, float | None]:
        ticker = ticker.strip().upper()
        q = (
            select(PriceHistoryDailyTable)
            .where(PriceHistoryDailyTable.ticker == ticker)
            .order_by(PriceHistoryDailyTable.date.desc())
            .limit(1)
        )
        row = self.session.execute(q).scalars().first()
        if row is None:
            return None, None
        return row.date, float(row.close)

    def has_recent_refresh(self, ticker: str, *, max_age_days: int) -> bool:
        ticker = ticker.strip().upper()
        q = (
            select(PriceHistoryDailyTable)
            .where(PriceHistoryDailyTable.ticker == ticker)
            .order_by(PriceHistoryDailyTable.updated_at.desc())
            .limit(1)
        )
        row = self.session.execute(q).scalars().first()
        if row is None or not row.updated_at:
            return False

        from datetime import datetime, timezone, timedelta

        try:
            dt = datetime.fromisoformat(row.updated_at)
        except Exception:
            return False

        return (datetime.now(timezone.utc) - dt) <= timedelta(days=max_age_days)


def utc_today_str() -> str:
    return datetime.now(timezone.utc).date().isoformat()


class PortfolioSnapshotsRepo:
    def __init__(self, session: Session):
        self.session = session

    def upsert_snapshot(self, row: dict) -> None:
        """
        row keys:
          date, equity_usd, realized_pnl_usd, unrealized_pnl_usd, gross_exposure_usd, leverage_used,
          market_mode, unlock_requested, paused, warnings, errors, updated_at
        """
        obj = PortfolioDailySnapshotTable(**row)
        self.session.merge(obj)
        self.session.commit()

    def get_snapshot(self, date: str):
        return self.session.get(PortfolioDailySnapshotTable, date)

    def list_snapshots(self):
        q = select(PortfolioDailySnapshotTable).order_by(PortfolioDailySnapshotTable.date.asc())
        return self.session.execute(q).scalars().all()

