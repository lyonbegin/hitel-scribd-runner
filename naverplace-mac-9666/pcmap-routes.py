#!/usr/bin/env python3
"""Build direct PCMAP search URLs for manual use. No browser or network requests.
Routes copied from category_routes_v5.py in queue-summary.zip, plus the supplied restaurant URL.
Observed routes may vary with search conditions.
"""
import argparse
from urllib.parse import quote
HOST="https://pcmap.place.naver.com"
ROUTES={
    "음식점":"/restaurant/list",
    "카페":"/restaurant/list",
    "팝업스토어":"/popupstore/list",
    "쿠폰":"/rest/coupon",
    "N주문":"/restaurant/list",
    "편의점":"/cvs/list",
    "마트":"/place/list",
    "헤어샵":"/hairshop/list",
    "호텔":"/place/list",
    "캠핑장":"/accommodation/list",
    "모텔":"/place/list",
    "주유소":"/gas/list",
    "주차장":"/attraction/list",
    "약국":"/pharmacy/list",
    "은행":"/place/list",
    "병원":"/hospital/list",
    "응급의료시설":"/place/list",
}
def direct_url(region, category):
    if category not in ROUTES:
        raise ValueError("Unknown category")
    region=region.strip()
    if not region:
        raise ValueError("Region must not be empty")
    return HOST+ROUTES[category]+"?query="+quote(region+" "+category,safe="")
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("region")
    p.add_argument("category",choices=ROUTES)
    a=p.parse_args()
    print(direct_url(a.region,a.category))
if __name__=="__main__":main()
