#!/usr/bin/env python3
"""每日更新 data.json：上市＋上櫃的收盤價、三大法人買賣超，以及集保 100/400/1000 張大戶"""
import csv, io, json, os, time, datetime as dt
import requests

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
KEEP_DAYS, KEEP_WEEKS = 20, 6
HDR = {"User-Agent": "Mozilla/5.0"}
TIERS = {100: range(10, 16), 400: range(12, 16), 1000: [15]}  # 集保持股分級


def get(url, params=None, timeout=60):
    time.sleep(2)
    return requests.get(url, params=params, headers=HDR, timeout=timeout)


def num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except ValueError:
        return 0.0


def roc(d):
    return f"{d.year - 1911}/{d:%m/%d}"


def pick(f, must, bad=()):
    for i, x in enumerate(f):
        if all(m in x for m in must) and not any(b in x for b in bad):
            return i
    return None


def twse_chips(d):
    j = get("https://www.twse.com.tw/rwd/zh/fund/T86",
            {"date": d.strftime("%Y%m%d"), "selectType": "ALL", "response": "json"}).json()
    if j.get("stat") != "OK":
        return []
    f = j["fields"]
    find = lambda p: next(i for i, x in enumerate(f) if x.startswith(p))
    fi, it, dl = find("外陸資買賣超股數"), find("投信買賣超股數"), find("自營商買賣超股數")
    return [{"code": r[0].strip(), "name": r[1].strip(), "a": round(num(r[fi]) / 1000),
             "b": round(num(r[it]) / 1000), "c": round(num(r[dl]) / 1000)}
            for r in j["data"] if r[0].strip().isdigit() and len(r[0].strip()) <= 6]


def twse_px(d):
    j = get("https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX",
            {"date": d.strftime("%Y%m%d"), "type": "ALLBUT0999", "response": "json"}).json()
    for t in j.get("tables", []):
        if "每日收盤行情" in t.get("title", ""):
            f = t["fields"]
            ic, iv = f.index("收盤價"), f.index("成交股數")
            return {r[0].strip(): (num(r[ic]), round(num(r[iv]) / 1000)) for r in t["data"]}
    return {}


def tpex_table(d, kind):
    """回傳 (欄位名稱或 None, 資料列)；先試新版 API，失敗再試舊版"""
    ds = d.strftime("%Y/%m/%d")
    if kind == "chips":
        tries = [("https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade",
                  {"type": "Daily", "sect": "EW", "date": ds, "id": "", "response": "json"}, 1),
                 ("https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php",
                  {"l": "zh-tw", "se": "EW", "t": "D", "d": roc(d), "o": "json"}, 0)]
    else:
        tries = [("https://www.tpex.org.tw/www/zh-tw/afterTrading/otc",
                  {"date": ds, "type": "EW", "response": "json"}, 1),
                 ("https://www.tpex.org.tw/web/stock/aftertrading/daily_close_quotes/stk_quote_result.php",
                  {"l": "zh-tw", "d": roc(d), "o": "json"}, 0)]
    for url, params, new in tries:
        try:
            j = get(url, params).json()
            if new:
                t = j["tables"][0]
                return t["fields"], t["data"]
            return None, j["aaData"]
        except Exception as e:
            print("TPEx", kind, "新版" if new else "舊版", "失敗：", e)
    return None, []


def tpex_chips(d):
    f, rows = tpex_table(d, "chips")
    if f:
        fi = pick(f, ["外資及陸資", "買賣超"], ["不含", "自營商"])
        if fi is None:
            fi = pick(f, ["外資", "買賣超"])
        it = pick(f, ["投信", "買賣超"])
        dl = pick(f, ["自營商", "買賣超"], ["外資", "自行", "避險"])
        if None in (fi, it, dl):
            print("TPEx 法人欄位對不上：", f)
            return []
    else:
        fi, it, dl = 10, 13, 22
    out = []
    for r in rows:
        c = str(r[0]).strip()
        if c.isdigit() and len(c) <= 5:
            out.append({"code": c, "name": str(r[1]).strip(), "a": round(num(r[fi]) / 1000),
                        "b": round(num(r[it]) / 1000), "c": round(num(r[dl]) / 1000)})
    return out


def tpex_px(d):
    f, rows = tpex_table(d, "px")
    if f:
        ic, iv = pick(f, ["收盤"]), pick(f, ["成交股數"])
        if None in (ic, iv):
            print("TPEx 行情欄位對不上：", f)
            return {}
    else:
        ic, iv = 2, 8
    return {str(r[0]).strip(): (num(r[ic]), round(num(r[iv]) / 1000)) for r in rows}


def fetch_day(d):
    rows = twse_chips(d)
    if not rows:
        return []  # 非交易日或尚未公布
    rows += tpex_chips(d)
    px = twse_px(d)
    px.update(tpex_px(d))
    if px:
        for r in rows:
            p, v = px.get(r["code"], (0, 0))
            r["p"], r["v"] = p, v
    return rows


def fetch_tdcc(names):
    r = get("https://opendata.tdcc.com.tw/getOD.ashx?id=1-5", timeout=180)
    r.encoding = "utf-8-sig"
    rd = csv.reader(io.StringIO(r.text))
    next(rd, None)
    lv, date = {}, None
    for row in rd:
        if len(row) < 6 or row[1].strip() not in names:
            continue
        date = row[0].strip()
        lv.setdefault(row[1].strip(), {})[int(row[2])] = (num(row[3]), num(row[4]))
    iso = f"{date[:4]}-{date[4:6]}-{date[6:]}" if date else None
    rows = []
    for code, m in lv.items():
        tot = m.get(17)
        if not tot or not tot[1]:
            continue
        for t, levels in TIERS.items():
            ppl = sum(m.get(k, (0, 0))[0] for k in levels)
            sh = sum(m.get(k, (0, 0))[1] for k in levels)
            rows.append({"code": code, "name": names[code], "date": iso, "t": t,
                         "a": round(sh / tot[1] * 100, 2), "b": int(ppl), "c": int(tot[0])})
    return rows


def main():
    data = {"chips": [], "holders": []}
    if os.path.exists(OUT):
        try:
            data = json.load(open(OUT, encoding="utf-8"))
        except Exception:
            pass
    have = {x["date"] for x in data["chips"] if "p" in x}  # 沒有價格的舊資料會被重抓補齊
    d, got = dt.date.today(), 0
    for _ in range(45):
        if got >= KEEP_DAYS:
            break
        iso = d.isoformat()
        if d.weekday() < 5:
            if iso in have:
                got += 1
            else:
                try:
                    rows = fetch_day(d)
                except Exception as e:
                    print("抓取失敗", iso, e)
                    rows = []
                if rows:
                    data["chips"] = [x for x in data["chips"] if x["date"] != iso]
                    data["chips"] += [{"date": iso, **x} for x in rows]
                    got += 1
        d -= dt.timedelta(days=1)
    keep = sorted({x["date"] for x in data["chips"]})[-KEEP_DAYS:]
    data["chips"] = [x for x in data["chips"] if x["date"] in keep]

    names = {x["code"]: x["name"] for x in data["chips"]}
    try:
        old = {(x["code"], x["date"], x["t"]) for x in data["holders"]}
        data["holders"] += [x for x in fetch_tdcc(names) if (x["code"], x["date"], x["t"]) not in old]
    except Exception as e:
        print("集保資料失敗", e)
    weeks = sorted({x["date"] for x in data["holders"]})[-KEEP_WEEKS:]
    data["holders"] = [x for x in data["holders"] if x["date"] in weeks]

    data["updated"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    withp = sum(1 for x in data["chips"] if x.get("p"))
    print(f"完成：法人 {len(data['chips'])} 筆（含價格 {withp}），大戶 {len(data['holders'])} 筆，大戶週數 {len(weeks)}")


if __name__ == "__main__":
    main()
