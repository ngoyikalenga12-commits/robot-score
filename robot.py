import csv
import html
import io
import json
import math
import threading
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

DOMAINE = 'www.football-data.co.uk'
URL_FIX = f'https://{DOMAINE}/fixtures.csv'
LIGUES = {
    'E0': ('England', 'PREMIER LEAGUE'),
    'E1': ('England', 'CHAMPIONSHIP'),
    'E2': ('England', 'LEAGUE ONE'),
    'E3': ('England', 'LEAGUE TWO'),
    'EC': ('England', 'NATIONAL LEAGUE'),
    'F1': ('France', 'LIGUE 1'),
    'SP1': ('Spain', 'LA LIGA'),
    'D1': ('Germany', 'BUNDESLIGA'),
    'I1': ('Italy', 'SERIE A'),
    'I2': ('Italy', 'SERIE B'),
    'B1': ('Belgium', 'PRO LEAGUE'),
    'P1': ('Portugal', 'PRIMEIRA LIGA'),
    'SC0': ('Scotland', 'PREMIERSHIP'),
}
SAISONS = ('2627', '2526')
COUPON_FILE = Path(__file__).resolve().parent / 'coupons_v4.json'
FACT = [math.factorial(k) for k in range(16)]
CACHE_TTL = 900  # secondes (15 min)
_CACHE_LOCK = threading.Lock()
_CACHE_LIGUES = {}

DEFAULT_LINKS = {
    'channel_url': 'https://whatsapp.com/channel/0029VadpjVBK5cD6EKShsf2E',
    'group_url': 'https://t.me/exactscorenathan',
    'social_url': 'https://whatsapp.com/channel/0029VadpjVBK5cD6EKShsf2E',
}


def dl(url, nom):
    chemin = Path(__file__).resolve().parent / nom
    try:
        with urlopen(Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=15) as r:
            brut = r.read()
        try:
            t = brut.decode('utf-8-sig')
        except UnicodeDecodeError:
            t = brut.decode('cp1252', errors='replace')
        if not t.splitlines() or 'HomeTeam' not in t.splitlines()[0]:
            raise ValueError('CSV invalide')
        chemin.write_text(t, encoding='utf-8')
        return t
    except Exception:
        if chemin.exists():
            return chemin.read_text(encoding='utf-8')
        raise


def pdate(s):
    for f in ('%d/%m/%Y', '%d/%m/%y', '%Y-%m-%d'):
        try:
            return datetime.strptime(s.strip(), f).date()
        except ValueError:
            pass
    return None


def entier(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def coup_envoi(d, h):
    """Heure britannique du CSV -> heure de l'appareil (None si inconnue)."""
    try:
        t = datetime.strptime(h.strip(), '%H:%M')
    except ValueError:
        return None
    uk = datetime(d.year, d.month, d.day, t.hour, t.minute)

    def dernier_dimanche(mois):
        j = datetime(d.year, mois, 31, 1)
        return j - timedelta(days=(j.weekday() + 1) % 7)

    # Heure d'ete britannique : UTC+1 de fin mars a fin octobre
    if dernier_dimanche(3) <= uk < dernier_dimanche(10):
        uk -= timedelta(hours=1)
    return uk.replace(tzinfo=timezone.utc).astimezone()


def heure_locale(d, h):
    c = coup_envoi(d, h) if d else None
    return c.strftime('%H:%M') if c else (h or '--:--')


def pois(k, lam):
    return math.exp(-lam) * (lam ** k) / FACT[k]


def tau(x, y, ld, le, rho=-0.11):
    r = max(-0.5, min(0.5, rho))
    if (x, y) == (0, 0):
        val = 1.0 - (ld * le * r)
    elif (x, y) == (0, 1):
        val = 1.0 + (ld * r)
    elif (x, y) == (1, 0):
        val = 1.0 + (le * r)
    elif (x, y) == (1, 1):
        val = 1.0 - r
    else:
        val = 1.0
    return max(0.0, val)


def cibles():
    t = dl(URL_FIX, 'cache_fixtures.csv')
    auj = datetime.now().date()
    matchs = []
    for r in csv.DictReader(io.StringIO(t)):
        dv = (r.get('Div') or '').strip()
        dom = (r.get('HomeTeam') or '').strip()
        ext = (r.get('AwayTeam') or '').strip()
        d = pdate(r.get('Date') or '')
        if dv and dom and ext and d:
            pays, lg = LIGUES.get(dv, ('Europe', f'DIV {dv}'))
            matchs.append(dict(div=dv, pays=pays, ligue=lg, d=d,
                               h=(r.get('Time') or '--:--').strip(), dom=dom, ext=ext))
    # On ecarte les matchs deja commences
    maintenant = datetime.now(timezone.utc)
    a_venir = []
    for m in matchs:
        c = coup_envoi(m['d'], m['h'])
        if (c > maintenant) if c else (m['d'] >= auj):
            m['h'] = heure_locale(m['d'], m['h'])
            a_venir.append(m)
    d = min((m['d'] for m in a_venir), default=auj)
    return [m for m in a_venir if m['d'] == d], d.strftime('%d/%m/%Y')


def lire_ligue(div, use_cache=True):
    now = time.monotonic()
    if use_cache:
        with _CACHE_LOCK:
            cached = _CACHE_LIGUES.get(div)
            if cached and (now - cached[0]) < CACHE_TTL:
                return cached[1]
    for s in SAISONS:
        try:
            t = dl(f'https://{DOMAINE}/mmz4281/{s}/{div}.csv', f'cache_{s}_{div}.csv')
            rows = list(csv.DictReader(io.StringIO(t)))
            if any(entier(r.get('FTHG')) is not None and entier(r.get('FTAG')) is not None for r in rows):
                with _CACHE_LOCK:
                    _CACHE_LIGUES[div] = (now, rows)
                return rows
        except Exception:
            pass
    return []


def modele(rows):
    h = [
        (r['HomeTeam'].strip(), r['AwayTeam'].strip(), entier(r.get('FTHG')), entier(r.get('FTAG')))
        for r in rows
        if r.get('HomeTeam') and r.get('AwayTeam')
        and entier(r.get('FTHG')) is not None and entier(r.get('FTAG')) is not None
    ]
    if not h:
        return None
    md = sum(x[2] for x in h) / len(h)
    me = sum(x[3] for x in h) / len(h)
    if md <= 0 or me <= 0:
        return None
    fc = {}
    for eq in {x[0] for x in h} | {x[1] for x in h}:
        dm = [x for x in h if x[0] == eq]
        ex = [x for x in h if x[1] == eq]
        fc[eq] = (
            (sum(x[2] for x in dm) + 2 * md) / (len(dm) + 2) / md,
            (sum(x[3] for x in dm) + 2 * me) / (len(dm) + 2) / me,
            (sum(x[3] for x in ex) + 2 * me) / (len(ex) + 2) / me,
            (sum(x[2] for x in ex) + 2 * md) / (len(ex) + 2) / md,
        )
    return md, me, fc


def ratio_mt(rows, dom, ext):
    dom_n = (dom or '').strip()
    ext_n = (ext or '').strip()
    ligue = []
    equipes = []
    for r in rows:
        a, b, c, d = (entier(r.get(k)) for k in ('FTHG', 'FTAG', 'HTHG', 'HTAG'))
        if None in (a, b, c, d) or min(a, b, c, d) < 0 or c > a or d > b:
            continue
        g1 = c + d
        paire = (g1, (a + b) - g1)
        ligue.append(paire)
        h_team = (r.get('HomeTeam') or '').strip()
        a_team = (r.get('AwayTeam') or '').strip()
        if h_team == dom_n or a_team == ext_n:
            equipes.append(paire)
    use_teams = len(equipes) >= 5 and sum(x[0] + x[1] for x in equipes) >= 10
    data = equipes if use_teams else ligue
    if not data:
        return 0.45
    g1_sum = sum(x[0] for x in data)
    g2_sum = sum(x[1] for x in data)
    return (g1_sum + 4.5) / (g1_sum + g2_sum + 10.0)


def calcul(mod, dom, ext, dc, ratio, rho=-0.11):
    md, me, fc = mod
    ad, dd, _, _ = fc.get(dom, (1.0, 1.0, 1.0, 1.0))
    _, _, ae, de = fc.get(ext, (1.0, 1.0, 1.0, 1.0))
    ld = max(0.05, ad * de * md)
    le = max(0.05, ae * dd * me)
    total = draw = btts = mt1 = mt2 = egal = 0.0
    bv = -1.0
    score = '0-0'
    r = max(0.05, min(0.95, ratio))
    for i in range(16):
        pi = pois(i, ld)
        for j in range(16):
            v = pi * pois(j, le)
            if dc:
                v *= tau(i, j, ld, le, rho=rho)
            if v <= 0.0:
                continue
            total += v
            if v > bv:
                bv = v
                score = f'{i}-{j}'
            if i == j:
                draw += v
            if i > 0 and j > 0:
                btts += v
            n = i + j
            for k in range(n + 1):
                z = v * math.comb(n, k) * (r ** k) * ((1.0 - r) ** (n - k))
                if 2 * k > n:
                    mt1 += z
                elif 2 * k < n:
                    mt2 += z
                else:
                    egal += z
    if total <= 0.0:
        return dict(score='0-0', exact=0.0, draw=0.0, btts=0.0, mt1=0.0, mt2=0.0, egal=0.0)
    return dict(score=score, exact=bv / total, draw=draw / total, btts=btts / total,
                mt1=mt1 / total, mt2=mt2 / total, egal=egal / total)


def esc(v):
    return html.escape(str(v))


def entete(m):
    return (
        f"<div class='meta'><span>{esc(m['pays'])}</span><b>{esc(m['ligue'])}</b><span>{esc(m['h'])}</span></div>"
        f"<div class='vs'><span>{esc(m['dom'])}</span><span class='dot'>VS</span><span>{esc(m['ext'])}</span></div>"
    )


def cartes(items):
    return ''.join(f"<div class='card'>{entete(m)}{contenu}</div>" for m, contenu in items) or "<p class='empty'>Aucun match disponible.</p>"


def resultats_jour(ligues=None):
    auj = datetime.now().date()
    resultat = []
    for dv, (pays, ligue) in LIGUES.items():
        for r in (ligues[dv] if ligues is not None else lire_ligue(dv)):
            if pdate(r.get('Date') or '') != auj:
                continue
            a, b = entier(r.get('FTHG')), entier(r.get('FTAG'))
            if a is None or b is None:
                continue
            resultat.append(dict(
                div=dv, pays=pays, ligue=ligue, h=heure_locale(auj, r.get('Time') or '--:--'),
                dom=(r.get('HomeTeam') or '').strip(), ext=(r.get('AwayTeam') or '').strip(),
                a=a, b=b, ht1=entier(r.get('HTHG')), ht2=entier(r.get('HTAG'))))
    return resultat


def choix(result, marche):
    if marche == 'exact':
        return 'Score exact ' + result['score'], result['exact'], result['score']
    if marche == 'draw':
        return 'Match nul — Oui', result['draw'], 'draw'
    if marche == 'btts':
        return 'Les deux équipes marquent — Oui', result['btts'], 'btts'
    if result['mt1'] >= result['mt2']:
        return '1re mi-temps avec plus de buts', result['mt1'], 'mt1'
    return '2e mi-temps avec plus de buts', result['mt2'], 'mt2'


def verifie(m, cle):
    a, b = m['a'], m['b']
    if cle == 'draw':
        return a == b
    if cle == 'btts':
        return a > 0 and b > 0
    if cle in ('mt1', 'mt2'):
        if m['ht1'] is None or m['ht2'] is None:
            return None
        premiere = m['ht1'] + m['ht2']
        seconde = a + b - premiere
        return premiere > seconde if cle == 'mt1' else premiere < seconde
    return cle == f'{a}-{b}'


def historique_marche(marche, dc, ligues=None):
    auj = datetime.now().date()
    rows = {}
    mods = {}
    items = []
    for m in resultats_jour(ligues):
        dv = m['div']
        if dv not in rows:
            source = ligues[dv] if ligues is not None else lire_ligue(dv)
            rows[dv] = [r for r in source if (pdate(r.get('Date') or '') or auj) < auj]
            mods[dv] = modele(rows[dv])
        if not mods[dv]:
            continue
        ratio = ratio_mt(rows[dv], m['dom'], m['ext'])
        result = calcul(mods[dv], m['dom'], m['ext'], dc, ratio)
        nom, prob, cle = choix(result, marche)
        items.append((prob, m, nom, cle))
    items.sort(key=lambda x: x[0], reverse=True)
    cartes_items = []
    for prob, m, nom, cle in items[:6]:
        ok = verifie(m, cle)
        statut = 'Non vérifiable' if ok is None else ('✓ Réussi' if ok else '✗ Non réussi')
        couleur = '#94A3B8' if ok is None else ('#22C55E' if ok else '#EF4444')
        content = (
            f"<div class='marche'>{esc(nom)}</div>"
            f"<div class='pills'><span class='green'>{prob*100:.1f}%</span><span class='gold'>{m['a']} - {m['b']}</span></div>"
            f"<p class='fin' style='color:{couleur}'>{statut}</p>"
        )
        cartes_items.append((m, content))
    return cartes(cartes_items)


def lire_coupons():
    try:
        return json.loads(COUPON_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def doublons(tickets):
    """Vrai si un même match figure dans plusieurs coupons (ancien bug)."""
    cles = [(x['div'], x['dom'], x['ext']) for t in tickets for x in t]
    return len(cles) != len(set(cles))


def sauver_coupons(data, date):
    archive = lire_coupons()
    # On remplace aussi les coupons identiques du jour créés par l'ancienne version
    aujourdhui = datetime.now().date()
    a_refaire = date not in archive or (pdate(date) > aujourdhui and doublons(archive[date]))
    if data and a_refaire:
        archive[date] = data
        tmp = COUPON_FILE.with_suffix('.tmp')
        tmp.write_text(json.dumps(archive, ensure_ascii=False), encoding='utf-8')
        tmp.replace(COUPON_FILE)
    return archive


def coupon_html(tickets):
    if not tickets:
        return "<p class='empty'>Aucun match analysable pour cette date.</p>"
    out = []
    for n, ticket in enumerate(tickets, 1):
        rows = []
        for x in ticket:
            rows.append(
                f"<div class='marche'><b>{esc(x['dom'])} — {esc(x['ext'])}</b><br>"
                f"{esc(x['marche'])} • {esc(x.get('loi','Poisson'))}"
                f"<div class='pills'><span class='green'>{x['prob']*100:.1f}%</span></div></div>"
            )
        total = math.prod(x['prob'] for x in ticket)
        out.append(
            f"<div class='card'><h2>🎟️ Coupon {n} • {len(ticket)}/5 matchs</h2>{''.join(rows)}"
            f"<p class='fin'>Chance estimée de tout réussir : {total*100:.2f}%</p></div>"
        )
    return ''.join(out)


def coupon_historique(archive, ligues):
    finished = {}
    for dv, rows in ligues.items():
        for r in rows:
            d = pdate(r.get('Date') or '')
            a, b = entier(r.get('FTHG')), entier(r.get('FTAG'))
            if d and a is not None and b is not None:
                cle = (d.strftime('%d/%m/%Y'), dv, (r.get('HomeTeam') or '').strip(), (r.get('AwayTeam') or '').strip())
                finished[cle] = dict(a=a, b=b, ht1=entier(r.get('HTHG')), ht2=entier(r.get('HTAG')))
    out = []
    for date, tickets in sorted(archive.items(), key=lambda x: datetime.strptime(x[0], '%d/%m/%Y'), reverse=True):
        out.append(f'<h2>{esc(date)}</h2>')
        for n, ticket in enumerate(tickets, 1):
            details = []
            valid = known = 0
            for x in ticket:
                m = finished.get((date, x['div'], x['dom'], x['ext']))
                ok = verifie(m, x['cle']) if m else None
                if ok is not None:
                    known += 1
                    valid += int(ok)
                status = 'En attente / données indisponibles' if ok is None else ('✓ Réussi' if ok else '✗ Non réussi')
                color = '#94A3B8' if ok is None else ('#22C55E' if ok else '#EF4444')
                score = f"{m['a']}-{m['b']}" if m else '—'
                details.append(
                    f"<div class='marche'><b>{esc(x['dom'])} — {esc(x['ext'])}</b><br>"
                    f"{esc(x['marche'])} • {esc(x.get('loi','Poisson'))} • {x['prob']*100:.1f}%<br>"
                    f"Score : {score}<br><span style='color:{color}'>{status}</span></div>"
                )
            bilan = f'{valid}/{len(ticket)} réussis' if known == len(ticket) else f'{valid}/{known} vérifiés • {len(ticket)-known} en attente'
            out.append(f"<div class='card'><h2>Coupon {n}</h2>{''.join(details)}<p class='fin'>{bilan}</p></div>")
    return ''.join(out) or "<p class='empty'>Aucun coupon enregistré.</p>"


def generer_coupons(data, date, nb_coupons=3, taille=5, autoriser_doublons_matchs=False):
    candidats = []
    for m, p, d in data:
        for k in ('exact', 'draw', 'btts', 'mt'):
            for loi, result in (('Poisson', p), ('Dixon-Coles', d)):
                nom, prob, cle = choix(result, k)
                if not math.isfinite(prob) or prob <= 0:
                    continue
                candidats.append(dict(date=date, dom=m['dom'], ext=m['ext'], div=m['div'],
                                      marche=nom, prob=prob, cle=cle, loi=loi, marche_id=k))
    candidats.sort(key=lambda x: x['prob'], reverse=True)
    tickets = []
    global_used = set()
    for _ in range(nb_coupons):
        ticket = []
        used_matches = set()
        used_types = set()
        for diversifier in (True, False):
            for x in candidats:
                if len(ticket) == taille:
                    break
                key = (x['div'], x['dom'], x['ext'])
                typ = (x['marche_id'], x['loi'])
                if key in used_matches:
                    continue
                if not autoriser_doublons_matchs and key in global_used:
                    continue
                if diversifier and typ in used_types:
                    continue
                ticket.append(x)
                used_matches.add(key)
                used_types.add(typ)
                global_used.add(key)
        if ticket:
            tickets.append(ticket)
    return tickets


CSS = """
body{margin:0;background:#080B10;color:#F8FAFC;font-family:sans-serif;padding:16px}main{max-width:600px;margin:auto}h2{text-align:center;font-size:19px;margin:8px 0}h1{text-align:center;color:#E5C158;font-size:20px}.sub{text-align:center;color:#94A3B8;font-size:13px;margin-bottom:18px}.grid{display:grid;grid-template-columns:repeat(2,1fr);gap:8px}
button{cursor:pointer;background:#152232;color:#F8FAFC;border:0;border-radius:10px;padding:9px 14px;margin:4px 0}
input,select{display:block;box-sizing:border-box;width:100%;margin:6px 0;padding:10px;border-radius:8px;border:1px solid #334155;background:#152232;color:#F8FAFC}
.tile{border-radius:22px;padding:24px 6px;display:flex;flex-direction:column;align-items:center;gap:14px;font-size:13px;font-weight:600}.ico{width:60px;height:60px;border-radius:50%;background:#2C3B4E;display:flex;align-items:center;justify-content:center;font-size:28px}.ico img{width:100%;height:100%;object-fit:cover;border-radius:50%}
#admin-lock{position:absolute;right:12px;top:12px;background:transparent;opacity:.35;font-size:12px;padding:5px}
#menu{position:absolute;left:12px;top:12px}
.back{color:#E5C158;margin-bottom:12px}.card{background:#0D1117;border:1.5px solid #B99733;border-radius:14px;padding:12px;margin-bottom:12px}.meta{display:flex;justify-content:space-between;gap:5px;font-size:12px;color:#CBD5E1;margin-bottom:10px}.vs{display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:8px;text-align:center;font-weight:700;margin-bottom:10px}.dot{background:#D9EC3A;color:#0B0F14;border-radius:50%;padding:6px;font-size:11px}.pills{display:flex;justify-content:center;gap:6px;font-weight:700;font-size:13px;margin-top:6px;flex-wrap:wrap}.gold{background:#D9B43A;color:#0B0F14;padding:5px 10px;border-radius:6px}.green{background:#22C55E;color:#fff;padding:5px 10px;border-radius:6px}.marche{margin-top:14px;text-align:center;color:#CBD5E1}.hide{display:none}.empty{text-align:center;color:#94A3B8}.fin{text-align:center;color:#22C55E;font-size:12px}
.drawer-backdrop{position:fixed;inset:0;background:#0008}.drawer{position:fixed;top:0;bottom:0;left:0;width:240px;background:#152232;padding:20px}.drawer a{display:block;color:#F8FAFC;padding:12px 0;text-decoration:none}
"""

JS = """
function $(id){return document.getElementById(id);}
function go(id){
  document.querySelectorAll('section').forEach(s=>s.classList.toggle('hide',s.id!==id));
  window.scrollTo(0,0);
}
function toggleDrawer(){
  $('drawer').classList.toggle('hide');
  $('drawer-backdrop').classList.toggle('hide');
}
const CODE_DEFAUT='1234';
function lire(k,d){try{const v=localStorage.getItem(k);return v===null?d:JSON.parse(v);}catch(e){return d;}}
function ecrire(k,v){try{localStorage.setItem(k,JSON.stringify(v));return true;}catch(e){alert('Enregistrement impossible (image trop lourde ?)');return false;}}
function image(input,suite){
  const f=input.files[0];
  if(!f){suite(null);return;}
  if(f.size>1000000){alert('Image trop lourde : 1 Mo maximum');return;}
  const r=new FileReader();r.onload=()=>suite(r.result);r.readAsDataURL(f);
}
function tuiles(){
  const t={};
  document.querySelectorAll('#home .tile').forEach(b=>{t[b.getAttribute('onclick').split("'")[1]]=b;});
  return t;
}
const origine={};
function appliquer(){
  const marque=lire('marque',{});
  $('brand-title').textContent=marque.nom||'Correct Score Stats';
  $('brand-logo').style.display=marque.logo?'block':'none';
  if(marque.logo)$('brand-logo').src=marque.logo;
  const cols=lire('colonnes',{});
  Object.entries(tuiles()).forEach(([k,b])=>{
    const c=cols[k]||{};
    b.lastElementChild.textContent=c.nom||origine[k].nom;
    const ico=b.firstElementChild;
    if(c.logo){const i=document.createElement('img');i.src=c.logo;ico.replaceChildren(i);}
    else ico.textContent=origine[k].ico;
  });
}
function ouvrir(ok){
  $('admin-panel').classList.toggle('hide',!ok);
  $('column-settings').classList.toggle('hide',!ok);
  $('admin-pass').classList.toggle('hide',ok);
  $('admin-enter').classList.toggle('hide',ok);
  $('admin-status').textContent=ok?'Administrateur connecté.':'Entrez le code administrateur.';
}
function secretAdmin(){if($('admin'))go('admin');}
function adminLogin(){
  if($('admin-pass').value===lire('code',CODE_DEFAUT)){$('admin-pass').value='';ouvrir(true);}
  else $('admin-status').textContent='Code incorrect.';
}
function adminLogout(){ouvrir(false);go('home');}
function changePass(){
  const v=$('new-pass').value.trim();
  if(v.length<4){alert('4 caractères minimum');return;}
  if(ecrire('code',v)){$('new-pass').value='';alert('Code modifié');}
}
function saveBrand(){
  image($('logo-file'),logo=>{
    const m=lire('marque',{});
    const nom=$('app-name').value.trim();
    if(nom)m.nom=nom;
    if(logo)m.logo=logo;
    if(ecrire('marque',m))appliquer();
  });
}
function resetBrand(){
  const m=lire('marque',{});delete m.logo;
  ecrire('marque',m);appliquer();
}
function saveColumn(){
  image($('column-logo'),logo=>{
    const cols=lire('colonnes',{}),k=$('column-key').value,c=cols[k]||{};
    const nom=$('column-name').value.trim();
    if(nom)c.nom=nom;
    if(logo)c.logo=logo;
    cols[k]=c;
    if(ecrire('colonnes',cols))appliquer();
  });
}
function resetColumn(){
  const cols=lire('colonnes',{});delete cols[$('column-key').value];
  ecrire('colonnes',cols);appliquer();
}
if($('column-key')){
  Object.entries(tuiles()).forEach(([k,b])=>{
    origine[k]={nom:b.lastElementChild.textContent,ico:b.firstElementChild.textContent};
    $('column-key').add(new Option(origine[k].nom,k));
  });
  appliquer();
}
"""

ADMIN_HTML = """<div class='card'><p id='admin-status'>Entrez le code administrateur.</p><input id='admin-pass' type='password' placeholder='Code administrateur'><button id='admin-enter' onclick='adminLogin()'>Entrer</button><div id='admin-panel' class='hide'><p>Nom de l'application</p><input id='app-name' maxlength='60'><p>Photo du logo</p><input id='logo-file' type='file' accept='image/png,image/jpeg,image/webp'><button onclick='saveBrand()'>Enregistrer logo et nom</button><button onclick='resetBrand()'>Logo par défaut</button><p>Changer le code</p><input id='new-pass' type='password' placeholder='Nouveau code'><button onclick='changePass()'>Changer le code</button><button onclick='adminLogout()'>Déconnexion</button></div></div><div id='column-settings' class='card hide'><h2>Personnaliser les colonnes</h2><p>Choisissez une colonne, son nom et son image.</p><select id='column-key'></select><input id='column-name' maxlength='60' placeholder='Nouveau nom'><input id='column-logo' type='file' accept='image/png,image/jpeg,image/webp'><button onclick='saveColumn()'>Enregistrer la colonne</button><button onclick='resetColumn()'>Restaurer cette colonne</button></div>"""


def page_html():
    try:
        ms, date = cibles()
        ligues_needed = set(LIGUES) | {m['div'] for m in ms}
        hist_ligues = {dv: lire_ligue(dv) for dv in ligues_needed}
        mods = {dv: modele(rs) for dv, rs in hist_ligues.items()}
        data = []
        for m in ms:
            mod = mods.get(m['div'])
            if not mod:
                continue
            ratio = ratio_mt(hist_ligues[m['div']], m['dom'], m['ext'])
            data.append((m,
                         calcul(mod, m['dom'], m['ext'], False, ratio),
                         calcul(mod, m['dom'], m['ext'], True, ratio)))

        definitions = {
            'exact': ('🎯', 'Score exact'),
            'draw': ('🤝', 'Match nul (Draw)'),
            'btts': ('⚽', 'Les deux équipes marquent'),
            'mt': ('⏱️', 'Mi-temps avec plus de buts'),
        }
        lois = [('p', 1, 'Loi de Poisson'), ('d', 2, 'Dixon-Coles')]

        def tile(ico, t, action):
            return f'<button class="tile" onclick="{action}"><span class="ico">{ico}</span><span>{esc(t)}</span></button>'

        def header(t, sub, back):
            return f'<button class="back" onclick="go(\'{back}\')">← Retour</button><h2>{esc(t)}</h2><div class="sub">{esc(sub)}</div>'

        home = ''.join(tile(ico, t, f"go('market-{k}')") for k, (ico, t) in definitions.items())
        home += tile('🎟️', 'Coupons', "go('coupons')") + tile('📋', 'Historique réel', "go('history')")

        pages = [f'<section id="home"><div class="sub">Matchs du {date}</div><div class="grid">{home}</div></section>']
        for k, (ico, t) in definitions.items():
            lawmenu = tile('🎯', 'Loi de Poisson', f"go('{k}-p')") + tile('📊', 'Dixon-Coles', f"go('{k}-d')")
            pages.append(f'<section id="market-{k}" class="hide">{header(t,"Choisissez une loi","home")}<div class="grid">{lawmenu}</div></section>')
            for law, index, label in lois:
                ordered = sorted(data, key=lambda x: choix(x[index], k)[1], reverse=True)[: 5 if k == 'exact' else 6]
                items = []
                for row in ordered:
                    result = row[index]
                    nom, prob, _ = choix(result, k)
                    if k == 'exact':
                        content = f"<div class='pills'><span class='gold'>{result['score']}</span><span class='green'>{prob*100:.1f}%</span></div>"
                    else:
                        content = f"<div class='marche'>{esc(nom)}<div class='pills'><span class='green'>{prob*100:.1f}%</span></div></div>"
                    items.append((row[0], content))
                pages.append(f'<section id="{k}-{law}" class="hide">{header(t,label,"market-"+k)}{cartes(items)}</section>')
        tickets = generer_coupons(data, date)
        archive = sauver_coupons(tickets, date)
        tickets = archive.get(date, tickets)
        diagnostic = (
            f"<div class='card'>Matchs du programme : {len(ms)}<br>"
            f"Matchs analysés : {len(data)}<br>"
            f"Matchs sans modèle : {len(ms)-len(data)}<br>"
            f"Coupons : {len(tickets)}/3<br>"
            f"Matchs sélectionnés : {sum(map(len,tickets))}/15</div>"
        )
        pages.append(
            f'<section id="coupons" class="hide">{header("Coupons","5 matchs par coupon • classement indicatif, aucun gain garanti","home")}'
            f'{diagnostic}{coupon_html(tickets)}</section>'
        )
        history_laws = (tile('🎯', 'Loi de Poisson', "go('hist-p')") + tile('📊', 'Dixon-Coles', "go('hist-d')")
                        + tile('🎟️', 'Historique des coupons', "go('hist-coupons')"))
        pages.append(f'<section id="history" class="hide">{header("Historique réel","Choisissez une loi","home")}<div class="grid">{history_laws}</div></section>')
        for law, index, label in lois:
            menus = ''.join(tile(ico, t, f"go('hist-{law}-{k}')") for k, (ico, t) in definitions.items())
            pages.append(f'<section id="hist-{law}" class="hide">{header(label,"Choisissez un marché","history")}<div class="grid">{menus}</div></section>')
            for k, (ico, t) in definitions.items():
                pages.append(f'<section id="hist-{law}-{k}" class="hide">{header(t,label+" • matchs terminés aujourd’hui • estimations recalculées","hist-"+law)}'
                             f'{historique_marche(k, law == "d", hist_ligues)}</section>')
        pages.append(f'<section id="admin" class="hide">{header("Administration","Réglages de cette application locale","home")}{ADMIN_HTML}</section>')
        pages.append(
            f'<section id="hist-coupons" class="hide">{header("Historique des coupons","Coupons enregistrés et résultats disponibles","history")}'
            f'{coupon_historique(archive,hist_ligues)}</section>'
        )

        liens = DEFAULT_LINKS
        drawer = (
            "<div id='drawer-backdrop' class='drawer-backdrop hide' onclick='toggleDrawer()'></div>"
            "<nav id='drawer' class='drawer hide'>"
            f"<a href='{esc(liens['channel_url'])}' target='_blank'>📢 Chaîne WhatsApp</a>"
            f"<a href='{esc(liens['group_url'])}' target='_blank'>👥 Groupe Telegram</a>"
            f"<a href='{esc(liens['social_url'])}' target='_blank'>🌐 Nous suivre</a></nav>"
        )
        corps = "<button id='menu' onclick='toggleDrawer()'>|||</button><img id='brand-logo' style='display:none;width:72px;height:72px;object-fit:cover;border-radius:50%;margin:0 auto'><h1 id='brand-title'>Correct Score Stats</h1><button id='admin-lock' onclick='secretAdmin()' aria-label='Accès discret'>🔒</button>" + drawer + ''.join(pages)
    except Exception as e:
        corps = f"<h2>Erreur de chargement</h2><p>{esc(e)}</p><p>Vérifiez la connexion Internet puis actualisez.</p>"

    return (
        "<!doctype html><html lang='fr'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>Correct Score Stats</title><style>{CSS}</style></head>"
        f"<body><main>{corps}</main><script>{JS}</script></body></html>"
    )


class Serveur(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.split('?')[0] != '/':
            self.send_error(404)
            return
        contenu = page_html().encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(contenu)))
        self.end_headers()
        self.wfile.write(contenu)

    def log_message(self, *args):
        pass


def main():
    serveur = HTTPServer(('127.0.0.1', 8000), Serveur)
    adresse = 'http://127.0.0.1:8000'
    print('Robot lancé :', adresse, '(Ctrl+C pour arrêter)')
    threading.Timer(1, webbrowser.open, args=(adresse,)).start()
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        serveur.server_close()


if __name__ == '__main__':
    main()
