"""Aktualizuje zhodnocení zlata na vrdlovec.cz.

Spouští ho GitHub Action každý pracovní den odpoledne, po vyhlášení kurzu ČNB.
Cena zlata v USD za trojskou unci × kurz USD/CZK z ČNB = Kč za gram.

Soubory se přepíšou jen tehdy, když se změní zobrazené číslo (celkové
procento nebo procento p. a.). Jinak by v historii přibýval commit každý den.

Když zdroj ceny selže nebo vrátí nesmysl, skript skončí chybou a na webu
zůstane poslední platná hodnota. GitHub o selhání pošle e-mail.
"""

import json
import re
import sys
import urllib.request
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

KOREN = Path(__file__).resolve().parent.parent
INDEX = KOREN / 'index.html'
LLMS = KOREN / 'llms.txt'

UNCE_G = 31.1034768
MAX_SKOK = 0.20  # víc než 20 % proti minulé hodnotě je spíš chyba zdroje než trh


def stahni(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'vrdlovec.cz-zlato'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode('utf-8')


def zlato_usd():
    """USD za trojskou unci. Dva nezávislé zdroje, druhý jako záloha."""
    try:
        return float(json.loads(stahni('https://api.gold-api.com/price/XAU'))['price'])
    except Exception as e:
        print(f'gold-api.com selhal: {e}', file=sys.stderr)
    data = json.loads(stahni(
        'https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD'))
    return float(data[0]['spreadProfilePrices'][0]['bid'])


def kurz_usd():
    txt = stahni('https://www.cnb.cz/cs/financni-trhy/devizovy-trh/'
                 'kurzy-devizoveho-trhu/kurzy-devizoveho-trhu/denni_kurz.txt')
    for radek in txt.splitlines():
        casti = radek.split('|')
        if len(casti) == 5 and casti[3] == 'USD':
            return float(casti[4].replace(',', '.')) / int(casti[2])
    raise RuntimeError('V kurzovním lístku ČNB chybí USD')


def pct(x):
    """Stejný tvar jako v JS na stránce: +98 %."""
    return ('+' if x >= 0 else '') + f'{x * 100:.0f} %'


def main():
    html = INDEX.read_text(encoding='utf-8')
    m = re.search(r"const REF = ([\d.]+), START = new Date\('([\d-]+)'\), "
                  r"SPOT = ([\d.]+), KDY = new Date\('([\d-]+)'\);", html)
    if not m:
        raise RuntimeError('V index.html nejsou konstanty REF/START/SPOT/KDY')
    ref, start, spot_stary = float(m[1]), date.fromisoformat(m[2]), float(m[3])

    spot = round(zlato_usd() * kurz_usd() / UNCE_G, 2)
    if abs(spot / spot_stary - 1) > MAX_SKOK:
        raise RuntimeError(f'Podezřelý skok ceny: {spot_stary} → {spot} Kč/g')

    dnes = datetime.now(ZoneInfo('Europe/Prague')).date()
    roky = (dnes - start).days / 365.25
    celkem = pct(spot / ref - 1)
    rocne = pct((spot / ref) ** (1 / roky) - 1)
    print(f'{spot} Kč/g → {celkem}, {rocne} p. a.')

    s = re.search(r'<b id="zhodnoceni">([^<]*)</b>.*?<em id="pa">([^<]*)&nbsp;a\.</em>', html)
    if s and s[1] == celkem and s[2] == f'{rocne} p.':
        print('Zobrazené číslo se nemění, nic nepřepisuji.')
        return

    html = html.replace(m[0], f"const REF = {m[1]}, START = new Date('{m[2]}'), "
                              f"SPOT = {spot:.2f}, KDY = new Date('{dnes.isoformat()}');")
    html, n = re.subn(r'(<b id="zhodnoceni">)[^<]*(</b>)', rf'\g<1>{celkem}\g<2>', html)
    html, n2 = re.subn(r'(<em id="pa">)[^<]*(</em>)', rf'\g<1>{rocne} p.&nbsp;a.\g<2>', html)
    if n != 1 or n2 != 1:
        raise RuntimeError('V index.html chybí prvek zhodnoceni nebo pa')
    INDEX.write_text(html, encoding='utf-8', newline='\n')

    llms = LLMS.read_text(encoding='utf-8')
    llms, n = re.subn(r'Od založení [+−-]?\d+ %, tj\. [+−-]?\d+ % p\. a\.',
                      f'Od založení {celkem}, tj. {rocne} p. a.', llms)
    if n != 1:
        raise RuntimeError('V llms.txt chybí věta o zhodnocení Goldy')
    LLMS.write_text(llms, encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
