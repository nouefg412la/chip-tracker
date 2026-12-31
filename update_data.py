#!/usr/bin/env python3
"""每日更新 data.json：證交所三大法人買賣超 + 集保戶股權分散表（100/400/1000 張大戶）"""
import csv, io, json, os, time, datetime as dt
import requests

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
KEEP_DAYS, KEEP_WEEKS = 20, 8
HDR = {"User-Agent": "Mozilla/5.0"}
# 集保持股分級：10=10萬1股以上 … 15=100萬1股以上，17=合計
TIERS = {100: range(10, 16), 400: range(12, 16), 1000: [15]}


def num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except ValueError:
        return 0.0


def fetch_t86(d):
    r = requests.get("https://www.twse.com.tw/rwd/zh/fund/T86",
                     params={"date": d.strftime("%Y%m%d"), "selectType": "ALL", "response": "json"},
                     headers=HDR, timeout=30)
    j = r.json()
    if j.get("stat") != "OK":
        return []
    f = j["fields"]
    find = lambda p: next(i for i, x in enumerate(f) if x.startswith(p))
    fi, it, dl = find("外陸資買賣超股數"), find("投信買賣超股數"), find("自營商買賣超股數")
    out = []
    for row in j["data"]:
        code = row[0].strip()
        if not (code.isdigit() and len(code) <= 6):
            continue
        out.append({"code": code, "name": row[1].strip(),
                    "a": round(num(row[fi]) / 1000), "b": round(num(row[it]) / 1000),
                    "c": round(num(row[dl]) / 1000)})
    return out


def fetch_tdcc(names):
    r = requests.get("https://opendata.tdcc.com.tw/getOD.ashx?id=1-5", headers=HDR, timeout=180)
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
    have = {x["date"] for x in data["chips"]}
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
                    rows = fetch_t86(d)
                except Exception as e:
                    print("T86 失敗", iso, e)
                    rows = []
                time.sleep(3)
                if rows:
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

    tw = dt.timezone(dt.timedelta(hours=8))
    data["updated"] = dt.datetime.now(tw).strftime("%Y-%m-%d %H:%M")
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    print("完成：法人", len(data["chips"]), "筆，大戶", len(data["holders"]), "筆")


if __name__ == "__main__":
    main()
