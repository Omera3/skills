---
name: collecte-medias
description: Aller chercher images libres, logos officiels et extraits vidéo (YouTube) pour illustrer une vidéo, les détourer, et garder chaque source (auteur, licence, lien) jusqu'à la carte de crédits.
---

# Collecte de médias sourcés

Un seul script, `scripts/collecte.py` (Python standard, sans bibliothèque à installer pour les images),
remplit un dossier de médias et tient à jour `sources.json`. Rien n'entre dans le dossier sans sa source.

## Quand l'utiliser

- Une vidéo ou un visuel a besoin de vraies images : photo d'un lieu, logo d'une marque, plan d'archive,
  extrait d'une interview ou d'une pub YouTube commentée.
- Ne jamais redessiner un logo de marque : le prendre ici (`logo`), au fichier officiel.

## Installation

```bash
pip install yt-dlp rembg onnxruntime   # yt-dlp pour les extraits, rembg pour le détourage
# ffmpeg doit être présent. Pexels : export PEXELS_API_KEY=... (clé gratuite)
```

## Commandes

```bash
C=scripts/collecte.py ; D=medias/ma-video       # un dossier par vidéo

python3 $C -d $D images "marché Dantokpa Cotonou" -n 4               # Wikimedia Commons (défaut)
python3 $C -d $D images "african city night" -s openverse,pexels -n 3
python3 $C -d $D images "Ganvié" --voir                               # lister sans télécharger

python3 $C -d $D logo "MTN Group"           # Wikidata (propriété P154), sinon recherche Commons → SVG + PNG

python3 $C -d $D extrait "https://www.youtube.com/watch?v=XXXX" --debut 1:12 --fin 1:19 --nom interview-ceo
python3 $C -d $D extrait URL --debut 0:30 --fin 0:36 --muet --hauteur 720

python3 $C -d $D fichier URL --page PAGE --auteur "Nom" --licence "CC BY 4.0"   # cas particulier, source connue

python3 $C -d $D detourer $D/logo-xyz.png   # PNG transparent, garde la source du parent

python3 $C -d $D credits                    # SOURCES.md (tableau) + credits.txt (carte de fin)
python3 $C -d $D credits extrait-a.mp4 photo-b.jpg   # seulement les médias gardés au montage
python3 $C -d $D liste
```

## Ce que garde `sources.json`

Pour chaque fichier : type, titre, auteur, licence et son lien, page source, URL téléchargée, date de
collecte, et pour un extrait la chaîne, la date de publication, le début, la fin et un lien horodaté.
Un fichier détouré pointe vers son original (`derive_de`).

## Règles

1. **Toujours finir par `credits`** et mettre `credits.txt` en carte de fin ou en description du post.
   Une licence vide est listée « à vérifier avant publication » dans SOURCES.md : ne pas publier en l'état.
2. **Images** : préférer CC0, domaine public, Pexels. CC BY et CC BY-SA demandent le crédit ;
   CC BY-SA impose aussi de partager le visuel dérivé sous la même licence. Éviter les « NC » pour un usage commercial.
3. **Logos** : marques déposées. Usage d'illustration (on parle de la marque), sans les déformer,
   recolorer, ni laisser croire à un partenariat. Vérifier que le fichier est le logo actuel (`--voir` sur Commons).
4. **Extraits YouTube** : protégés par défaut. Le script refuse au-delà de 15 s (`--max` pour changer).
   Un extrait court, cité et commenté (analyse, critique, décryptage) est la pratique la plus défendable ;
   ce n'est pas une garantie : le titulaire peut faire retirer la vidéo. Jamais en publicité payante.
   Préférer les vidéos sous licence Creative Commons (le script le détecte) ou demander l'accord de la chaîne.
5. **Pas de crédits payants** (Magnific/Freepik, Higgsfield…) sans accord de la personne.
6. Un dossier de collecte par vidéo, à côté de ses sources de montage.

## Réseau

Hôtes nécessaires : `commons.wikimedia.org`, `upload.wikimedia.org` (et `thumb.wikimedia.org` pour les
vignettes), `www.wikidata.org` (logos), `api.openverse.org`, `api.pexels.com` + `images.pexels.com`,
et pour YouTube : `www.youtube.com`, `*.googlevideo.com`, `i.ytimg.com`.
Wikimedia limite les rafales (erreur 429) : le script attend et réessaie, mais espacer les grosses collectes.
YouTube bloque souvent les serveurs cloud (« sign in to confirm you're not a bot ») : dans ce cas, lancer
l'extrait depuis l'ordinateur de la personne (`--cookies-navigateur chrome`) ou lui demander le fichier.
