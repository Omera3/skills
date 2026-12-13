#!/usr/bin/env python3
"""collecte.py : va chercher des images, logos et extraits vidéo pour illustrer
une vidéo, et garde la trace de chaque source (auteur, licence, lien, date).

Tout ce qui est téléchargé est inscrit dans <dossier>/sources.json, puis
`credits` en tire SOURCES.md (pour l'équipe) et credits.txt (carte de fin).

Sous-commandes :
  images   "requête"           images libres (Wikimedia Commons, Openverse, Pexels)
  logo     "Marque"            logo officiel (Wikidata P154, sinon Commons)
  extrait  URL --debut --fin   extrait vidéo (YouTube et autres, via yt-dlp + ffmpeg)
  fichier  URL                 un fichier précis dont on connaît la source
  detourer FICHIER             détourage (rembg), la source suit l'image
  credits                      écrit SOURCES.md et credits.txt
  liste                        affiche ce qui a été collecté

Dépendances : Python 3.9+, ffmpeg. Optionnel : yt-dlp (extraits), rembg (détourage),
PEXELS_API_KEY (Pexels). Aucune autre bibliothèque.
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "collecte-medias/1.0 (outil de veille et de montage; https://github.com/Omera3/skills)"
TIMEOUT = 30


# ---------------------------------------------------------------- utilitaires
def _open(url, headers=None, essais=4):
    """GET avec reprise sur 429/503 (Wikimedia limite les rafales)."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    for n in range(essais):
        try:
            return urllib.request.urlopen(req, timeout=TIMEOUT)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or n == essais - 1:
                raise
            attente = int(e.headers.get("Retry-After") or 0) or 3 * (n + 1)
            print(f"  … {e.code}, nouvel essai dans {attente} s", file=sys.stderr)
            time.sleep(min(attente, 30))


def http_json(url, headers=None):
    with _open(url, headers) as r:
        return json.loads(r.read().decode("utf-8"))


def http_file(url, dest, headers=None):
    with _open(url, headers) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)
    return dest


def slug(text, n=50):
    t = re.sub(r"[^\w\-]+", "-", text.lower(), flags=re.UNICODE).strip("-")
    return (t or "media")[:n]


def strip_html(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def ext_from(url, default=".jpg"):
    e = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
    return e if e and len(e) <= 5 else default


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


class Manifeste:
    def __init__(self, dossier):
        self.dossier = dossier
        os.makedirs(dossier, exist_ok=True)
        self.path = os.path.join(dossier, "sources.json")
        self.items = json.load(open(self.path)) if os.path.exists(self.path) else []

    def save(self):
        with open(self.path, "w") as f:
            json.dump(self.items, f, ensure_ascii=False, indent=2)

    def unique(self, base, ext):
        name, i = f"{base}{ext}", 2
        while os.path.exists(os.path.join(self.dossier, name)):
            name, i = f"{base}-{i}{ext}", i + 1
        return name

    def ajoute(self, **kw):
        kw.setdefault("collecte_le", now())
        self.items.append(kw)
        self.save()
        print(f"  + {kw['fichier']}  [{kw.get('licence') or 'licence inconnue'}]  {kw.get('page_source', '')}")


# ---------------------------------------------------------------- sources d'images
def _thumb_upload(url, w):
    """Même vignette servie par upload.wikimedia.org (si thumb.wikimedia.org est bloqué)."""
    if not url or "/commons/" not in url:
        return None
    nom = url.rsplit("/", 1)[1]
    return url.replace("/commons/", "/commons/thumb/", 1) + f"/{w}px-{nom}"


def commons_search(q, n, svg=False):
    """Recherche dans Wikimedia Commons (espace Fichier)."""
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": q + (" filetype:drawing" if svg else " filetype:bitmap"),
        "gsrnamespace": 6, "gsrlimit": n, "prop": "imageinfo",
        "iiprop": "url|extmetadata|mime|size", "iiurlwidth": 1280,
    }
    data = http_json("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params))
    pages = sorted((data.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
    out = []
    for p in pages:
        ii = (p.get("imageinfo") or [{}])[0]
        md = ii.get("extmetadata", {})
        out.append({
            "source": "Wikimedia Commons",
            "titre": p["title"].replace("File:", ""),
            "url": ii.get("url") if svg or ii.get("mime") == "image/svg+xml" else (ii.get("thumburl") or ii.get("url")),
            "url_original": ii.get("url"),
            "url_thumb_upload": _thumb_upload(ii.get("url"), 1280) if ii.get("width", 0) > 1280 else None,
            "page_source": ii.get("descriptionurl"),
            "auteur": strip_html(md.get("Artist", {}).get("value")),
            "licence": md.get("LicenseShortName", {}).get("value", ""),
            "licence_url": md.get("LicenseUrl", {}).get("value", ""),
            "attribution_requise": md.get("AttributionRequired", {}).get("value", "") == "true",
            "taille": f"{ii.get('width')}x{ii.get('height')}",
        })
    return out


def openverse_search(q, n, licence=None):
    params = {"q": q, "page_size": n}
    if licence:
        params["license"] = licence
    data = http_json("https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(params))
    out = []
    for r in data.get("results", []):
        lic = (r.get("license") or "").upper()
        if lic not in ("CC0", "PDM"):
            lic = f"CC {lic} {r.get('license_version') or ''}".strip()
        out.append({
            "source": f"Openverse ({r.get('provider')})",
            "titre": r.get("title") or "",
            "url": r.get("url"),
            "page_source": r.get("foreign_landing_url"),
            "auteur": r.get("creator") or "",
            "licence": lic,
            "licence_url": r.get("license_url") or "",
            "attribution_requise": r.get("license") not in ("cc0", "pdm"),
            "credit_propose": r.get("attribution"),
            "taille": f"{r.get('width')}x{r.get('height')}",
        })
    return out


def pexels_search(q, n):
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        raise RuntimeError("PEXELS_API_KEY absente : clé gratuite sur https://www.pexels.com/api/")
    data = http_json("https://api.pexels.com/v1/search?" + urllib.parse.urlencode({"query": q, "per_page": n}),
                     headers={"Authorization": key})
    return [{
        "source": "Pexels",
        "titre": p.get("alt") or "",
        "url": p["src"]["large2x"],
        "page_source": p.get("url"),
        "auteur": p.get("photographer"),
        "auteur_url": p.get("photographer_url"),
        "licence": "Licence Pexels",
        "licence_url": "https://www.pexels.com/license/",
        "attribution_requise": False,
        "taille": f"{p.get('width')}x{p.get('height')}",
    } for p in data.get("photos", [])]


SOURCES = {"commons": commons_search, "openverse": openverse_search, "pexels": pexels_search}


def cmd_images(a):
    m = Manifeste(a.dossier)
    sources = a.source.split(",")
    for s in sources:
        try:
            res = SOURCES[s](a.requete, a.nombre)
        except (urllib.error.URLError, RuntimeError, KeyError) as e:
            print(f"! {s} : {e}", file=sys.stderr)
            continue
        print(f"{s} : {len(res)} résultat(s) pour « {a.requete} »")
        for i, r in enumerate(res):
            if not r.get("url"):
                continue
            if a.voir:
                print(f"  [{i}] {r['titre'][:70]}  {r['taille']}  {r['licence']}  {r['page_source']}")
                continue
            nom = m.unique(f"{slug(a.prefixe or a.requete)}-{s}", ext_from(r["url"]))
            try:
                essais = [u for u in (r["url"], r.get("url_thumb_upload"), r.get("url_original")) if u]
                for k, u in enumerate(dict.fromkeys(essais)):
                    try:
                        http_file(u, os.path.join(m.dossier, nom))
                        r["url"] = u
                        break
                    except urllib.error.URLError:
                        if k == len(set(essais)) - 1:
                            raise
                time.sleep(1)
            except urllib.error.URLError as e:
                print(f"! téléchargement refusé {r['url']} : {e}", file=sys.stderr)
                continue
            r.pop("url_thumb_upload", None)
            m.ajoute(fichier=nom, type="image", requete=a.requete, **r)


# ---------------------------------------------------------------- logos
def wikidata_logo(nom):
    """Cherche l'entité Wikidata, puis sa propriété P154 (image du logo)."""
    s = http_json("https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(
        {"action": "wbsearchentities", "search": nom, "language": "fr", "uselang": "fr", "format": "json", "limit": 5}))
    for ent in s.get("search", []):
        e = http_json("https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "wbgetclaims", "entity": ent["id"], "property": "P154", "format": "json"}))
        claims = e.get("claims", {}).get("P154")
        if claims:
            fichier = claims[0]["mainsnak"]["datavalue"]["value"]
            return ent, fichier
    return None, None


def commons_file_info(fichier):
    data = http_json("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "format": "json", "titles": "File:" + fichier,
        "prop": "imageinfo", "iiprop": "url|extmetadata"}))
    p = next(iter(data["query"]["pages"].values()))
    ii = p["imageinfo"][0]
    md = ii.get("extmetadata", {})
    return {
        "url": ii["url"], "page_source": ii["descriptionurl"],
        "auteur": strip_html(md.get("Artist", {}).get("value")),
        "licence": md.get("LicenseShortName", {}).get("value", ""),
        "licence_url": md.get("LicenseUrl", {}).get("value", ""),
    }


def cmd_logo(a):
    m = Manifeste(a.dossier)
    ent, fichier = None, None
    try:
        ent, fichier = wikidata_logo(a.marque)
    except urllib.error.URLError as e:
        print(f"! Wikidata injoignable ({e}), je passe par la recherche Commons", file=sys.stderr)
    if fichier:
        info = commons_file_info(fichier)
        info["titre"] = fichier
        print(f"Wikidata : {ent['label']} ({ent['id']}, {ent.get('description', '')}) → {fichier}")
    else:
        res = commons_search(f"{a.marque} logo", 5, svg=True)
        if not res:
            sys.exit(f"Aucun logo trouvé pour {a.marque}")
        info = res[0]
        print(f"Commons (premier résultat, à vérifier) : {info['titre']}")
    nom = m.unique(f"logo-{slug(a.marque)}", ext_from(info["url"], ".svg"))
    http_file(info["url"], os.path.join(m.dossier, nom))
    png = None
    if nom.endswith(".svg") and a.png and shutil.which("rsvg-convert"):
        png = nom[:-4] + ".png"
        subprocess.run(["rsvg-convert", "-w", str(a.png), "-o", os.path.join(m.dossier, png),
                        os.path.join(m.dossier, nom)], check=False)
    champs = {k: v for k, v in info.items() if k in ("url", "page_source", "auteur", "licence", "licence_url")}
    m.ajoute(fichier=nom, type="logo", marque=a.marque, titre=info.get("titre"),
             source="Wikidata + Wikimedia Commons" if ent else "Wikimedia Commons",
             wikidata=ent["id"] if ent else None, png=png,
             avertissement="Marque déposée : usage d'illustration éditoriale, ne pas déformer ni recolorer, "
                           "ne pas suggérer un partenariat.", **champs)


# ---------------------------------------------------------------- extraits vidéo
def ts(x):
    """'1:05' ou '65' ou '00:01:05.5' → secondes."""
    parts = [float(p) for p in str(x).split(":")]
    s = 0.0
    for p in parts:
        s = s * 60 + p
    return s


def cmd_extrait(a):
    if not shutil.which("yt-dlp"):
        sys.exit("yt-dlp manquant : pip install yt-dlp")
    m = Manifeste(a.dossier)
    d, f = ts(a.debut), ts(a.fin)
    if f <= d:
        sys.exit("--fin doit être après --debut")
    if f - d > a.max:
        sys.exit(f"Extrait de {f - d:.0f} s : au-delà de {a.max} s. Un extrait court et cité reste défendable, "
                 "un long passage non. Raccourcis ou passe --max.")
    extra = ["--cookies-from-browser", a.cookies_navigateur] if a.cookies_navigateur else []
    meta = json.loads(subprocess.run(["yt-dlp", "-J", "--no-playlist", *extra, a.url],
                                     capture_output=True, text=True, check=True).stdout)
    base = m.unique(f"extrait-{slug(a.nom or meta.get('title', 'video'), 40)}", ".mp4")
    out = os.path.join(m.dossier, base)
    fmt = f"bv*[height<={a.hauteur}]+ba/b[height<={a.hauteur}]/b"
    subprocess.run(["yt-dlp", "--no-playlist", *extra, "-f", fmt, "--merge-output-format", "mp4",
                    "--download-sections", f"*{d}-{f}", "--force-keyframes-at-cuts",
                    "-o", out, a.url], check=True)
    if a.muet:
        tmp = out + ".tmp.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", out, "-an", "-c:v", "copy", tmp], check=True)
        os.replace(tmp, out)
    yt = meta.get("extractor_key") == "Youtube"
    lic = meta.get("license") or ("Licence YouTube standard (tous droits réservés)" if yt
                                  else "Licence non indiquée (tous droits réservés par défaut)")
    m.ajoute(
        fichier=base, type="extrait", source=meta.get("extractor_key"), titre=meta.get("title"),
        auteur=meta.get("uploader") or meta.get("channel"), auteur_url=meta.get("channel_url") or meta.get("uploader_url"),
        page_source=meta.get("webpage_url") + (f"&t={int(d)}s" if "youtube" in (meta.get("webpage_url") or "") else ""),
        date_publication=meta.get("upload_date"), debut=a.debut, fin=a.fin, duree_s=round(f - d, 1),
        licence=lic, attribution_requise=True,
        avertissement=None if "Creative Commons" in lic else
        "Extrait protégé : usage court, cité, commenté (critique, analyse, actualité). Pas de pub payante, "
        "pas de réutilisation hors de ce contexte. Le titulaire peut faire retirer la vidéo.")


# ---------------------------------------------------------------- fichier quelconque
def cmd_fichier(a):
    m = Manifeste(a.dossier)
    nom = m.unique(slug(a.nom or os.path.basename(urllib.parse.urlparse(a.url).path).rsplit(".", 1)[0]),
                   ext_from(a.url))
    http_file(a.url, os.path.join(m.dossier, nom))
    m.ajoute(fichier=nom, type=a.type, titre=a.titre or nom, source=urllib.parse.urlparse(a.page or a.url).netloc,
             page_source=a.page or a.url, url=a.url, auteur=a.auteur or "", licence=a.licence or "",
             attribution_requise=True)


# ---------------------------------------------------------------- détourage
def cmd_detourer(a):
    m = Manifeste(os.path.dirname(os.path.abspath(a.fichier)))
    try:
        from rembg import remove, new_session
    except ImportError:
        sys.exit("rembg manquant : pip install rembg onnxruntime")
    src = open(a.fichier, "rb").read()
    out_bytes = remove(src, session=new_session(a.modele))
    base = os.path.splitext(os.path.basename(a.fichier))[0] + "-detoure.png"
    open(os.path.join(m.dossier, base), "wb").write(out_bytes)
    parent = next((i for i in m.items if i["fichier"] == os.path.basename(a.fichier)), None)
    if parent is None:
        print("! image absente de sources.json : sa source reste à renseigner", file=sys.stderr)
        parent = {"type": "image", "licence": "", "avertissement": "Source inconnue : à renseigner avant publication."}
    m.ajoute(**{**{k: v for k, v in parent.items() if k not in ("fichier", "collecte_le", "url")},
                "fichier": base, "derive_de": os.path.basename(a.fichier), "modification": f"détourage ({a.modele})"})


# ---------------------------------------------------------------- crédits
def ligne_credit(i):
    t = i.get("titre") or i["fichier"]
    if i.get("type") == "extrait":
        return f"« {t} », {i.get('auteur') or urllib.parse.urlparse(i.get('page_source') or '').netloc} ({i.get('source')}), extrait {i.get('debut')}–{i.get('fin')}"
    if i.get("type") == "logo":
        return f"Logo {i.get('marque')} : marque de son propriétaire (via Wikimedia Commons)"
    if i.get("credit_propose"):
        return i["credit_propose"]
    auteur = i.get("auteur") or "auteur inconnu"
    return f"{t}, {auteur}, {i.get('licence') or 'licence à vérifier'} ({i.get('source')})"


def cmd_credits(a):
    m = Manifeste(a.dossier)
    garde = [i for i in m.items if not a.fichiers or i["fichier"] in a.fichiers]
    md = ["# Sources des médias", "", f"Dossier : `{m.dossier}`, mis à jour le {now()}.", "",
          "| Fichier | Type | Auteur | Licence | Source | Note |", "|---|---|---|---|---|---|"]
    for i in garde:
        note = (i.get("avertissement") or "") + (f" Dérivé de {i['derive_de']}." if i.get("derive_de") else "")
        md.append(f"| {i['fichier']} | {i.get('type', '?')} | {i.get('auteur') or '?'} | "
                  f"[{i.get('licence') or '?'}]({i.get('licence_url') or ''}) | "
                  f"[lien]({i.get('page_source') or i.get('url')}) | {note.strip()} |")
    a_verifier = [i["fichier"] for i in garde if not i.get("licence")]
    if a_verifier:
        md += ["", "**Licence à vérifier avant publication :** " + ", ".join(a_verifier)]
    open(os.path.join(m.dossier, "SOURCES.md"), "w").write("\n".join(md) + "\n")
    vus, lignes = set(), []
    for i in garde:
        if i.get("derive_de"):
            continue
        l = ligne_credit(i)
        if l not in vus:
            vus.add(l)
            lignes.append(l)
    open(os.path.join(m.dossier, "credits.txt"), "w").write("Sources\n" + "\n".join(lignes) + "\n")
    print(f"SOURCES.md et credits.txt écrits ({len(garde)} médias).")


def cmd_liste(a):
    for i in Manifeste(a.dossier).items:
        print(f"{i.get('type', '?'):8} {i['fichier']:45} {i.get('licence') or '?':28} {i.get('page_source') or ''}")


# ---------------------------------------------------------------- CLI
def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-d", "--dossier", default="medias", help="dossier de collecte (défaut : ./medias)")
    sp = p.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("images", help="images libres")
    s.add_argument("requete")
    s.add_argument("-n", "--nombre", type=int, default=4)
    s.add_argument("-s", "--source", default="commons", help="commons,openverse,pexels (plusieurs séparées par ,)")
    s.add_argument("--prefixe", help="préfixe des noms de fichiers")
    s.add_argument("--voir", action="store_true", help="lister sans télécharger")
    s.set_defaults(f=cmd_images)

    s = sp.add_parser("logo", help="logo officiel d'une marque")
    s.add_argument("marque")
    s.add_argument("--png", type=int, default=1600, help="largeur du PNG tiré du SVG (0 = pas de PNG)")
    s.set_defaults(f=cmd_logo)

    s = sp.add_parser("extrait", help="extrait vidéo YouTube (ou autre site lu par yt-dlp)")
    s.add_argument("url")
    s.add_argument("--debut", required=True)
    s.add_argument("--fin", required=True)
    s.add_argument("--nom")
    s.add_argument("--hauteur", type=int, default=1080)
    s.add_argument("--muet", action="store_true", help="retirer le son")
    s.add_argument("--cookies-navigateur", help="chrome, firefox… (si YouTube demande une connexion)")
    s.add_argument("--max", type=float, default=15, help="durée max en secondes (défaut 15)")
    s.set_defaults(f=cmd_extrait)

    s = sp.add_parser("fichier", help="un fichier précis dont on connaît la source")
    s.add_argument("url")
    s.add_argument("--page", help="page où le fichier est présenté")
    s.add_argument("--auteur")
    s.add_argument("--licence")
    s.add_argument("--titre")
    s.add_argument("--nom")
    s.add_argument("--type", default="image")
    s.set_defaults(f=cmd_fichier)

    s = sp.add_parser("detourer", help="détourer une image (rembg)")
    s.add_argument("fichier")
    s.add_argument("--modele", default="isnet-general-use", help="u2net, isnet-general-use, birefnet-general…")
    s.set_defaults(f=cmd_detourer)

    s = sp.add_parser("credits", help="écrire SOURCES.md et credits.txt")
    s.add_argument("fichiers", nargs="*", help="limiter aux fichiers utilisés dans le montage")
    s.set_defaults(f=cmd_credits)

    s = sp.add_parser("liste")
    s.set_defaults(f=cmd_liste)

    a = p.parse_args()
    try:
        a.f(a)
    except subprocess.CalledProcessError as e:
        sys.exit(f"! {e.cmd[0]} a échoué (code {e.returncode}). Pour YouTube depuis un serveur cloud : "
                 "le domaine *.googlevideo.com doit être autorisé, et YouTube peut demander une connexion "
                 "(--cookies-navigateur chrome sur un ordinateur).")
    except urllib.error.URLError as e:
        sys.exit(f"! réseau : {e}")


if __name__ == "__main__":
    main()
