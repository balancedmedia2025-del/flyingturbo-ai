"""Kochi Airport board for flyingturbo.com.
Reads the public COK departures/arrivals pages on Avionio, splits flights into domestic
(Indian airports, Terminal 1) and international (Terminal 3), merges codeshares, and
writes cok.json for the website."""
import json, re, sys, time
from html.parser import HTMLParser
import requests

INDIA = set("""AGR AGX AIP AJL AMD ATQ BBI BDQ BEK BEP BHJ BHO BHU BKB BLR BOM BUP CCJ CCU CDP CJB CNN COH COK DBR DED
DEL DGH DHM DIB DIU DMU GAU GAY GBI GOI GOP GOX GWL HBX HGI HJR HSR HYD IDR IMF ISK IXA IXB IXC IXD IXE IXG IXH IXI IXJ
IXK IXL IXM IXN IXP IXR IXS IXT IXU IXV IXW IXY IXZ JAI JDH JGA JGB JLR JRG JRH JSA KBK KJB KLH KNU KQH KTU KUU LKO LUH
MAA MYQ NAG NDC NMI PAB PAT PBD PGH PNQ PNY PYG RAJ RDP RJA RPR RQY SAG SHL SLV SSE STV SXR SXV TCR TEI TEZ TIR TJV
TNI TRV TRZ UDR VDY VGA VNS VTZ WGC ZER IXQ IXX HDO NVY DHA KDL REW SDW JRI""".split())
UA = {"User-Agent": "Mozilla/5.0 (compatible; FlyingTurboBoard/1.0; +https://www.flyingturbo.com)"}


class Rows(HTMLParser):
    def __init__(self):
        super().__init__(); self.rows, self.row, self.cell, self.inrow, self.incell = [], None, None, False, False
    def handle_starttag(self, tag, a):
        if tag == "tr": self.row, self.inrow = [], True
        elif tag in ("td", "th") and self.inrow: self.cell, self.incell = [], True
    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.incell:
            self.row.append(re.sub(r"\s+", " ", "".join(self.cell)).strip()); self.incell = False
        elif tag == "tr" and self.inrow:
            if self.row: self.rows.append(self.row)
            self.inrow = False
    def handle_data(self, d):
        if self.incell: self.cell.append(d)


def fetch(kind):
    out = []
    for page in (0, 1, 2):
        url = f"https://www.avionio.com/en/airport/cok/{kind}" + (f"?page={page}" if page else "")
        try:
            r = requests.get(url, headers=UA, timeout=30)
        except Exception as e:
            print("fetch failed", url, e); continue
        if r.status_code != 200:
            print("status", r.status_code, url); continue
        p = Rows(); p.feed(r.text)
        for c in p.rows:
            if len(c) >= 7 and re.match(r"^\d{1,2}:\d{2}$", c[0]) and re.match(r"^[A-Z]{3}$", c[2]):
                out.append(c[:7])
        time.sleep(2)
    return out


def build(kind):
    groups, order = {}, []
    for t, d, iata, city, flight, airline, status in fetch(kind):
        term = re.search(r"\s(\d)$", airline)
        airline = re.sub(r"\s\d$", "", airline)
        key = (d, t, iata)
        if key not in groups:
            groups[key] = {"time": t, "date": d, "iata": iata, "city": city, "flight": flight, "airline": airline,
                           "status": status, "terminal": term.group(1) if term else "", "codeshare": []}
            order.append(key)
        elif flight != groups[key]["flight"] and flight not in groups[key]["codeshare"]:
            groups[key]["codeshare"].append(flight)
    dom, intl = [], []
    for k in order:
        f = groups[k]
        (dom if f["iata"] in INDIA else intl).append(f)
    return {"domestic": dom, "international": intl}


def main():
    data = {"airport": "COK", "updated": int(time.time()),
            "departures": build("departures"), "arrivals": build("arrivals"), "source": "Avionio"}
    n = sum(len(v) for x in ("departures", "arrivals") for v in data[x].values())
    print("flights:", {x: {k: len(v) for k, v in data[x].items()} for x in ("departures", "arrivals")})
    if n == 0:
        sys.exit("No flights read; keeping the previous board.")
    json.dump(data, open("cok.json", "w"), ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
