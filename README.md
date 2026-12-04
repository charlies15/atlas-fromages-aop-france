# Atlas des 47 fromages AOP de France

Projet universitaire de Master 2 — automatisation cartographique avec Python et PyQGIS, développé sous PyCharm avec QGIS 3.38.3 Grenoble.

## Objectif

Automatiser la chaîne de production d'un atlas des fromages AOP : chargement des données, jointure attributaire 1:N par code INSEE, reprojection en Lambert-93 (EPSG:2154), dissolution par appellation, symbologie, étiquetage, cadrage dynamique, fond OpenStreetMap, notices Wikipédia, photographies et export PDF A4 paysage.

## Résultats attendus avec les données du projet

- 34 888 communes dans le GeoJSON source.
- 12 318 communes concernées.
- 17 801 associations commune–appellation.
- 47 périmètres et fiches PDF.

## Installation et utilisation

1. Installer QGIS 3.38.3 et configurer PyCharm avec le Python fourni par QGIS (PyQGIS, Qt, GDAL/OGR et Processing).
2. Télécharger ou cloner ce dépôt.
3. Vérifier la variable `INSTALLATION_QGIS` dans `test_qgis.py` et l'adapter à votre installation. La variable `RACINE` désigne le dossier du script.
4. Préparer les données selon l'arborescence suivante :

```text
atlas-fromages-aop-france/
├── test_qgis.py
├── data/
│   ├── communes-france.geojson
│   ├── fromage_tableau_AOP.xlsx
│   ├── Departement2025.shp
│   ├── Departement2025.shx
│   ├── Departement2025.dbf
│   ├── Departement2025.prj
│   └── fromage_photo/
│       └── fromages_AOP_47/
│           └── [images des 47 appellations]
├── projet/   (créé automatiquement)
└── export/   (créé automatiquement)
```

La feuille Excel doit s'appeler `JOINTURE_AOP` et contenir les champs `Code_commune`, `Fromage_AOP` et `IDA`. Les champs du GeoJSON sont `com_code`, `dep_code`, `dep_name` ; le Shapefile départemental doit contenir `LbDepartem`. Un fichier .cpg est recommandé. Les photos sont associées par nom exact ou par un INVENTAIRE.csv (colonnes nom_exact_couche et fichier_image ; provenance facultative). Les données préparées et les images ne sont pas distribuées dans ce dépôt. Les effectifs attendus sont contrôlés par le script : des versions différentes des données peuvent nécessiter une adaptation.

5. Exécuter `test_qgis.py` avec le Python de QGIS. Une connexion Internet est nécessaire au chargement du fond OSM et aux nouvelles requêtes Wikipédia.
6. Pour tester une seule fiche, définir `FROMAGE_TEST = "Beaufort"`. Le paramètre `REPRISE_EXPORTS = True` conserve les PDF dont la structure paraît valide ; il ne vérifie pas si les données ont changé.

## Livrables

- Projet QGIS .qgz.
- GeoPackage et Shapefiles des associations et des périmètres.
- Fiches PDF individuelles.
- CSV de contrôle des exports et des notices Wikipédia.

## Sources et outils

- [Aires géographiques des AOC/AOP](https://www.data.gouv.fr/datasets/aires-geographiques-des-aoc-aop)
- [Communes de France](https://www.data.gouv.fr/datasets/communes-france-1)
- [Départements administratifs au 1er janvier 2025](https://www.data.gouv.fr/datasets/departements-administratifs-au-1er-janvier-2025)
- [Académie de Versailles — ressource documentaire](https://www.hotellerie-restauration.ac-versailles.fr/spip.php?article2657)
- [INAO — recherche de produits](https://www.inao.gouv.fr/rechercher-un-produit?search_api_fulltext=&f%5B%5D=&f%5B%5D=&field_communes_texte=&f%5B%5D=filieres_categories_produits%3A39086)
- [DataXForge — Fuzzy Join](https://dataxforge.com/tools/fuzzy-join/)
- [OpenStreetMap](https://www.openstreetmap.org/copyright)
- [Wikipédia francophone](https://fr.wikipedia.org/)
- [Cours de Georges Hinot — QGIS et Python](https://hg-map.fr/tutos/73-qgis-et-python)

## Limites

Les périmètres sont représentés à l'échelle communale et ne constituent pas une délimitation réglementaire exacte. Respecter les licences et attributions des données, des photographies, des extraits Wikipédia et les conditions d'utilisation des tuiles OSM. Aucun droit de réutilisation du code n'est accordé par une licence explicite à ce stade. Le script publié n'a pas été réexécuté dans l'environnement QGIS lors de sa publication.
