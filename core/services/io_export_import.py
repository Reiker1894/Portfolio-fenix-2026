from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import pandas as pd



def safe_iso_dt(x):
    """
    Safe datetime parser for optional ISO fields coming from CSV/NaN.
    Accepts: None, "", NaN, "nan", ISO string.
    Returns: datetime | None
    """
    if x is None:
        return None
    # pandas NaN
    try:
        if isinstance(x, float) and pd.isna(x):
            return None
    except Exception:
        pass

    s = str(x).strip()
    if s == "" or s.lower() == "nan":
        return None
    return datetime.fromisoformat(s)


from sqlalchemy import delete
from sqlalchemy.orm import Session

from core.models import (
    Settings,
    Trade,
    TradeTarget,
    PlanEvent,
    TradeStatus,
)
from db.repositories import SettingsRepo, TradesRepo, EventsRepo, PortfolioSnapshotsRepo
from db.schema import (
    TradeTable,
    TradeTargetTable,
    PlanEventTable,
    SettingsTable,
    PortfolioDailySnapshotTable,
)


@dataclass(frozen=True)
class ImportReport:
    ok: bool
    errors: List[str]
    counts: Dict[str, int]


def _utc_now_str() -> str:
    return datetime.now(timezone.utc).isoformat()


def export_all_to_zip_bytes(session: Session) -> bytes:
    """
    Export everything to a ZIP (bytes) containing:
      - settings.json
      - trades.csv
      - trade_targets.csv
      - events.csv
      - portfolio_daily_snapshots.csv
    """
    settings = SettingsRepo(session).get()
    trades = TradesRepo(session).list_trades()
    events = EventsRepo(session).list_events()
    snaps = PortfolioSnapshotsRepo(session).list_snapshots()

    # Flatten trades and targets
    trades_rows = []
    targets_rows = []
    for t in trades:
        trades_rows.append(
            {
                "id": t.id,
                "ticker": t.ticker,
                "asset_class": t.asset_class.value,
                "source": t.source.value,
                "trade_type": t.trade_type.value,
                "entry": t.entry,
                "stop": t.stop,
                "be": t.be,
                "capital_assigned_usd": t.capital_assigned_usd,
                "entered": int(t.entered),
                "status": t.status.value,
                "created_at": t.created_at.isoformat(),
                "entered_at": t.entered_at.isoformat() if t.entered_at else "",
                "closed_at": t.closed_at.isoformat() if t.closed_at else "",
                "notes": t.notes or "",
                "close_price": "" if t.close_price is None else float(t.close_price),
                "realized_pnl_usd": "" if t.realized_pnl_usd is None else float(t.realized_pnl_usd),
            }
        )
        for tg in (t.targets or []):
            targets_rows.append(
                {
                    "id": tg.id,
                    "trade_id": tg.trade_id,
                    "target_name": tg.target_name,
                    "price": tg.price,
                    "size_pct": tg.size_pct,
                    "hit": int(tg.hit),
                    "hit_at": tg.hit_at.isoformat() if tg.hit_at else "",
                    "notes": tg.notes or "",
                }
            )

    df_trades = pd.DataFrame(trades_rows)
    df_targets = pd.DataFrame(targets_rows)

    df_events = pd.DataFrame(
        [
            {
                "id": e.id,
                "event_type": e.event_type.value,
                "amount_usd": e.amount_usd,
                "milestone_value_usd": "" if e.milestone_value_usd is None else float(e.milestone_value_usd),
                "created_at": e.created_at.isoformat(),
                "notes": e.notes or "",
            }
            for e in events
        ]
    )

    df_snaps = pd.DataFrame(
        [
            {
                "date": s.date,
                "equity_usd": float(s.equity_usd),
                "realized_pnl_usd": float(s.realized_pnl_usd),
                "unrealized_pnl_usd": float(s.unrealized_pnl_usd),
                "gross_exposure_usd": float(s.gross_exposure_usd),
                "leverage_used": float(s.leverage_used),
                "market_mode": s.market_mode,
                "unlock_requested": int(s.unlock_requested),
                "paused": int(s.paused),
                "warnings": s.warnings or "",
                "errors": s.errors or "",
                "updated_at": s.updated_at,
            }
            for s in snaps
        ]
    )

    # Build ZIP
    mem = io.BytesIO()
    with zipfile.ZipFile(mem, mode="w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("settings.json", json.dumps(settings.model_dump(), indent=2))
        z.writestr("trades.csv", df_trades.to_csv(index=False))
        z.writestr("trade_targets.csv", df_targets.to_csv(index=False))
        z.writestr("events.csv", df_events.to_csv(index=False))
        z.writestr("portfolio_daily_snapshots.csv", df_snaps.to_csv(index=False))

        z.writestr("export_meta.json", json.dumps({"exported_at_utc": _utc_now_str()}, indent=2))

    return mem.getvalue()


def _read_zip_required(z: zipfile.ZipFile, name: str) -> str:
    try:
        return z.read(name).decode("utf-8")
    except KeyError:
        raise ValueError(f"Missing file in zip: {name}")


def import_all_from_zip_bytes(
    session: Session,
    zip_bytes: bytes,
    *,
    mode: str = "merge",  # "merge" | "replace"
    dry_run: bool = True,
) -> ImportReport:
    """
    Imports settings + trades + targets + events + snapshots from a ZIP.

    mode:
      - merge: upsert into existing DB
      - replace: delete existing rows (trades/targets/events/snapshots/settings) then import

    dry_run:
      - if True: validate and count only (no DB writes)
      - if False: apply changes
    """
    errors: List[str] = []
    counts = {"settings": 0, "trades": 0, "targets": 0, "events": 0, "snapshots": 0}

    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as z:
            settings_json = _read_zip_required(z, "settings.json")
            trades_csv = _read_zip_required(z, "trades.csv")
            targets_csv = _read_zip_required(z, "trade_targets.csv")
            events_csv = _read_zip_required(z, "events.csv")
            snaps_csv = _read_zip_required(z, "portfolio_daily_snapshots.csv")

        # Parse inputs
        settings_data = json.loads(settings_json)
        settings_obj = Settings(**settings_data)
        counts["settings"] = 1

        df_trades = pd.read_csv(io.StringIO(trades_csv)) if trades_csv.strip() else pd.DataFrame()
        df_targets = pd.read_csv(io.StringIO(targets_csv)) if targets_csv.strip() else pd.DataFrame()
        df_events = pd.read_csv(io.StringIO(events_csv)) if events_csv.strip() else pd.DataFrame()
        df_snaps = pd.read_csv(io.StringIO(snaps_csv)) if snaps_csv.strip() else pd.DataFrame()

        # Build Trade objects (targets will be attached after)
        trade_objs: Dict[str, Trade] = {}
        for _, r in df_trades.iterrows():
            d = r.to_dict()

            def _dt(x: str):
                x = "" if pd.isna(x) else str(x)
                return datetime.fromisoformat(x) if x else None

            # normalize empties
            close_price = None if str(d.get("close_price", "")).strip() == "" or pd.isna(d.get("close_price")) else float(d["close_price"])
            realized_pnl = None if str(d.get("realized_pnl_usd", "")).strip() == "" or pd.isna(d.get("realized_pnl_usd")) else float(d["realized_pnl_usd"])

            t = Trade(
                id=str(d["id"]),
                ticker=str(d["ticker"]),
                asset_class=str(d["asset_class"]),
                source=str(d["source"]),
                trade_type=str(d["trade_type"]),
                entry=float(d["entry"]),
                stop=float(d["stop"]),
                be=float(d["be"]),
                capital_assigned_usd=float(d["capital_assigned_usd"]),
                entered=bool(int(d.get("entered", 0))),
                status=str(d["status"]),
                created_at=datetime.fromisoformat(str(d["created_at"])),
                entered_at=safe_iso_dt(d.get("entered_at")),
                closed_at=safe_iso_dt(d.get("closed_at")),
                notes=str(d.get("notes", "")) if not pd.isna(d.get("notes", "")) else "",
                close_price=close_price,
                realized_pnl_usd=realized_pnl,
                targets=[],
            )
            trade_objs[t.id] = t

        # Attach targets
        for _, r in df_targets.iterrows():
            d = r.to_dict()

            def _dt(x: str):
                x = "" if pd.isna(x) else str(x)
                return datetime.fromisoformat(x) if x else None

            tg = TradeTarget(
                id=str(d["id"]),
                trade_id=str(d["trade_id"]),
                target_name=str(d["target_name"]),
                price=float(d["price"]),
                size_pct=float(d["size_pct"]),
                hit=bool(int(d.get("hit", 0))),
                hit_at=safe_iso_dt(d.get("hit_at")),
                notes=str(d.get("notes", "")) if not pd.isna(d.get("notes", "")) else "",
            )
            if tg.trade_id in trade_objs:
                trade_objs[tg.trade_id].targets.append(tg)
            else:
                errors.append(f"Target {tg.id} references missing trade_id={tg.trade_id}")

        # Events
        event_objs: List[PlanEvent] = []
        for _, r in df_events.iterrows():
            d = r.to_dict()
            milestone = None if str(d.get("milestone_value_usd", "")).strip() == "" or pd.isna(d.get("milestone_value_usd")) else float(d["milestone_value_usd"])
            e = PlanEvent(
                id=str(d["id"]),
                event_type=str(d["event_type"]),
                amount_usd=float(d.get("amount_usd", 0.0)),
                milestone_value_usd=milestone,
                created_at=datetime.fromisoformat(str(d["created_at"])),
                notes=str(d.get("notes", "")) if not pd.isna(d.get("notes", "")) else "",
            )
            event_objs.append(e)

        # Snapshots: validate minimally (schema table is not a pydantic model)
        snap_rows = []
        for _, r in df_snaps.iterrows():
            d = r.to_dict()
            snap_rows.append(
                {
                    "date": str(d["date"]),
                    "equity_usd": float(d["equity_usd"]),
                    "realized_pnl_usd": float(d["realized_pnl_usd"]),
                    "unrealized_pnl_usd": float(d["unrealized_pnl_usd"]),
                    "gross_exposure_usd": float(d["gross_exposure_usd"]),
                    "leverage_used": float(d["leverage_used"]),
                    "market_mode": str(d["market_mode"]),
                    "unlock_requested": int(d.get("unlock_requested", 0)),
                    "paused": int(d.get("paused", 0)),
                    "warnings": "" if pd.isna(d.get("warnings", "")) else str(d.get("warnings", "")),
                    "errors": "" if pd.isna(d.get("errors", "")) else str(d.get("errors", "")),
                    "updated_at": str(d.get("updated_at", "")) if not pd.isna(d.get("updated_at", "")) else _utc_now_str(),
                }
            )

        counts["trades"] = len(trade_objs)
        counts["targets"] = len(df_targets)
        counts["events"] = len(event_objs)
        counts["snapshots"] = len(snap_rows)

        if errors:
            return ImportReport(ok=False, errors=errors, counts=counts)

        if dry_run:
            return ImportReport(ok=True, errors=[], counts=counts)

        # Apply replace mode
        if mode == "replace":
            session.execute(delete(TradeTargetTable))
            session.execute(delete(TradeTable))
            session.execute(delete(PlanEventTable))
            session.execute(delete(PortfolioDailySnapshotTable))
            session.execute(delete(SettingsTable))
            session.commit()

        # Write settings
        SettingsRepo(session).save(settings_obj)

        # Write trades + targets using repo upsert
        trepo = TradesRepo(session)
        for t in trade_objs.values():
            trepo.upsert_trade(t)

        # Write events
        erepo = EventsRepo(session)
        for e in event_objs:
            erepo.add_event(e)

        # Write snapshots (repo expects dict row)
    
        srepo = PortfolioSnapshotsRepo(session)
        for row in snap_rows:
            srepo.upsert_snapshot(row)

        return ImportReport(ok=True, errors=[], counts=counts)

    except Exception as e:
        return ImportReport(ok=False, errors=[str(e)], counts=counts)

