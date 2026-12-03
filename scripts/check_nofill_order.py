"""Authenticate and prove a Deribit key with one limit order that cannot fill.

The order is post-only, priced strictly below the best bid, minimum size,
then cancelled. Market orders are refused. Credentials stay in .env.
"""

import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.deribit_connector import DeribitAPIError, DeribitConfig, DeribitConnector


def _tick_for_price(instrument: dict, price: float) -> float:
    tick = float(instrument.get("tick_size") or 0.0001)
    steps = instrument.get("tick_size_steps") or []
    for step in sorted(steps, key=lambda item: item.get("above_price", 0)):
        if price > float(step.get("above_price", 0)):
            tick = float(step["tick_size"])
    return tick


def _limit_below_bid(instrument: dict, bid: float) -> float:
    """Half the bid, rounded down onto the tick that applies at that price."""
    raw = bid * 0.5
    tick = _tick_for_price(instrument, raw)
    price = round(int(raw / tick) * tick, 8)
    tick = _tick_for_price(instrument, price)
    price = round(int(price / tick) * tick, 8)
    if price >= bid:
        bid_tick = _tick_for_price(instrument, bid)
        price = round(int((bid - bid_tick) / bid_tick) * bid_tick, 8)
    return price


async def _pick_instrument(connector: DeribitConnector) -> dict:
    instruments = await connector._call("public/get_instruments", {
        "currency": "USDC",
        "kind": "option",
        "expired": False,
    })
    candidates = []
    for item in instruments:
        name = item.get("instrument_name", "")
        if not name.startswith("BTC_USDC-") or not name.endswith("-C"):
            continue
        if item.get("min_trade_amount") in (None, 0):
            continue
        candidates.append(item)
    candidates.sort(key=lambda item: item.get("expiration_timestamp", 0))
    # Skip the nearest expiries so the quote is less jumpy, then take the first liquid book.
    for item in candidates[8:80]:
        ticker = await connector._call("public/ticker", {
            "instrument_name": item["instrument_name"],
        })
        bid = ticker.get("best_bid_price") or 0
        tick = _tick_for_price(item, bid)
        if bid > tick * 2:
            item["_bid"] = bid
            return item
    raise RuntimeError("호가가 있는 BTC_USDC 콜을 찾지 못했습니다.")


async def main() -> int:
    load_dotenv(ROOT / ".env")
    config = DeribitConfig.from_env()
    if not config.client_id or not config.client_secret or "your_" in config.client_id:
        print("DERIBIT_CLIENT_ID / DERIBIT_CLIENT_SECRET 이 .env 에 없습니다. 주문은 보내지 않았습니다.")
        return 2

    order_id = None
    connector = DeribitConnector(config)
    try:
        if not await connector.connect():
            print(f"연결 실패: {config.environment}")
            return 1
        if not await connector.authenticate():
            print(f"인증 실패: {config.environment}. 키와 DERIBIT_ENV(test/production)가 같은 곳인지 확인하세요.")
            return 1

        account = await connector.get_account_summary("USDC")
        instrument = await _pick_instrument(connector)
        bid = instrument["_bid"]
        price = _limit_below_bid(instrument, bid)
        if price <= 0 or price >= bid:
            print("지정가가 매수호가 이상이라 주문을 보내지 않았습니다.")
            return 1
        amount = float(instrument["min_trade_amount"])
        symbol = instrument["instrument_name"]

        result = await connector._call("private/buy", {
            "instrument_name": symbol,
            "amount": amount,
            "type": "limit",
            "price": price,
            "post_only": True,
            "label": "nofill-auth-check",
        }, auth=True)
        order = result.get("order") or {}
        trades = result.get("trades") or []
        order_id = order.get("order_id")
        filled = float(order.get("filled_amount") or 0)
        state = order.get("order_state")
        print(
            f"env={config.environment} currency=USDC equity={account.get('equity')} "
            f"instrument={symbol} amount={amount} price={price} bid={bid} "
            f"state={state} filled={filled} trades={len(trades)} order_id={order_id}"
        )
        if filled != 0 or trades or state not in ("open", "untriggered"):
            print("주문이 미체결 상태로 남지 않았습니다.")
            return 1
        print("미체결 확인됨")
        return 0
    except DeribitAPIError as exc:
        print(f"API 오류 {exc.code}: {exc.message}")
        return 1
    finally:
        if order_id and connector.is_connected:
            try:
                cancelled = await connector.cancel_order(order_id)
                order = cancelled.get("order") or cancelled
                print(f"cancel state={order.get('order_state')} order_id={order_id}")
            except Exception as exc:
                print(f"취소 실패 order_id={order_id}: {exc}")
        await connector.disconnect()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
