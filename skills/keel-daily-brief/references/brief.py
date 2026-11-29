#!/usr/bin/env python3
"""Daily trading brief: one file, English first and Chinese second, with charts.

    python brief.py --data in/2026-11-18.json

Reads one JSON file (what the Slack messages of the night said, plus the two
narratives) and writes ``out/<date>/Trading-Brief-<date>.html`` and ``.pdf``.
Every figure in the brief that can be computed is computed here from the raw
values, so the caller only transcribes. Standard library only; the PDF is
printed by Microsoft Edge (headless). No network, no broker, no order.

Input (all optional except session_date; absent values are shown as no data):

    session_date  "2026-11-18"                       US session date
    account       "COMP-ACCT"
    close_et      "16:00" ("13:00" on a half day)
    nav_start, nav_close                             from the DAILY report
    flat_at       "15:47" or null
    day_stop, halt                                   booleans
    nav_series    [{"et": "10:17", "nav": 100120.5, "held": ["US.NVDA"], "status": "OK"}]
    fires         [{"et": "1002", "job": "ENTRY", "cancels": 0, "submits": 3, "verify": "OK", "notes": ""}]
    orders        [{"et": "1002", "role": "ENTRY", "symbol": "US.MRVL", "qty": 368, "limit": 95.1, "reason": "..."}]
    fills         [{"symbol": "US.MRVL", "bought": 368, "avg_buy": 95.08, "sold": 368, "avg_sell": 99.6,
                    "realised": 1663.36, "open_qty": 0}]
    alerts        ["..."]
    watch         {"ok": 13, "alert": 1, "missing": ["03:17"]}
    narrative     {"en": {"summary": "...", "highlights": ["..."], "recommendations": ["..."]},
                   "zh": {"summary": "...", "highlights": ["..."], "recommendations": ["..."]}}
    sample        true  -> a banner says the numbers are illustrative
    interim       true  -> a banner says the session was still in progress; nothing is added to history.json
"""

import argparse
import base64
import datetime as dt
import html
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
START_CAPITAL = 100000.0

INK, INK2, MUTED = "#0b0b0b", "#52514e", "#898781"
GRID, AXIS, SURFACE = "#e1e0d9", "#c3c2b7", "#fcfcfb"
GAIN, LOSS = "#2a78d6", "#eb6834"  # blue / orange: no clash between the US and the Chinese red-green conventions
FONT = '"Segoe UI", "Microsoft YaHei", system-ui, sans-serif'

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]

T = {
    "en": {
        "title": "Daily Trading Brief",
        "session": "US session {date}",
        "sub": "Simulated competition account {account} · Moomoo × Qoder AI Trading Agent Challenge · generated {now}",
        "sample": "SAMPLE — illustrative numbers to show the layout. These are not real trades.",
        "interim": "INTERIM — the session was still in progress when this was written. Figures are not final.",
        "t_pnl": "Day P&L", "t_nav": "Closing NAV", "t_cum": "Cumulative P&L", "t_trades": "Orders sent",
        "t_wl": "Names won / lost",
        "nav_provisional": "last seen at {et} ET, not the closing figure",
        "buys_sells": "{b} buys · {s} sells",
        "flat": "flat at {t} ET", "not_flat": "NOT FLAT at the close", "flat_unknown": "close-out not recorded",
        "h_summary": "Summary", "h_bought": "What the agents bought, and the result",
        "c_pnl": "Realised P&L by name, USD (before fees)", "gain": "gain", "loss": "loss",
        "th_symbol": "Name", "th_bought": "Bought", "th_avg_buy": "Avg buy", "th_sold": "Sold", "th_avg_sell": "Avg sell",
        "th_real": "Realised", "th_ret": "Return", "th_open": "Open qty", "total": "Total",
        "fees_note": "Realised figures are before fees; the NAV figures are the broker's and include fees.",
        "h_nav": "Account value through the session",
        "c_nav": "NAV at each half-hourly check, USD (US Eastern time; GMT+8 = ET + 13 h)",
        "start": "start {v}", "on_start": "on 100,000", "nav_none": "Fewer than two NAV readings arrived, so there is no curve for this session.",
        "h_days": "The competition so far", "c_days": "Day P&L by session, USD",
        "days_one": "This is the first session on record; the day-by-day chart starts with the second one.",
        "h_orders": "Order timeline", "th_et": "ET", "th_bj": "GMT+8", "th_role": "Action", "th_qty": "Qty", "th_limit": "Limit",
        "th_reason": "Reason", "h_exits": "Exits by reason", "th_count": "Count",
        "h_watch": "Monitoring", "watch_line": "Half-hourly checks: {ok} OK, {alert} ALERT, {missing} missing{which}.",
        "alerts_none": "No alert was raised.", "h_alerts": "Alerts",
        "h_reco": "Suggestions", "none": "No data.", "no_fills": "No fills were reported for this session.",
        "no_orders": "No order was reported for this session.",
        "disclaimer": "Simulated (paper) account. The suggestions concern how the automated engine is configured for this "
                      "competition; they are not investment advice.",
        "ENTRY": "BUY", "EXIT": "SELL",
        "e_dev": "Day P&L at each half-hourly check, USD (ET). High {hi} at {hi_t}, low {lo} at {lo_t}.",
        "e_pdf": "The same brief as a PDF with full charts is on the computer: {path}",
        "e_subject": "Trading Brief {date} | Day P&L {pnl} | NAV {nav}",
    },
    "zh": {
        "title": "每日交易简报",
        "session": "美股交易日 {date}",
        "sub": "模拟比赛账户 {account} · Moomoo × Qoder AI 交易智能体挑战赛 · 生成于 {now}",
        "sample": "样张——数字仅用于展示版式，不是真实成交。",
        "interim": "盘中临时版——生成时交易尚未结束，数字不是最终结果。",
        "t_pnl": "当日盈亏", "t_nav": "收盘净值", "t_cum": "累计盈亏", "t_trades": "发出订单",
        "t_wl": "标的 盈 / 亏",
        "nav_provisional": "美东 {et} 的最后读数，不是收盘值",
        "buys_sells": "买入 {b} 笔 · 卖出 {s} 笔",
        "flat": "美东 {t} 已空仓", "not_flat": "收盘时未空仓", "flat_unknown": "未记录清仓时间",
        "h_summary": "小结", "h_bought": "智能体买了什么，结果如何",
        "c_pnl": "各标的已实现盈亏，美元（未扣费用）", "gain": "盈利", "loss": "亏损",
        "th_symbol": "标的", "th_bought": "买入", "th_avg_buy": "买入均价", "th_sold": "卖出", "th_avg_sell": "卖出均价",
        "th_real": "已实现盈亏", "th_ret": "收益率", "th_open": "未平数量", "total": "合计",
        "fees_note": "已实现盈亏未扣费用；净值为券商口径，已含费用。",
        "h_nav": "盘中账户净值",
        "c_nav": "每半小时检查时的净值，美元（横轴为美东时间；北京时间 = 美东 + 13 小时）",
        "start": "起始 {v}", "on_start": "对 100,000", "nav_none": "本交易日收到的净值读数不足两个，无法画曲线。",
        "h_days": "比赛至今", "c_days": "各交易日当日盈亏，美元",
        "days_one": "这是有记录的第一个交易日，逐日图从第二个交易日开始。",
        "h_orders": "订单时间线", "th_et": "美东", "th_bj": "北京", "th_role": "动作", "th_qty": "数量", "th_limit": "限价",
        "th_reason": "原因", "h_exits": "卖出原因统计", "th_count": "笔数",
        "h_watch": "监控", "watch_line": "半小时检查：正常 {ok} 条，告警 {alert} 条，缺失 {missing} 条{which}。",
        "alerts_none": "没有告警。", "h_alerts": "告警",
        "h_reco": "建议", "none": "无数据。", "no_fills": "本交易日没有成交记录。",
        "no_orders": "本交易日没有订单记录。",
        "disclaimer": "模拟账户。建议针对的是本次比赛中自动交易引擎的参数设置，不构成投资建议。",
        "ENTRY": "买入", "EXIT": "卖出",
        "e_dev": "每半小时检查时的当日盈亏，美元（美东时间）。最高 {hi}（{hi_t}），最低 {lo}（{lo_t}）。",
        "e_pdf": "带完整图表的 PDF 版在本机：{path}",
        "e_subject": "",
    },
}


def esc(value):
    return html.escape(str(value), quote=True)


def num(value):
    try:
        number = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def money(value, sign=False, dp=2):
    if value is None:
        return "—"
    text = f"{abs(value):,.{dp}f}"
    if sign:
        return ("+" if value > 0 else "−" if value < 0 else "") + text
    return ("−" if value < 0 else "") + text


def pct(value, dp=2):
    if value is None:
        return "—"
    return ("+" if value > 0 else "−" if value < 0 else "") + f"{abs(value) * 100:.{dp}f}%"


def qty(value):
    number = num(value)
    if number is None:
        return "—"
    return f"{number:,.0f}" if float(number).is_integer() else f"{number:,.2f}"


def minutes(hhmm):
    text = str(hhmm).replace(":", "").strip()
    if len(text) < 3 or not text.isdigit():
        return None
    return int(text[:-2]) * 60 + int(text[-2:])


def clock(total):
    total %= 24 * 60
    return f"{total // 60:02d}:{total % 60:02d}"


def nice_ticks(lo, hi, target=4):
    if hi <= lo:
        hi = lo + 1.0
    raw = (hi - lo) / max(target, 1)
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    first = math.floor(lo / step) * step
    ticks, value = [], first
    while value <= hi + step * 0.5:
        ticks.append(round(value, 10))
        value += step
    if ticks[-1] < hi:
        ticks.append(round(ticks[-1] + step, 10))
    return ticks


# ---------------------------------------------------------------- figures

def compute(data, history):
    series = []
    for row in data.get("nav_series") or []:
        m, v = minutes(row.get("et", "")), num(row.get("nav"))
        if m is not None and v is not None:
            series.append({"m": m, "nav": v, "held": row.get("held") or [], "status": row.get("status", "OK")})
    series.sort(key=lambda r: r["m"])

    nav_start = num(data.get("nav_start"))
    nav_close = num(data.get("nav_close"))
    provisional = None
    if nav_start is None:
        # no DAILY report: the day starts from the previous session's close in history.json
        earlier = [d for d in history if d < str(data.get("session_date", "")) and num(history[d].get("nav_close")) is not None]
        if earlier:
            nav_start = num(history[max(earlier)]["nav_close"])
    if nav_start is None and series:
        nav_start = series[0]["nav"]
    if nav_close is None and series:
        nav_close, provisional = series[-1]["nav"], clock(series[-1]["m"])
    pnl = nav_close - nav_start if nav_close is not None and nav_start is not None else None

    fills, warnings = [], []
    for row in data.get("fills") or []:
        bought, sold = num(row.get("bought")) or 0.0, num(row.get("sold")) or 0.0
        avg_buy, avg_sell = num(row.get("avg_buy")), num(row.get("avg_sell"))
        closed = min(bought, sold)
        realised = num(row.get("realised"))
        derived = closed * (avg_sell - avg_buy) if closed and avg_buy is not None and avg_sell is not None else None
        if realised is None:
            realised = derived
        elif derived is not None and abs(realised - derived) > closed * 0.011 + 1:
            warnings.append(f"{row.get('symbol')}: realised {realised:.2f} differs from qty x (avg sell - avg buy) = {derived:.2f}")
        open_qty = num(row.get("open_qty"))
        fills.append({
            "symbol": str(row.get("symbol", "?")), "bought": bought, "sold": sold, "avg_buy": avg_buy, "avg_sell": avg_sell,
            "realised": realised, "open_qty": bought - sold if open_qty is None else open_qty,
            "ret": (avg_sell / avg_buy - 1) if closed and avg_buy and avg_sell is not None else None,
        })
    fills.sort(key=lambda r: (r["realised"] is None, -(r["realised"] or 0.0)))
    realised_total = sum(r["realised"] for r in fills if r["realised"] is not None) if fills else None

    orders = data.get("orders") or []
    exits = {}
    for order in orders:
        if str(order.get("role", "")).upper() == "EXIT":
            key = str(order.get("reason") or "?").split()[0][:40]
            exits[key] = exits.get(key, 0) + 1

    days = dict(history)
    if pnl is not None and not data.get("sample") and not data.get("interim") and provisional is None:
        days[data["session_date"]] = {"nav_close": nav_close, "pnl": pnl}
    return {
        "series": series, "nav_start": nav_start, "nav_close": nav_close, "provisional": provisional, "pnl": pnl,
        "pnl_pct": pnl / nav_start if pnl is not None and nav_start else None,
        "cum": nav_close - START_CAPITAL if nav_close is not None else None,
        "cum_pct": (nav_close - START_CAPITAL) / START_CAPITAL if nav_close is not None else None,
        "fills": fills, "realised_total": realised_total,
        "won": sum(1 for r in fills if (r["realised"] or 0) > 0), "lost": sum(1 for r in fills if (r["realised"] or 0) < 0),
        "buys": sum(1 for o in orders if str(o.get("role", "")).upper() == "ENTRY"),
        "sells": sum(1 for o in orders if str(o.get("role", "")).upper() == "EXIT"),
        "orders": orders, "exits": exits, "days": days, "warnings": warnings,
        "open": [r["symbol"] for r in fills if abs(r["open_qty"]) > 1e-9],
    }


# ---------------------------------------------------------------- charts (inline SVG)

def _svg(width, height, body, label):
    return (f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="{esc(label)}" '
            f'xmlns="http://www.w3.org/2000/svg" font-family=\'{FONT}\'>{body}</svg>')


def _hbar(zero, end, y, h, colour):
    r = 4 if abs(end - zero) >= 5 else 0
    if not r:
        x, w = min(zero, end), max(abs(end - zero), 1)
        return f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="{h}" fill="{colour}"/>'
    d = 1 if end > zero else -1
    return (f'<path d="M{zero:.1f},{y} H{end - d * r:.1f} Q{end:.1f},{y} {end:.1f},{y + r} V{y + h - r} '
            f'Q{end:.1f},{y + h} {end - d * r:.1f},{y + h} H{zero:.1f} Z" fill="{colour}"/>')


def chart_pnl(fills, t):
    rows = [(r["symbol"].replace("US.", ""), r["realised"]) for r in fills if r["realised"] is not None]
    if not rows:
        return ""
    width, row_h, bar_h, top = 680, 26, 14, 26
    has_neg, has_pos = any(v < 0 for _, v in rows), any(v > 0 for _, v in rows)
    x0 = 70 + (84 if has_neg else 6)
    x1 = width - (84 if has_pos else 6)
    lo, hi = min(0.0, min(v for _, v in rows)), max(0.0, max(v for _, v in rows))
    span = (hi - lo) or 1.0
    zero = x0 + (0 - lo) / span * (x1 - x0)
    height = top + row_h * len(rows) + 8
    parts = [
        f'<circle cx="74" cy="10" r="5" fill="{GAIN}"/><text x="84" y="14" font-size="11" fill="{INK2}">{esc(t["gain"])}</text>',
        f'<circle cx="150" cy="10" r="5" fill="{LOSS}"/><text x="160" y="14" font-size="11" fill="{INK2}">{esc(t["loss"])}</text>',
    ]
    for i, (label, value) in enumerate(rows):
        y = top + i * row_h
        end = x0 + (value - lo) / span * (x1 - x0)
        parts.append(f'<text x="62" y="{y + 12}" font-size="12" fill="{INK}" text-anchor="end">{esc(label)}</text>')
        if value:
            parts.append(_hbar(zero, end, y + 1, bar_h, GAIN if value > 0 else LOSS))
        anchor, tx = ("start", end + 6) if value >= 0 else ("end", end - 6)
        parts.append(f'<text x="{tx:.1f}" y="{y + 12}" font-size="11.5" fill="{INK2}" text-anchor="{anchor}" '
                     f'style="font-variant-numeric:tabular-nums">{money(value, sign=True)}</text>')
    parts.append(f'<line x1="{zero:.1f}" y1="{top - 4}" x2="{zero:.1f}" y2="{height - 6}" stroke="{AXIS}" stroke-width="1"/>')
    return _svg(width, height, "".join(parts), t["c_pnl"])


def chart_nav(calc, close_et, t):
    series = calc["series"]
    if len(series) < 2:
        return ""
    width, height, left, right, top, bottom = 680, 236, 62, 76, 14, 28
    m0 = min(9 * 60 + 15, series[0]["m"])
    m1 = max(minutes(close_et) or 16 * 60, series[-1]["m"])
    values = [r["nav"] for r in series] + ([calc["nav_start"]] if calc["nav_start"] is not None else [])
    lo, hi = min(values), max(values)
    pad = max((hi - lo) * 0.12, 20.0)
    ticks = nice_ticks(lo - pad, hi + pad)
    lo, hi = ticks[0], ticks[-1]

    def px(m):
        return left + (m - m0) / (m1 - m0) * (width - left - right)

    def py(v):
        return top + (hi - v) / (hi - lo) * (height - top - bottom)

    parts = []
    for tick in ticks:
        parts.append(f'<line x1="{left}" y1="{py(tick):.1f}" x2="{width - right}" y2="{py(tick):.1f}" stroke="{GRID}" stroke-width="1"/>')
        parts.append(f'<text x="{left - 8}" y="{py(tick) + 4:.1f}" font-size="11" fill="{MUTED}" text-anchor="end" '
                     f'style="font-variant-numeric:tabular-nums">{tick:,.0f}</text>')
    for hour in range(10, 17):
        if m0 <= hour * 60 <= m1:
            parts.append(f'<text x="{px(hour * 60):.1f}" y="{height - 8}" font-size="11" fill="{MUTED}" text-anchor="middle">{hour:02d}:00</text>')
    parts.append(f'<line x1="{left}" y1="{height - bottom}" x2="{width - right}" y2="{height - bottom}" stroke="{AXIS}" stroke-width="1"/>')
    if calc["nav_start"] is not None:
        y = py(calc["nav_start"])
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" stroke="{AXIS}" stroke-width="1"/>')
        end_y = py(series[-1]["nav"])
        label_y = y + 4
        if abs(label_y - (end_y + 4)) < 15:
            label_y = end_y + 4 + (15 if y >= end_y else -15)
        parts.append(f'<text x="{width - right + 9}" y="{label_y:.1f}" font-size="11" fill="{MUTED}">{esc(t["start"].format(v=money(calc["nav_start"], dp=0)))}</text>')
    points = " ".join(f"{px(r['m']):.1f},{py(r['nav']):.1f}" for r in series)
    area = f"{px(series[0]['m']):.1f},{height - bottom} {points} {px(series[-1]['m']):.1f},{height - bottom}"
    parts.append(f'<polygon points="{area}" fill="{GAIN}" opacity="0.08"/>')
    parts.append(f'<polyline points="{points}" fill="none" stroke="{GAIN}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
    last = series[-1]
    parts.append(f'<circle cx="{px(last["m"]):.1f}" cy="{py(last["nav"]):.1f}" r="5" fill="{GAIN}" stroke="{SURFACE}" stroke-width="2"/>')
    parts.append(f'<text x="{px(last["m"]) + 9:.1f}" y="{py(last["nav"]) + 4:.1f}" font-size="12" font-weight="600" fill="{INK}" '
                 f'style="font-variant-numeric:tabular-nums">{money(last["nav"], dp=0)}</text>')
    return _svg(width, height, "".join(parts), t["c_nav"])


def chart_days(days, t):
    rows = [(d, v["pnl"]) for d, v in sorted(days.items()) if v.get("pnl") is not None]
    if len(rows) < 2:
        return ""
    width, height, left, right, top, bottom = 680, 200, 62, 20, 22, 28
    lo, hi = min(0.0, min(v for _, v in rows)), max(0.0, max(v for _, v in rows))
    pad = (hi - lo) * 0.15 or 50.0
    ticks = nice_ticks(lo - (pad if lo < 0 else 0), hi + (pad if hi > 0 else 0))
    lo, hi = ticks[0], ticks[-1]

    def py(v):
        return top + (hi - v) / (hi - lo) * (height - top - bottom)

    band = (width - left - right) / len(rows)
    bar = min(24.0, band * 0.6)
    parts = []
    for tick in ticks:
        colour = AXIS if tick == 0 else GRID
        parts.append(f'<line x1="{left}" y1="{py(tick):.1f}" x2="{width - right}" y2="{py(tick):.1f}" stroke="{colour}" stroke-width="1"/>')
        parts.append(f'<text x="{left - 8}" y="{py(tick) + 4:.1f}" font-size="11" fill="{MUTED}" text-anchor="end">{tick:,.0f}</text>')
    for i, (day, value) in enumerate(rows):
        cx = left + band * (i + 0.5)
        y0, y1 = py(0), py(value)
        x = cx - bar / 2
        if abs(y1 - y0) >= 5:
            d = -1 if value > 0 else 1
            parts.append(f'<path d="M{x:.1f},{y0:.1f} V{y1 - d * 4:.1f} Q{x:.1f},{y1:.1f} {x + 4:.1f},{y1:.1f} H{x + bar - 4:.1f} '
                         f'Q{x + bar:.1f},{y1:.1f} {x + bar:.1f},{y1 - d * 4:.1f} V{y0:.1f} Z" fill="{GAIN if value > 0 else LOSS}"/>')
        elif value:
            parts.append(f'<rect x="{x:.1f}" y="{min(y0, y1):.1f}" width="{bar:.1f}" height="{max(abs(y1 - y0), 1):.1f}" fill="{GAIN if value > 0 else LOSS}"/>')
        ty = y1 - 6 if value >= 0 else y1 + 14
        parts.append(f'<text x="{cx:.1f}" y="{ty:.1f}" font-size="11.5" fill="{INK2}" text-anchor="middle">{money(value, sign=True, dp=0)}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{height - 8}" font-size="11" fill="{MUTED}" text-anchor="middle">{esc(day[5:])}</text>')
    return _svg(width, height, "".join(parts), t["c_days"])


# ---------------------------------------------------------------- HTML

def arrow(value):
    if value is None or value == 0:
        return ""
    return '<span class="arr">▲</span>' if value > 0 else '<span class="arr">▼</span>'


def tile(label, value, note=""):
    return f'<div class="tile"><div class="tl">{esc(label)}</div><div class="tv">{value}</div><div class="tn">{note}</div></div>'


def bullet_list(items):
    items = [i for i in (items or []) if str(i).strip()]
    return "<ul>" + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>" if items else ""


# ---------------------------------------------------------------- competition banner (optional)
# Shown when the data file has "banner": true or the command line has --banner. Logos are used only if the
# operator has put image files in assets/ (logo-moomoo.*, logo-qoder.*); otherwise the names are set as text.

BANNER_BG, BANNER_ACCENT = "#14161a", "#ff6a00"
# The banner is the same English text in both language sections (operator's choice, 2026-11-19).
BANNER_NAME = dict.fromkeys(("en", "zh"), "AI Trading Agent Challenge 2026")
BANNER_TAG = dict.fromkeys(("en", "zh"), "Paper-trading competition entry · daily report")
LOGO_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml", ".webp": "image/webp"}


def _logo(name):
    for ext, mime in LOGO_TYPES.items():
        path = HERE / "assets" / f"logo-{name.lower()}{ext}"
        if path.exists():
            return f'<img alt="{esc(name)}" src="data:{mime};base64,{base64.b64encode(path.read_bytes()).decode("ascii")}">'
    return f'<span class="wm">{esc(name)}</span>'


def banner(data, lang):
    account = esc(data.get("account", "COMP-ACCT"))
    dark = HERE / "assets" / "logo-lockup-dark.png"   # the two marks, white lettering, transparent: dark banner
    lockup = dark if dark.exists() else HERE / "assets" / "logo-lockup.png"   # dark on white: light banner
    if lockup.exists():
        src = base64.b64encode(lockup.read_bytes()).decode("ascii")
        return (f'<div class="banner {"logo" if lockup == dark else "light"}"><div class="brands"><img alt="moomoo × Qoder" src="data:image/png;base64,{src}"></div>'
                f'<div class="comp">{esc(BANNER_NAME[lang])}</div>'
                f'<div class="tag">{esc(BANNER_TAG[lang])} · {account}</div></div>')
    return (f'<div class="banner"><div class="brands">{_logo("moomoo")}<span class="x">×</span>{_logo("Qoder")}</div>'
            f'<div class="comp">{esc(BANNER_NAME[lang])}</div>'
            f'<div class="tag">{esc(BANNER_TAG[lang])} · {account}</div></div>')


def email_banner(data, lang):
    account = esc(data.get("account", "COMP-ACCT"))
    return (f'<table width="100%" cellspacing=0 cellpadding=0 style="margin:0 0 12px"><tr><td bgcolor="{BANNER_BG}" '
            f'style="padding:14px 16px;border-bottom:4px solid {BANNER_ACCENT};color:#ffffff">'
            f'<div style="font-size:12px;letter-spacing:1px;color:#ffffff"><b>moomoo</b> &nbsp;×&nbsp; <b>Qoder</b></div>'
            f'<div style="font-size:19px;font-weight:bold;color:#ffffff;margin-top:2px">{esc(BANNER_NAME[lang])}</div>'
            f'<div style="font-size:12px;color:#c9c8c4;margin-top:2px">{esc(BANNER_TAG[lang])} · {account}</div>'
            f'</td></tr></table>')


def section(data, calc, lang, now_text):
    t = T[lang]
    story = (data.get("narrative") or {}).get(lang) or {}
    out = [f'<section class="lang" lang="{ "zh-CN" if lang == "zh" else "en"}">']
    if data.get("banner"):
        out.append(banner(data, lang))
    out.append(f'<header><h1>{esc(t["title"])} <span class="date">· {esc(t["session"].format(date=data["session_date"]))}</span></h1>'
               f'<p class="sub">{esc(t["sub"].format(account=data.get("account", "COMP-ACCT"), now=now_text))}</p></header>')
    if data.get("sample"):
        out.append(f'<p class="sample">{esc(t["sample"])}</p>')
    if data.get("interim"):
        out.append(f'<p class="sample">{esc(t["interim"])}</p>')

    if "flat_at" in data and data.get("flat_at"):
        flat = t["flat"].format(t=data["flat_at"])
    elif calc["open"] or data.get("flat_at") is False:
        flat = t["not_flat"]
    else:
        flat = t["flat_unknown"]
    nav_note = esc(t["nav_provisional"].format(et=calc["provisional"])) if calc["provisional"] else esc(flat)
    out.append('<div class="tiles">' + "".join([
        tile(t["t_pnl"], arrow(calc["pnl"]) + money(calc["pnl"], sign=True), pct(calc["pnl_pct"])),
        tile(t["t_nav"], money(calc["nav_close"]), nav_note),
        tile(t["t_cum"], arrow(calc["cum"]) + money(calc["cum"], sign=True), pct(calc["cum_pct"]) + " " + esc(t["on_start"])),
        tile(t["t_trades"], str(calc["buys"] + calc["sells"]) if calc["orders"] else "—",
             esc(t["buys_sells"].format(b=calc["buys"], s=calc["sells"])) if calc["orders"] else ""),
        tile(t["t_wl"], f'{calc["won"]} / {calc["lost"]}' if calc["fills"] else "—", ""),
    ]) + "</div>")

    if story.get("summary") or story.get("highlights"):
        out.append(f'<h2>{esc(t["h_summary"])}</h2>')
        if story.get("summary"):
            out.append(f'<p class="lead">{esc(story["summary"])}</p>')
        out.append(bullet_list(story.get("highlights")))

    if story.get("recommendations"):
        out.append(f'<h2>{esc(t["h_reco"])}</h2>' + bullet_list(story["recommendations"]))

    out.append(f'<h2>{esc(t["h_bought"])}</h2>')
    if calc["fills"]:
        chart = chart_pnl(calc["fills"], t)
        if chart:
            out.append(f'<figure><figcaption>{esc(t["c_pnl"])}</figcaption>{chart}</figure>')
        head = "".join(f"<th>{esc(t[k])}</th>" for k in
                       ("th_symbol", "th_bought", "th_avg_buy", "th_sold", "th_avg_sell", "th_real", "th_ret", "th_open"))
        body = "".join(
            f'<tr><td class="l">{esc(r["symbol"].replace("US.", ""))}</td><td>{qty(r["bought"])}</td><td>{money(r["avg_buy"])}</td>'
            f'<td>{qty(r["sold"])}</td><td>{money(r["avg_sell"])}</td><td>{money(r["realised"], sign=True)}</td>'
            f'<td>{pct(r["ret"])}</td><td>{qty(r["open_qty"])}</td></tr>' for r in calc["fills"])
        foot = (f'<tr class="tot"><td class="l">{esc(t["total"])}</td><td></td><td></td><td></td><td></td>'
                f'<td>{money(calc["realised_total"], sign=True)}</td><td></td><td></td></tr>')
        out.append(f'<table><thead><tr>{head}</tr></thead><tbody>{body}{foot}</tbody></table>')
        out.append(f'<p class="note">{esc(t["fees_note"])}</p>')
    else:
        out.append(f'<p>{esc(t["no_fills"])}</p>')

    out.append(f'<h2>{esc(t["h_nav"])}</h2>')
    chart = chart_nav(calc, data.get("close_et", "16:00"), t)
    out.append(f'<figure><figcaption>{esc(t["c_nav"])}</figcaption>{chart}</figure>' if chart else f'<p>{esc(t["nav_none"])}</p>')

    out.append(f'<h2>{esc(t["h_days"])}</h2>')
    chart = chart_days(calc["days"], t)
    out.append(f'<figure><figcaption>{esc(t["c_days"])}</figcaption>{chart}</figure>' if chart else f'<p>{esc(t["days_one"])}</p>')

    out.append(f'<h2>{esc(t["h_orders"])}</h2>')
    if calc["orders"]:
        head = "".join(f'<th{"" if k in ("th_qty", "th_limit") else " class=l"}>{esc(t[k])}</th>'
                       for k in ("th_et", "th_bj", "th_role", "th_symbol", "th_qty", "th_limit", "th_reason"))
        rows = []
        for order in calc["orders"]:
            m = minutes(order.get("et", ""))
            role = str(order.get("role", "")).upper()
            rows.append(
                f'<tr><td class="l">{clock(m) if m is not None else "—"}</td><td class="l">{clock(m + 13 * 60) if m is not None else "—"}</td>'
                f'<td class="l">{esc(t.get(role, role))}</td><td class="l">{esc(str(order.get("symbol", "")).replace("US.", ""))}</td>'
                f'<td>{qty(order.get("qty"))}</td><td>{money(num(order.get("limit")))}</td>'
                f'<td class="l reason">{esc(order.get("reason", ""))}</td></tr>')
        out.append(f'<table><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>')
        if calc["exits"]:
            rows = "".join(f'<tr><td class="l">{esc(k)}</td><td>{v}</td></tr>' for k, v in sorted(calc["exits"].items(), key=lambda kv: -kv[1]))
            out.append(f'<h3>{esc(t["h_exits"])}</h3><table class="narrow"><thead><tr><th>{esc(t["th_reason"])}</th>'
                       f'<th>{esc(t["th_count"])}</th></tr></thead><tbody>{rows}</tbody></table>')
    else:
        out.append(f'<p>{esc(t["no_orders"])}</p>')

    watch = data.get("watch") or {}
    out.append(f'<h2>{esc(t["h_watch"])}</h2>')
    if watch:
        missing = watch.get("missing") or []
        which = (" (" + ", ".join(str(m) for m in missing) + ")") if missing else ""
        out.append("<p>" + esc(t["watch_line"].format(ok=watch.get("ok", 0), alert=watch.get("alert", 0), missing=len(missing), which=which)) + "</p>")
    alerts = data.get("alerts") or []
    out.append(bullet_list(alerts) if alerts else f'<p>{esc(t["alerts_none"])}</p>')

    out.append(f'<p class="note disc">{esc(t["disclaimer"])}</p></section>')
    return "".join(out)


# ---------------------------------------------------------------- email edition
# Mail clients drop SVG and most CSS, and the sender has to pass the body as text, so this edition is small:
# the English summary, the Chinese summary, then the charts and tables once with two-language headings.

E_H2 = "font-size:15px;margin:18px 0 6px"
E_CAP = "font-size:12px;color:#52514e;margin:4px 0"


def both(key, sep=" "):
    return f'{T["en"][key]}{sep}{T["zh"][key]}'


def e_table(head, rows, left=1):
    """rows hold escaped cell strings; the first `left` columns are left-aligned, the rest right-aligned."""
    def row(values, extra=""):
        cells = "".join(f'<td{" align=left" if i < left else ""}>{v}</td>' for i, v in enumerate(values))
        return f"<tr align=right{extra}>{cells}</tr>"
    return ('<table width="100%" cellspacing=0 cellpadding=4 style="font-size:13px">' + row(head, ' bgcolor="#f0efec" style="font-size:12px;color:#52514e"')
            + "".join(row(r) for r in rows) + "</table>")


def e_list(items):
    items = [i for i in (items or []) if str(i).strip()]
    return "<ul>" + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>" if items else ""


def e_bars(fills):
    rows = [(r["symbol"].replace("US.", ""), r["realised"]) for r in fills if r["realised"] is not None]
    if not rows:
        return ""
    top = max(abs(v) for _, v in rows) or 1.0
    out = [f'<p style="{E_CAP}">{esc(both("c_pnl", " · "))} &nbsp; <span style="color:{GAIN}">&#9632;</span> {esc(both("gain"))} &nbsp; '
           f'<span style="color:{LOSS}">&#9632;</span> {esc(both("loss"))}</p><table width="100%" cellspacing=0 cellpadding=3 style="font-size:13px">']
    for label, value in rows:
        width = max(1, round(abs(value) / top * 100))
        out.append(f'<tr><td width=56>{esc(label)}</td><td><div style="background:{GAIN if value >= 0 else LOSS};width:{width}%;height:12px">&nbsp;</div></td>'
                   f'<td width=84 align=right>{money(value, sign=True)}</td></tr>')
    return "".join(out) + "</table>"


def e_nav(calc):
    series, start = calc["series"], calc["nav_start"]
    if len(series) < 2 or start is None:
        return f'<p>{esc(both("nav_none"))}</p>'
    dev = [(clock(r["m"]), r["nav"] - start) for r in series]
    hi, lo = max(dev, key=lambda d: d[1]), min(dev, key=lambda d: d[1])
    top = max(abs(hi[1]), abs(lo[1])) or 1.0
    ups = "".join("<td>" + (f'<div style="background:{GAIN};height:{max(1, round(60 * v / top))}px"></div>' if v > 0 else "") + "</td>" for _, v in dev)
    downs = "".join("<td>" + (f'<div style="background:{LOSS};height:{max(1, round(60 * -v / top))}px"></div>' if v < 0 else "") + "</td>" for _, v in dev)
    labels = "".join(f"<td>{c if i % 2 == 0 else ''}</td>" for i, (c, _) in enumerate(dev))
    args = dict(hi=money(hi[1], sign=True, dp=0), hi_t=hi[0], lo=money(lo[1], sign=True, dp=0), lo_t=lo[0])
    caption = "".join(f'<p style="{E_CAP}">{esc(T[lang]["e_dev"].format(**args))}</p>' for lang in ("en", "zh"))
    return (f'{caption}<table width="100%" cellspacing=2 cellpadding=0 style="table-layout:fixed;font-size:1px;line-height:1px">'
            f'<tr valign=bottom height={64 if hi[1] > 0 else 2}>{ups}</tr><tr><td colspan={len(dev)} height=1 bgcolor="{AXIS}"></td></tr>'
            + (f"<tr valign=top>{downs}</tr>" if lo[1] < 0 else "")
            + f'<tr align=center style="font-size:9px;line-height:12px;color:{MUTED}">{labels}</tr></table>')


def _arrow_text(value):
    return "" if not value else ("▲ " if value > 0 else "▼ ")


def email_summary(data, calc, lang):
    t = T[lang]
    story = (data.get("narrative") or {}).get(lang) or {}
    out = [email_banner(data, lang) if data.get("banner") else "",
           f'<h1 style="font-size:20px;margin:0 0 2px">{esc(t["title"])} <span style="font-weight:400;color:#52514e">· '
           f'{esc(t["session"].format(date=data["session_date"]))}</span></h1>']
    for key in ("sample", "interim"):
        if data.get(key):
            out.append(f"<p><b>{esc(t[key])}</b></p>")
    if data.get("flat_at"):
        flat = t["flat"].format(t=data["flat_at"])
    else:
        flat = t["not_flat"] if calc["open"] else t["flat_unknown"]
    nav_note = t["nav_provisional"].format(et=calc["provisional"]) if calc["provisional"] else flat
    rows = [
        [t["t_pnl"], f'<b>{_arrow_text(calc["pnl"])}{money(calc["pnl"], sign=True)}</b> ({pct(calc["pnl_pct"])})'],
        [t["t_nav"], f'<b>{money(calc["nav_close"])}</b> · {esc(nav_note)}'],
        [t["t_cum"], f'<b>{_arrow_text(calc["cum"])}{money(calc["cum"], sign=True)}</b> ({pct(calc["cum_pct"])} {esc(t["on_start"])})'],
        [t["t_trades"], (f'<b>{calc["buys"] + calc["sells"]}</b> ({esc(t["buys_sells"].format(b=calc["buys"], s=calc["sells"]))})'
                         if calc["orders"] else "—")],
        [t["t_wl"], f'<b>{calc["won"]} / {calc["lost"]}</b>' if calc["fills"] else "—"],
    ]
    out.append("<table cellspacing=0 cellpadding=4>" + "".join(
        f'<tr><td style="color:#52514e;font-size:13px">{esc(a)}</td><td>{b}</td></tr>' for a, b in rows) + "</table>")
    if story.get("summary") or story.get("highlights"):
        out.append(f'<h2 style="{E_H2}">{esc(t["h_summary"])}</h2>')
        if story.get("summary"):
            out.append(f"<p>{esc(story['summary'])}</p>")
        out.append(e_list(story.get("highlights")))
    if story.get("recommendations"):
        out.append(f'<h2 style="{E_H2}">{esc(t["h_reco"])}</h2>' + e_list(story["recommendations"]))
    return "".join(out)


def email_data(data, calc, pdf_path):
    out = [f'<h2 style="{E_H2}">{esc(both("h_bought", " · "))}</h2>']
    if calc["fills"]:
        out.append(e_bars(calc["fills"]))
        body = [[esc(r["symbol"].replace("US.", "")), qty(r["bought"]), money(r["avg_buy"]), money(r["avg_sell"]),
                 money(r["realised"], sign=True), pct(r["ret"])] for r in calc["fills"]]
        body.append([f'<b>{esc(both("total"))}</b>', "", "", "", f'<b>{money(calc["realised_total"], sign=True)}</b>', ""])
        out.append(e_table([esc(both(k)) for k in ("th_symbol", "th_bought", "th_avg_buy", "th_avg_sell", "th_real", "th_ret")], body))
        out.append("".join(f'<p style="{E_CAP}">{esc(T[lang]["fees_note"])}</p>' for lang in ("en", "zh")))
    else:
        out.append(f'<p>{esc(both("no_fills"))}</p>')

    out.append(f'<h2 style="{E_H2}">{esc(both("h_nav", " · "))}</h2>' + e_nav(calc))

    days = [(d, v["pnl"]) for d, v in sorted(calc["days"].items()) if v.get("pnl") is not None]
    if len(days) >= 2:
        out.append(f'<h2 style="{E_H2}">{esc(both("h_days", " · "))}</h2>' + e_table(
            ["", esc(both("t_pnl")), esc(both("t_nav"))],
            [[esc(d), money(v, sign=True), money(calc["days"][d].get("nav_close"))] for d, v in days]))

    if calc["orders"]:
        rows = []
        for order in calc["orders"]:
            m = minutes(order.get("et", ""))
            role = str(order.get("role", "")).upper()
            reason = str(order.get("reason", ""))
            if "stop=" in reason:
                reason = "stop=" + reason.split("stop=", 1)[1].split()[0]
            action = f'{T["en"].get(role, role)} {T["zh"].get(role, "")}'.strip()
            rows.append([clock(m) if m is not None else "—", clock(m + 13 * 60) if m is not None else "—", esc(action),
                         esc(str(order.get("symbol", "")).replace("US.", "")), qty(order.get("qty")), money(num(order.get("limit"))),
                         esc(reason[:32])])
        out.append(f'<h2 style="{E_H2}">{esc(both("h_orders", " · "))}</h2>' + e_table(
            [esc(both(k)) for k in ("th_et", "th_bj", "th_role", "th_symbol", "th_qty", "th_limit", "th_reason")], rows, left=4))

    watch = data.get("watch") or {}
    out.append(f'<h2 style="{E_H2}">{esc(both("h_watch", " · "))}</h2>')
    if watch:
        missing = watch.get("missing") or []
        which = (" (" + ", ".join(str(m) for m in missing) + ")") if missing else ""
        for lang in ("en", "zh"):
            out.append("<p>" + esc(T[lang]["watch_line"].format(ok=watch.get("ok", 0), alert=watch.get("alert", 0), missing=len(missing), which=which)) + "</p>")
    alerts = data.get("alerts") or []
    out.append(e_list(alerts) if alerts else f'<p>{esc(both("alerts_none"))}</p>')
    notes = [T[lang]["e_pdf"].format(path=pdf_path) for lang in ("en", "zh")] if pdf_path else []
    notes += [T["en"]["disclaimer"], T["zh"]["disclaimer"]]
    out.append("".join(f'<p style="{E_CAP}">{esc(n)}</p>' for n in notes))
    return "".join(out)


def build_email(data, calc, pdf_path):
    wrap = 'style="max-width:640px;font-family:Segoe UI,Microsoft YaHei,Arial,sans-serif;color:#0b0b0b;font-size:14px;line-height:1.5"'
    rule = "<br><hr><br>"
    return (f'<div {wrap}>{email_summary(data, calc, "en")}{rule}{email_summary(data, calc, "zh")}{rule}'
            f'{email_data(data, calc, pdf_path)}</div>')


CSS = f"""
@page {{ size: A4; margin: 14mm 14mm 15mm; }}
* {{ box-sizing: border-box; }}
html {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
body {{ margin: 0 auto; max-width: 760px; padding: 24px 16px; background: {SURFACE}; color: {INK};
       font: 13px/1.55 {FONT}; }}
@media print {{ body {{ padding: 0; max-width: none; background: #fff; }} }}
section.lang + section.lang {{ break-before: page; margin-top: 48px; }}
.banner {{ background: {BANNER_BG}; color: #fff; border-bottom: 4px solid {BANNER_ACCENT}; border-radius: 8px 8px 0 0;
           padding: 14px 18px 12px; margin: 0 0 16px; break-inside: avoid; }}
.banner .brands {{ display: flex; align-items: center; gap: 10px; font-size: 13px; letter-spacing: .06em; }}
.banner .brands img {{ height: 22px; width: auto; display: block; }}
.banner .wm {{ font-weight: 650; }}
.banner .x {{ color: {BANNER_ACCENT}; font-weight: 650; }}
.banner .comp {{ font-size: 21px; font-weight: 650; line-height: 1.25; margin-top: 6px; }}
.banner .tag {{ font-size: 11.5px; color: #c9c8c4; margin-top: 2px; }}
.banner.light {{ background: #fff; color: {INK}; border: 1px solid {GRID}; border-bottom: 4px solid {BANNER_ACCENT}; }}
.banner.light .brands img, .banner.logo .brands img {{ height: 30px; margin-left: -4px; }}
.banner.light .tag {{ color: {INK2}; }}
h1 {{ font-size: 22px; line-height: 1.25; margin: 0 0 4px; font-weight: 650; }}
h1 .date {{ font-weight: 400; color: {INK2}; }}
h2 {{ font-size: 15px; margin: 22px 0 8px; font-weight: 650; break-after: avoid; }}
h3 {{ font-size: 13px; margin: 14px 0 6px; font-weight: 650; break-after: avoid; }}
p {{ margin: 6px 0; }}
.sub, .note {{ color: {MUTED}; font-size: 11.5px; }}
.disc {{ margin-top: 18px; border-top: 1px solid {GRID}; padding-top: 8px; }}
.sample {{ border: 1px solid {AXIS}; border-radius: 6px; padding: 6px 10px; font-weight: 600; margin: 10px 0; }}
.lead {{ font-size: 14px; }}
.tiles {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; margin: 14px 0 4px; }}
.tile {{ border: 1px solid {GRID}; border-radius: 8px; padding: 9px 10px; background: #fff; break-inside: avoid; }}
.tl {{ color: {INK2}; font-size: 11px; }}
.tv {{ font-size: 18px; font-weight: 650; line-height: 1.3; white-space: nowrap; }}
.tn {{ color: {MUTED}; font-size: 11px; min-height: 16px; }}
.arr {{ font-size: 11px; margin-right: 3px; vertical-align: 2px; }}
figure {{ margin: 8px 0 10px; break-inside: avoid; }}
figcaption {{ color: {INK2}; font-size: 11.5px; margin-bottom: 4px; }}
table {{ width: 100%; border-collapse: collapse; font-size: 12px; font-variant-numeric: tabular-nums; margin: 6px 0; }}
table.narrow {{ width: 50%; }}
th, td {{ padding: 4px 6px; text-align: right; border-bottom: 1px solid {GRID}; }}
th {{ color: {INK2}; font-weight: 600; border-bottom-color: {AXIS}; }}
th:first-child, th.l, td.l {{ text-align: left; }}
thead {{ display: table-header-group; }}
tr {{ break-inside: avoid; }}
tr.tot td {{ font-weight: 650; border-bottom: 0; }}
td.reason {{ color: {INK2}; font-size: 11px; max-width: 250px; overflow-wrap: anywhere; }}
ul {{ margin: 6px 0; padding-left: 20px; }}
li {{ margin: 3px 0; }}
"""


def build_html(data, calc):
    now_text = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()
    if not now_text.isascii():
        now_text = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M UTC%z")
    body = section(data, calc, "en", now_text) + section(data, calc, "zh", now_text)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Trading Brief {esc(data["session_date"])}</title><style>{CSS}</style></head><body>{body}</body></html>')


def print_pdf(html_path, pdf_path):
    browser = next((p for p in EDGE_CANDIDATES if os.path.exists(p)), None)
    if not browser:
        return "no Edge or Chrome found"
    with tempfile.TemporaryDirectory() as profile:
        cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={profile}",
               "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()]
        try:
            subprocess.run(cmd, check=False, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return f"browser failed: {exc}"
    return None if pdf_path.exists() and pdf_path.stat().st_size > 1000 else "the browser wrote no PDF"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", required=True)
    parser.add_argument("--out", default=str(HERE / "out"))
    parser.add_argument("--history", default=str(HERE / "history.json"))
    parser.add_argument("--no-pdf", action="store_true")
    parser.add_argument("--banner", action="store_true", help="competition header on every language section")
    parser.add_argument("--suffix", default="", help="extra text in the output file names, for trial renders")
    args = parser.parse_args(argv)

    data = json.loads(Path(args.data).read_text(encoding="utf-8"))
    if args.banner:
        data["banner"] = True
    date = str(data.get("session_date", ""))
    try:
        dt.date.fromisoformat(date)
    except ValueError:
        print(f"brief: session_date must be YYYY-MM-DD, got {date!r}", file=sys.stderr)
        return 2
    history_path = Path(args.history)
    try:
        history = json.loads(history_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        history = {}

    calc = compute(data, history)
    if not data.get("sample") and calc["days"] != history:
        history_path.write_text(json.dumps(calc["days"], indent=1, sort_keys=True), encoding="utf-8")

    out_dir = Path(args.out) / date
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"Trading-Brief-{date}" + ("-SAMPLE" if data.get("sample") else "-INTERIM" if data.get("interim") else "") + args.suffix
    html_path, pdf_path = out_dir / f"{stem}.html", out_dir / f"{stem}.pdf"
    html_path.write_text(build_html(data, calc), encoding="utf-8")
    problem = "skipped" if args.no_pdf else print_pdf(html_path, pdf_path)
    email_path = out_dir / f"{stem}-email.html"
    email_path.write_text(build_email(data, calc, None if problem else str(pdf_path)), encoding="utf-8")
    subject = T["en"]["e_subject"].format(date=date, pnl=money(calc["pnl"], sign=True).replace("−", "-"), nav=money(calc["nav_close"]))
    if data.get("sample"):
        subject = "[SAMPLE] " + subject
    elif data.get("interim"):
        subject = "[INTERIM] " + subject

    result = {
        "html": str(html_path), "pdf": None if problem else str(pdf_path), "pdf_problem": problem,
        "email_html": str(email_path), "email_html_bytes": email_path.stat().st_size, "email_subject": subject,
        "session_date": date, "nav_start": calc["nav_start"], "nav_close": calc["nav_close"],
        "nav_close_is_provisional": bool(calc["provisional"]), "day_pnl": calc["pnl"], "day_pnl_pct": calc["pnl_pct"],
        "cumulative": calc["cum"], "cumulative_pct": calc["cum_pct"], "realised_total_before_fees": calc["realised_total"],
        "buys": calc["buys"], "sells": calc["sells"], "names_won": calc["won"], "names_lost": calc["lost"],
        "open_positions": calc["open"], "warnings": calc["warnings"],
    }
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
