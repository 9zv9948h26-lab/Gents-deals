#!/usr/bin/env python3
"""Pulls men's products from Pakistani brand stores that run on Shopify and writes listings.json.
Run:  python3 scraper.py            (all brands)
      python3 scraper.py cougar mtj (only these)
Edit BRANDS below if a store's web address is wrong or changes. Brands that fail keep their old data."""
import json, os, re, sys, time, urllib.request, datetime

# brand id (must match the app) : store web address. Addresses other than outfitters, cougar, alkaram and mtj are
# not yet checked, so if one fails, open the brand's site and put the correct address here.
BRANDS = {
 'outfitters':'https://outfitters.com.pk', 'cougar':'https://www.cougar.com.pk',
 'alkaram':'https://www.alkaramstudio.com', 'mtj':'https://mtjonline.com',
 'edenrobe':'https://edenrobe.com', 'breakout':'https://breakout.com.pk',
 'bonanza':'https://bonanzasatrangi.com', 'khaadi':'https://pk.khaadi.com',
 'sapphire':'https://pk.sapphireonline.pk', 'gulahmed':'https://www.gulahmedshop.com',
 'diners':'https://diners.com.pk', 'engine':'https://engine.com.pk',
}
if os.environ.get('BRANDS_JSON'): BRANDS = json.loads(os.environ['BRANDS_JSON'])
COLLECTIONS = ['men','mens','gents','men-clothing','man','gents-collection','men-all']
UA = 'Mozilla/5.0 (compatible; GentsDealsBot/1.0; personal price tracker)'
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'listings.json')
REPORT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'report.json')
DISABLED = set()   # put a brand id here to skip a store that can't be read this way, e.g. {'khaadi'}

def get(url):
    err = None
    for _ in range(3):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/json'})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode('utf-8'))
        except Exception as e:
            err = e; time.sleep(2)
    raise err

def pages(base, path):
    for n in range(1, 60):
        ps = get(f'{base}{path}?limit=250&page={n}').get('products', [])
        if not ps: return
        yield from ps
        if len(ps) < 250: return
        time.sleep(1)

RULES = [
 (r'unstitched|fabric|3 piece|2 piece', 'Unstitched suit'), (r'\bpolo', 'Polo shirt'),
 (r'hoodie|sweatshirt|zipper|pullover', 'Hoodie'), (r'jacket|coat|puffer|parka', 'Winter jacket'),
 (r'jeans|denim', 'Denim jeans'), (r'waistcoat|vest', 'Waistcoat'), (r'sherwani|prince coat', 'Sherwani'),
 (r'kurta', 'KURTA'), (r'shalwar|kameez|suit', 'Shalwar kameez (stitched)'),
 (r't-?shirt|\btee', 'Plain T-shirt'), (r'dress shirt|formal shirt', 'Formal dress shirt'), (r'shirt', 'Casual shirt'),
 (r'sneaker', 'Sneakers'), (r'loafer|oxford|derby|formal shoe|dress shoe', 'Formal shoes'),
]
def classify(text):
    for pat, art in RULES:
        if re.search(pat, text):
            if art == 'KURTA': return 'White kurta' if re.search(r'white|ivory|off.?white', text) else 'Kurta'
            return art
    return 'Other'

SIZEMAP = {'SMALL':'S','MEDIUM':'M','LARGE':'L','XLARGE':'XL','XXLARGE':'XXL','2XL':'XXL','XXL':'XXL','XL':'XL'}
def norm_size(v):
    k = re.sub(r'[\s\-]', '', str(v).upper())
    return SIZEMAP.get(k, k)

def sizes_of(p, avail):
    names = [(o.get('name') if isinstance(o, dict) else str(o) or '').lower() for o in p.get('options', [])]
    idx = next((k for k, n in enumerate(names) if 'size' in n), None)
    if idx is None: return []
    out = {norm_size(v.get('option%d' % (idx + 1))) for v in avail if v.get('option%d' % (idx + 1))}
    return sorted(out)

def build(bid, base, p, strict):
    title = p.get('title', ''); typ = p.get('product_type', ''); tags = p.get('tags', [])
    if isinstance(tags, str): tags = [t.strip() for t in tags.split(',')]
    text = ' '.join([title, typ] + tags).lower()
    if re.search(r'\b(women|woman|ladies|girls?|kids?|boys?|baby|infant)\b', text): return None
    if strict and not re.search(r'\b(men|mens|man|gents?)\b', text): return None
    avail = [v for v in p.get('variants', []) if v.get('available', True) and v.get('price')]
    if not avail: return None
    v = min(avail, key=lambda x: float(x['price']))
    price = float(v['price']); c = v.get('compare_at_price')
    was = float(c) if c and float(c) > price else 0
    img = ((p.get('images') or [{}])[0].get('src')) or (p.get('image') or {}).get('src') or ''
    if 'cdn.shopify.com' in img: img += ('&' if '?' in img else '?') + 'width=240'
    return [bid, title.strip(), classify(text), round(price), round(was), f"{base}/products/{p['handle']}", img, None, sizes_of(p, avail)]

def price_on(h, day):
    p = h[0][1]
    for d, v in h:
        if datetime.date.fromisoformat(d) <= day: p = v
        else: break
    return p

def verdict(h, price, was, tdy):
    """r = real deal, f = discount looks inflated, o = price unchanged for long, n = normal, t = still tracking"""
    d0 = datetime.date.fromisoformat(h[0][0]); days = (tdy - d0).days
    if days < 14: return 't', 'Tracking since ' + d0.strftime('%d %b').lstrip('0')
    W = min(days, 60)
    series = [price_on(h, tdy - datetime.timedelta(k)) for k in range(W + 1)]
    avg = sum(series) / len(series); mn = min(series); mx = max(series)
    last = datetime.date.fromisoformat(h[-1][0]); at_cur = (tdy - last).days
    prev = h[-2][1] if len(h) > 1 else None
    if was and days >= 30 and mx < 0.9 * was: return 'f', 'Never sold near Rs {:,} in {} days'.format(was, W)
    if price <= mn and price <= 0.92 * avg: return 'r', 'Lowest in {} days'.format(W)
    if prev and prev >= price * 1.05 and at_cur <= 14 and price <= 0.95 * avg: return 'r', 'Dropped from Rs {:,} recently'.format(prev)
    if was and at_cur >= 30: return 'o', 'Same price for {} days'.format(at_cur)
    return 'n', ''

def scrape(bid, base):
    for h in COLLECTIONS:
        try: ps = list(pages(base, f'/collections/{h}/products.json'))
        except Exception: continue
        if ps: return [i for i in (build(bid, base, p, False) for p in ps) if i]
    ps = list(pages(base, '/products.json'))
    return [i for i in (build(bid, base, p, True) for p in ps) if i]

def main():
    only = sys.argv[1:] or [b for b in BRANDS if b not in DISABLED]
    try: old = json.load(open(OUT, encoding='utf-8')).get('items', [])
    except Exception: old = []
    try: oldrep = json.load(open(REPORT, encoding='utf-8')).get('brands', {})
    except Exception: oldrep = {}
    today0 = datetime.date.today().isoformat()
    items, report = [], {}
    for bid in only:
        if bid not in BRANDS: print('unknown brand', bid); continue
        prev = len([i for i in old if i[0] == bid])
        try:
            got = scrape(bid, BRANDS[bid].rstrip('/'))
            if not got: raise ValueError('no men products found')
            if prev >= 20 and len(got) < 0.5 * prev:
                raise ValueError('product count fell from %d to %d, the store may have changed' % (prev, len(got)))
            items += got
            report[bid] = {'status': 'ok', 'count': len(got), 'prev': prev, 'msg': '%d products' % len(got), 'last_ok': today0}
        except Exception as e:
            kept = [i for i in old if i[0] == bid]; items += kept
            report[bid] = {'status': 'failed', 'count': len(kept), 'prev': prev, 'msg': '%s. Kept %d old products.' % (e, len(kept)),
                           'last_ok': oldrep.get(bid, {}).get('last_ok', '')}
        time.sleep(1)
    for bid in BRANDS:
        if bid not in only:
            items += [i for i in old if i[0] == bid]
            if bid in DISABLED: report[bid] = {'status': 'disabled', 'count': 0, 'prev': 0, 'msg': 'Turned off in scraper.py', 'last_ok': ''}
    tdy = datetime.date.today(); today = tdy.isoformat()
    HIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'history.json')
    try: hist = json.load(open(HIST, encoding='utf-8'))
    except Exception: hist = {}
    old_fs = {i[5]: (i[7] if len(i) > 7 else '') for i in old}
    seen, uniq = set(), []
    for i in items:
        if i[5] in seen: continue
        seen.add(i[5])
        fresh = len(i) < 8 or i[7] is None
        i = list(i) + [None] * (11 - len(i))
        if not i[7]: i[7] = old_fs.get(i[5], today)
        i[8] = i[8] or []
        if fresh:
            e = hist.setdefault(i[5], {'h': [], 'ls': today}); e['ls'] = today
            if not e['h'] or e['h'][-1][1] != i[3]: e['h'].append([today, i[3]])
            i[9], i[10] = verdict(e['h'], i[3], i[4], tdy)
        else:
            i[9] = i[9] or 't'; i[10] = i[10] or ''
        uniq.append(i)
    for k, v in report.items(): print(f'{k:12} {v["status"].upper():9} {v["msg"]}')
    if not uniq: print('Nothing collected, listings.json not changed'); sys.exit(1)
    json.dump({'updated': datetime.date.today().strftime('%d %b %Y').lstrip('0'), 'updated_iso': today, 'items': uniq},
              open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    cut = tdy - datetime.timedelta(120)
    for u in list(hist):
        e = hist[u]
        if datetime.date.fromisoformat(e['ls']) < cut: del hist[u]; continue
        k = max([n for n, (d, _) in enumerate(e['h']) if datetime.date.fromisoformat(d) <= cut] or [0])
        e['h'] = e['h'][k:]
    json.dump(hist, open(HIST, 'w', encoding='utf-8'), separators=(',', ':'))
    json.dump({'updated_iso': today, 'brands': report}, open(REPORT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('total', len(uniq))
    bad = [k for k, v in report.items() if v['status'] == 'failed']
    if bad:
        print('NEEDS ATTENTION:', ', '.join(bad)); sys.exit(2)
if __name__ == '__main__': main()
