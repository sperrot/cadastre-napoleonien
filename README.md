# Cadastre napoléonien — annuaire cartographique

Visualiseur web léger pour retrouver, par commune, les plans du **cadastre
napoléonien** numérisés par les archives départementales (tableaux
d'assemblage, sections, feuilles).

> **État : V0.x — annuaire cartographique et géoréférencement.**
> Carte, recherche de commune, liens vers les plans d'archives, calque des plans
> calés (à la main dans Allmaps ou automatiquement). Aucune image hébergée.

## Principe : le plus léger possible

| Composant | Choix | 
|-----------|-------|
| Front | Statique (MapLibre GL JS, CDN) | 
| Fond de carte | OSM raster (sans clé) |
| Communes (recherche + contours) | [geo.api.gouv.fr](https://geo.api.gouv.fr) côté client | 
| Liens d'archives | table `document` dans Supabase |
| Images des plans | **restent chez les archives** (lien sortant) | 

L'app n'héberge donc **aucune image** : elle indexe et cartographie des liens.


## Arborescence

```
.
├── web/
│   ├── index.html          # page unique
│   ├── style.css
│   ├── app.js              # carte + recherche + lecture Supabase
│   ├── config.example.js   # modèle de config (à copier)
│   ├── config.js           # config publiée (clé anon publique, lecture seule)
│   └── annotations/        # plans calés, lus par le calque (collection.json)
├── harvest/                # moisson des portails d'archives -> Supabase
├── georef_auto/            # calage automatique des tableaux d'assemblage
├── proxy/iiif-allmaps/     # worker Cloudflare JPEG -> IIIF
├── tests/                  # tests hors réseau
├── to_do/                  # notes par département, licences
└── supabase/
    ├── schema.sql          # tables commune + document, RLS lecture publique
    └── seed.sql            # données de démo (à remplacer)
```

## Utilisation

- **Rechercher** une commune par son nom (autocomplete).
- **Cliquer** sur la carte : sélectionne la commune sous le pointeur.
- Le panneau liste les plans disponibles, groupés en *tableau d'assemblage →
  sections → feuilles*, chaque entrée ouvrant le viewer de l'archive.

## État des lieux national

Inventaire par département (95, métropole hors Paris) de l'avancement
numérisation / géoréférencement / vectorisation et de la mise à disposition :
voir [`ETAT_DES_LIEUX.md`](ETAT_DES_LIEUX.md) (données :
[`etat_des_lieux_departements.csv`](etat_des_lieux_departements.csv)).

## Tests

Hors réseau : calage automatique sur un plan synthétique, cohérence du calque publié
(emprises, identifiants, aucun fonds sans autorisation), moisson. Lancés aussi par GitHub
Actions sur chaque PR.

```bash
pip install -r tests/requirements.txt
python -m unittest discover -s tests -v
```

## Feuille de route

- **V0.0** ✅ Annuaire cartographique (lecture).
- **V0.3** ✅ Géoréférencement réel via [Allmaps](https://allmaps.org) (annotations
  JSON, rendu déformé côté navigateur, sans serveur de tuiles) + sections au
  zoom fort. Département Seine Saint Denis disponible (Rechercher Sevran,  Aulnay , Drancy, Villepinte ...)
- **V1** Workflow de validation, couverture multi-départements, exports.
- Géoréférencement automatique : contour communal du cadastre actuel posé sur les
  traits du tableau d'assemblage (MaRE non retenu) : Jura 135, Doubs 609, Ain 520
  tableaux → [`georef_auto/`](georef_auto/README.md).
