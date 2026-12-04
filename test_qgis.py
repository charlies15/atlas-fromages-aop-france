"""Atlas des 47 fromages AOP. Exécuter avec le Python de QGIS 3.38.3 dans PyCharm.

Cours de Georges Hinot : https://hg-map.fr/tutos/73-qgis-et-python
"""
# THÈME 1 — Configuration de l'environnement

import ast
import csv
import hashlib
import json
import math
import os
import re
import sys
import textwrap
import traceback
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlencode, urlsplit

RACINE = Path(__file__).resolve().parent
INSTALLATION_QGIS = Path(r"C:\Program Files\QGIS 3.38.3")

FROMAGE_TEST = None          # Exemple : "Beaufort"
NOMBRE_CARTES_TEST = None    # Exemple : 3 pour les trois premières de la sélection
INDEX_PREMIER_FROMAGE = 1    # Numéro dans l'ordre alphabétique, à partir de 1
REPRISE_EXPORTS = False      # True pour conserver les PDF terminés
NB_COMMUNES, NB_ASSOCIATIONS, NB_AOP = 34_888, 17_801, 47
ECHELLE_CIBLE, MARGE_AOP = 200_000, 1.18
DPI_CARTE, DPI_PDF = 180, 200
X_CARTE, Y_CARTE, LARGEUR_CARTE, HAUTEUR_CARTE = 12, 36, 218, 135  # millimètres
X_NORD, Y_NORD, LARGEUR_NORD, HAUTEUR_NORD = LARGEUR_CARTE - 23, 7, 16, 25
URL_TUILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
API_WIKIPEDIA = "https://fr.wikipedia.org/w/api.php"
DELAI_RESEAU_MS, DELAI_RENDU_MS = 10_000, 60_000

if os.name == "nt":
    PREFIXE = INSTALLATION_QGIS / "apps" / "qgis"
    proj = INSTALLATION_QGIS / "share" / "proj"
    if not (proj / "proj.db").is_file():
        raise FileNotFoundError(f"Vérifier INSTALLATION_QGIS : {proj / 'proj.db'}")
    os.environ["QGIS_PREFIX_PATH"] = str(PREFIXE)
    os.environ["PROJ_DATA"] = os.environ["PROJ_LIB"] = str(proj)
    qt = INSTALLATION_QGIS / "apps" / "Qt5"
    os.environ.setdefault("QT_QPA_PLATFORM_PLUGIN_PATH", str(qt / "plugins" / "platforms"))
    dossiers_dll = [INSTALLATION_QGIS / "bin", PREFIXE / "bin", qt / "bin"]
    # Windows garde chaque dossier actif tant que sa poignée existe.
    poignees_dll = [os.add_dll_directory(str(d)) for d in dossiers_dll if d.is_dir()]
    os.environ["PATH"] = os.pathsep.join([*(str(d) for d in dossiers_dll), os.environ["PATH"]])
    sys.path.insert(0, str(PREFIXE / "python"))
    sys.path.insert(0, str(PREFIXE / "python" / "plugins"))
else:
    PREFIXE = Path(os.environ.get("QGIS_PREFIX_PATH", "/usr"))
    sys.path.append(str(PREFIXE / "share" / "qgis" / "python" / "plugins"))

from qgis.PyQt.QtCore import QEventLoop, QLockFile, QMetaType, QSize, Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QColor, QFont, QFontDatabase, QImage, QImageReader, QPainter
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest
from qgis.core import (
    Qgis, QgsApplication, QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem,
    QgsCoordinateTransform, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils,
    QgsFeature, QgsFeatureRequest, QgsField, QgsFillSymbol,
    QgsLayoutExporter, QgsLayoutItemLabel, QgsLayoutItemPicture, QgsLayoutItemShape,
    QgsLayoutPoint, QgsLayoutSize, QgsMapRendererSequentialJob, QgsMapSettings,
    QgsNetworkAccessManager, QgsPalLayerSettings, QgsPrintLayout, QgsProject,
    QgsRasterLayer, QgsRectangle, QgsReferencedRectangle, QgsRendererCategory,
    QgsSingleSymbolRenderer, QgsTextBufferSettings, QgsTextFormat, QgsUnitTypes,
    QgsVectorFileWriter, QgsVectorLayer, QgsVectorLayerSimpleLabeling,
)


# THÈME 2 — Chargement des données

def ouvrir_couche(source, nom, champs=()):
    couche = QgsVectorLayer(str(source), nom, "ogr")
    if not couche.isValid():
        raise ValueError(f"Couche illisible : {source}")
    absents = set(champs) - set(couche.fields().names())
    if absents:
        raise ValueError(f"{nom} : champs manquants {', '.join(sorted(absents))}")
    return couche


def charger_sources(data):
    communes = ouvrir_couche(data / "communes-france.geojson", "Communes de France",
                             ["com_code", "dep_code", "dep_name"])
    if communes.featureCount() != NB_COMMUNES or not communes.crs().isValid():
        raise ValueError(f"GeoJSON : {communes.featureCount()} communes, SCR {communes.crs().authid()}")

    for fichier in ("fromage_tableau_AOP.xlsx", "fromage_tableau_AOP(1).xlsx"):
        chemin = data / fichier
        if chemin.is_file():
            try:
                excel = ouvrir_couche(f"{chemin}|layername=JOINTURE_AOP", fichier,
                                      ["Code_commune", "Fromage_AOP", "IDA"])
                break
            except ValueError as erreur:
                print(erreur)
    else:
        raise ValueError(f"Feuille JOINTURE_AOP et ses trois champs introuvables dans {data}")

    shp = data / "Departement2025.shp"
    if not shp.exists():
        shp = data / "Departement2025(2).shp"
    for extension in (".shp", ".shx", ".dbf", ".prj"):
        if not shp.with_suffix(extension).is_file():
            raise FileNotFoundError(f"Fichier départemental manquant : {shp.with_suffix(extension)}")
    departements = ouvrir_couche(shp, "Limites départementales 2025", ["LbDepartem"])
    if not shp.with_suffix(".cpg").is_file():
        departements.setProviderEncoding("CP1252")
    if not departements.crs().isValid() or departements.geometryType() != Qgis.GeometryType.Polygon:
        raise ValueError(f"Le Shapefile départemental doit contenir des polygones avec un SCR : {shp}")
    print(f"{communes.featureCount()} communes | {excel.name()} | {departements.featureCount()} départements")
    return communes, excel, departements


# THÈME 3 — Traitements géographiques #Jointure attributaire  1:N et  Dissolution des communes par fromage

def texte(valeur): #permet de nettoyer les données
    """Le GeoJSON contient des attributs de type liste, parfois lus comme du texte.""" #Ex : ["393"] -->  393 ou supprimer des espaces
    if isinstance(valeur, (list, tuple)):
        return texte(valeur[0]) if valeur else ""
    chaine = str(valeur).strip()
    if chaine.upper() in ("", "NULL", "NONE"):
        return ""
    if chaine.startswith("[") and chaine.endswith("]"):
        try:
            liste = ast.literal_eval(chaine)
        except (ValueError, SyntaxError):
            return chaine
        if isinstance(liste, (list, tuple)):
            return texte(liste)
    return chaine


def code_insee(valeur): # outil de jointure  permet de la préparer en en prennant en compte les particularités
    code = texte(valeur).upper().removesuffix(".0")
    if re.fullmatch(r"[0-9]{1,5}", code):
        return code.zfill(5)
    if re.fullmatch(r"2[AB][0-9]{3}", code):
        return code
    raise ValueError(f"Code INSEE invalide : {valeur!r}")


def lire_associations(excel): #parcours le excel pour identifier les associations entre commune et fromage AOP et normalise le code INSEE comme ID
    associations = defaultdict(dict)
    effectifs = Counter()
    for ligne in excel.getFeatures():
        code = code_insee(ligne["Code_commune"])
        nom = texte(ligne["Fromage_AOP"])
        if not nom or nom in associations[code]:
            raise ValueError(f"Ligne {ligne.id()} : appellation vide ou en double pour {code} ({nom})")
        associations[code][nom] = texte(ligne["IDA"])
        effectifs[nom] += 1
    if sum(effectifs.values()) != NB_ASSOCIATIONS or len(effectifs) != NB_AOP:
        raise ValueError(f"Excel : {sum(effectifs.values())} associations, {len(effectifs)} AOP")
    print(f"{len(associations)} communes dans le tableau | {sum(effectifs.values())} associations")
    return associations, effectifs


#Jointure -----------
# Cette fonction réalise la jointure entre les communes françaises et les fromages AOP à partir du code INSEE. Elle crée une couche temporaire,
# reprojette les géométries en Lambert-93, puis parcourt les communes pour ne conserver que celles concernées par une appellation.
# Comme une commune peut appartenir à plusieurs AOP, le programme crée une entité pour chaque association.
#  Les entités sont insérées par lots de 500, puis un contrôle vérifie que les 17 801 associations attendues ont bien été produites.

def joindre_communes(communes, associations, projet):
    jointure = QgsVectorLayer("MultiPolygon?crs=" + projet.crs().authid(),
                              "communes_fromages_aop", "memory")
    fournisseur = jointure.dataProvider()
    champs = [("code_insee", 5), ("dep_code", 3), ("dep_nom", 80), ("fromage", 150), ("ida", 30)]
    if not fournisseur.addAttributes([QgsField(n, QMetaType.Type.QString, "", t) for n, t in champs]):
        raise RuntimeError("Création des champs de la jointure impossible")
    jointure.updateFields()
    transformation = QgsCoordinateTransform(communes.crs(), projet.crs(), projet)
    requete = QgsFeatureRequest().setSubsetOfAttributes(["com_code", "dep_code", "dep_name"], communes.fields())
    trouves = set()
    lot = []
    for commune in communes.getFeatures(requete):
        code = code_insee(commune["com_code"])
        if code not in associations:
            continue
        if code in trouves:
            raise ValueError(f"Deux géométries communales portent le code {code}")
        trouves.add(code)
        geom = commune.geometry()
        if geom.isEmpty() or geom.transform(transformation) != Qgis.GeometryOperationResult.Success:
            raise ValueError(f"Géométrie vide ou reprojection impossible pour {code}")
        if not geom.convertToMultiType():
            raise ValueError(f"Conversion en multipolygone impossible pour {code}")
        attributs = [code, texte(commune["dep_code"]), texte(commune["dep_name"])]
        for nom, ida in associations[code].items():
            entite = QgsFeature(jointure.fields())
            entite.setGeometry(geom)
            entite.setAttributes(attributs + [nom, ida])
            lot.append(entite)
        if len(lot) >= 500:
            if not fournisseur.addFeatures(lot)[0]:
                raise RuntimeError(f"Écriture de la jointure interrompue au code {code}")
            lot.clear()
    if lot and not fournisseur.addFeatures(lot)[0]:
        raise RuntimeError("Écriture du dernier lot de communes impossible")
    absents = associations.keys() - trouves
    if absents:
        raise ValueError("Codes absents du GeoJSON : " + ", ".join(sorted(absents)[:20]))
    jointure.updateExtents()
    if jointure.featureCount() != NB_ASSOCIATIONS:
        raise ValueError(f"Jointure incomplète : {jointure.featureCount()} entités")
    return jointure


# permet de Elle permet de transformer les 17 801 entités communales associées aux fromages en 47 périmètres géographiques, avec un  pour chaque AOP

def dissoudre(jointure, effectifs):
    import processing
# l'algorithme native:dissolve de PyQGIS, qui fusionne les polygones selon leur nom de fromage.
    perimetres = processing.run("native:dissolve", {
        "INPUT": jointure, "FIELD": ["fromage"], "SEPARATE_DISJOINT": False, "OUTPUT": "memory:",
    })["OUTPUT"]
    perimetres.setName("perimetres_fromages_aop")

    fournisseur = perimetres.dataProvider()
    indices = [i for i, champ in enumerate(perimetres.fields()) if champ.name() != "fromage"]
    if not fournisseur.deleteAttributes(indices) or not fournisseur.addAttributes([QgsField("nb_com", QMetaType.Type.Int)]):
        raise RuntimeError("Création des champs des périmètres impossible")
    perimetres.updateFields()
    index_compte = perimetres.fields().indexOf("nb_com")
    comptes = {}
    noms = set()
    for aire in perimetres.getFeatures():
        nom = aire["fromage"]
        if nom in noms or nom not in effectifs or aire.geometry().isEmpty():
            raise ValueError(f"Périmètre dissous incorrect : {nom}")
        noms.add(nom)
        comptes[aire.id()] = {index_compte: effectifs[nom]}
    if noms != set(effectifs) or not fournisseur.changeAttributeValues(comptes):
        raise ValueError("Dissolution incomplète ou effectifs communaux impossibles à écrire")
    return perimetres


# THÈME 4 — Création des données SIG

NOM_GPKG = "fromages_AOP.gpkg" # Les 17 801 entités issues de la jointure 1:N
NOMS_SHP = ("communes_fromages_AOP.shp", "perimetres_fromages_AOP.shp") #Les 47 périmètres obtenus après dissolution


def controler_couche(source, modele): #  assure le controle qualité export  = ouvre dans qgis et compare leurs nombres d'entités,
    # leurs champs et systeme de coordonnée et m'alerte en cas d'anomalie.
    couche = ouvrir_couche(source, modele.name(), modele.fields().names())
    if couche.featureCount() != modele.featureCount() or couche.crs() != modele.crs():
        raise ValueError(f"Effectif ou SCR incorrect après écriture : {source}")

# permet d'installer mes couches  non temporaire dans mon répertoire de travail
def publier_couches(dossier, data):
    # Les anciennes sorties sont conservées jusqu'à la vérification des trois nouvelles.
    sauvegarde = dossier / "precedentes"
    sauvegarde.mkdir()
    extensions = (".shp", ".shx", ".dbf", ".prj", ".cpg", ".qpj", ".qix", ".sbn",
                  ".sbx", ".atx", ".idm", ".ind", ".shp.xml", ".shp.aux.xml")
    fichiers = [data / NOM_GPKG]
    for nom in NOMS_SHP:
        fichiers.extend(data / (Path(nom).stem + ext) for ext in extensions)
    if any((data / (NOM_GPKG + suffixe)).exists() for suffixe in ("-wal", "-shm", "-journal")):
        raise RuntimeError(f"Fermer le GeoPackage avant de le remplacer : {data / NOM_GPKG}")
    nouveaux = [p for p in dossier.iterdir() if p.is_file()]
    installes = []
    try:
        for ancien in fichiers:
            if ancien.exists():
                ancien.replace(sauvegarde / ancien.name)
        for nouveau in nouveaux:
            cible = data / nouveau.name
            nouveau.replace(cible)
            installes.append(cible)
    except (OSError, KeyboardInterrupt):
        for cible in installes:
            cible.unlink()
        for ancien in sauvegarde.iterdir():
            ancien.replace(data / ancien.name)
        raise

# j'utilise l'algorithme native:package ainsi que la classe QgsVectorFileWriter de PyQGIS.
#  Après chaque export  je contrôle le nombre d'entités, les champs et le système de coordonnées.


def ecrire_couches(data, jointure, perimetres, projet):
    import processing

    with TemporaryDirectory(prefix="sig_aop_", dir=data) as temporaire:
        dossier = Path(temporaire)
        gpkg = dossier / NOM_GPKG
        processing.run("native:package", {
            "LAYERS": [jointure, perimetres], "OUTPUT": str(gpkg), "OVERWRITE": True,
            "SAVE_STYLES": False, "SAVE_METADATA": True,
            "SELECTED_FEATURES_ONLY": False, "EXPORT_RELATED_LAYERS": False,
        })
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "ESRI Shapefile"
        options.fileEncoding = "UTF-8"
        for couche, nom in zip((jointure, perimetres), NOMS_SHP):
            shp = dossier / nom
            resultat = QgsVectorFileWriter.writeAsVectorFormatV3(couche, str(shp), projet.transformContext(), options)
            if resultat[0] != QgsVectorFileWriter.NoError:
                raise OSError(f"{shp.name} : {resultat[1]}")
            controler_couche(shp, couche)
            controler_couche(f"{gpkg}|layername={couche.name()}", couche)
        publier_couches(dossier, data)
    return ouvrir_couche(data / NOMS_SHP[1], "47 périmètres AOP")





def produire_couches(data, communes, associations, effectifs, projet):
    # Recréer les couches SIG à partir du GeoJSON et du tableau Excel.
    # La reprise éventuelle concerne uniquement les PDF déjà exportés.
    jointure = joindre_communes(communes, associations, projet)
    aires = dissoudre(jointure, effectifs)
    return ecrire_couches(data, jointure, aires, projet)


def format_texte(taille, gras, couleur):
    police = QFont("Arial")
    police.setBold(gras)
    style = QgsTextFormat()
    style.setFont(police)
    style.setSize(taille)
    style.setColor(QColor(couleur))
    return style

# style etiqueter
def etiqueter(couche, champ, taille, couleur, epaisseur, priorite):
    style = format_texte(taille, True, couleur)
    halo = QgsTextBufferSettings()
    halo.setEnabled(True)
    halo.setSize(epaisseur)
    halo.setColor(QColor("white"))
    style.setBuffer(halo)
    reglages = QgsPalLayerSettings()
    reglages.fieldName = champ
    reglages.placement = Qgis.LabelPlacement.Horizontal
    reglages.centroidWhole = False
    if champ == "LbDepartem":
        # Seul le calcul de position du nom utilise une géométrie allégée à 0,05 mm sur la carte.
        metres_par_unite = QgsUnitTypes.fromUnitToUnitFactor(couche.crs().mapUnits(), Qgis.DistanceUnit.Meters)
        reglages.geometryGeneratorEnabled = True
        reglages.geometryGeneratorType = Qgis.GeometryType.Polygon
        reglages.geometryGenerator = f"simplify($geometry, @map_scale * {0.00005 / metres_par_unite:.16f})"
    reglages.priority = priorite
    reglages.setFormat(style)
    couche.setLabeling(QgsVectorLayerSimpleLabeling(reglages))
    couche.setLabelsEnabled(True)

#préparer automatiquement l'affichage pour les 47 AOP
def preparer_carte(projet, perimetres, departements, noms):
    categories = []
    couleurs = {} #permet de créer une couleur pour chaque fromage
    for i, nom in enumerate(sorted(noms)):
        rouge, vert, bleu, _ = QColor.fromHsv(int(i * 137.508 % 360), 175, 225).getRgb() # répartir les teintes  cercle chromatique pour les fromages (boucle de couleur
        couleurs[nom] = f"{rouge},{vert},{bleu},155" # 155 permet de faire une opacité
        symbole = QgsFillSymbol.createSimple({
            "color": couleurs[nom], "outline_color": "55,65,75,255", "outline_width": "0.20", #contour / couleur, et épaisseur
        })
        categories.append(QgsRendererCategory(nom, symbole, nom)) # Cette instruction associe le symbole au nom du fromage
    perimetres.setRenderer(QgsCategorizedSymbolRenderer("fromage", categories)) # QGIS utilise le champ attributaire fromage pour déterminer la couleur de chaque périmètre
    etiqueter(perimetres, "fromage", 11, "#112738", 1.0, 9) #appelle ta fonction etiqueter()
    contour = QgsFillSymbol.createSimple({
        "style": "no", "outline_style": "solid", "outline_color": "black", "outline_width": "0.25", # pour mes limites des  départements
    })
    departements.setRenderer(QgsSingleSymbolRenderer(contour)) #La première ligne applique le même symbole à tous les départements.
    etiqueter(departements, "LbDepartem", 9, "#212E3A", 0.8, 5)  # affiche étiquete grâce au champs  LbDepartem
    osm = QgsRasterLayer("type=xyz&url=" + URL_TUILES, "OpenStreetMap", "wms")
    if not osm.isValid():
        raise ValueError("Le fournisseur XYZ d'OpenStreetMap est indisponible")
    # QGIS place chaque nouvelle couche en haut de la légende.
    for couche in (osm, perimetres, departements):
        projet.addMapLayer(couche)
    emprise = QgsRectangle(perimetres.extent())
    emprise.scale(1.05)
    projet.viewSettings().setDefaultViewExtent(QgsReferencedRectangle(emprise, projet.crs()))
    return osm, couleurs


# THÈME 6 — Automatisation de l'atlas

def nom_pdf(nom):#permet de mettre mes noms de fromage avec la fonction (nom)
    nom = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", nom).strip().rstrip(". ") #nettoyage  et empêche les caractères interdits
    if not nom:
        raise ValueError("Nom de fichier PDF vide")
    return f"AOP_{nom}.pdf"


def choisir_fromages(noms):
    noms = sorted(noms, key=str.casefold) #classe les fromages par ordre alphabétique
    if len({nom_pdf(n).casefold() for n in noms}) != len(noms): #permet de comparer les noms sans tenir compte des majuscules et des minuscules.
        raise ValueError("Deux appellations produisent le même nom de PDF sous Windows")
    if FROMAGE_TEST is not None: #test
        if FROMAGE_TEST not in noms:
            raise ValueError(f"Appellation absente du tableau : {FROMAGE_TEST}")
        noms = [FROMAGE_TEST]
    else: # Cette partie permet de sélectionner les appellations à partir d'une position dans la liste alphabétique  INDEX_PREMIER_FROMAGE = 10 = Du 10e au 47e fromage
        if type(INDEX_PREMIER_FROMAGE) is not int or not 1 <= INDEX_PREMIER_FROMAGE <= len(noms):
            raise ValueError(f"INDEX_PREMIER_FROMAGE doit être compris entre 1 et {len(noms)}")
        noms = noms[INDEX_PREMIER_FROMAGE - 1:]
    if NOMBRE_CARTES_TEST is not None:
        if type(NOMBRE_CARTES_TEST) is not int or NOMBRE_CARTES_TEST < 1:
            raise ValueError("NOMBRE_CARTES_TEST doit être un entier positif ou None")
        noms = noms[:NOMBRE_CARTES_TEST]
    return noms


def associer_photos(noms, dossier):
    inventaire = {}
    for chemin in (dossier / "INVENTAIRE.csv", dossier.parent / "INVENTAIRE.csv"): #permet de rechercher les photo dans le dossier photo  ou parent
        if chemin.is_file():
            with chemin.open(encoding="utf-8-sig", newline="") as flux:
                lecteur = csv.DictReader(flux, delimiter=";") # DictReader permet de retrouver les informations par le nom de leurs colonnes
                if not {"nom_exact_couche", "fichier_image"} <= set(lecteur.fieldnames or []): #nom_exact_couche : nom du fromage tel qu'il apparaît dans le SIG
                    raise ValueError(f"Colonnes de l'inventaire incorrectes : {chemin}")            # fichier_image : nom de la photographie correspondante.
                for ligne in lecteur:
                    nom = ligne["nom_exact_couche"].strip()
                    if nom in inventaire:
                        raise ValueError(f"Nom en double dans l'inventaire : {nom}")
                    inventaire[nom] = ligne
            if set(inventaire) != set(noms):
                raise ValueError("Écart Excel / inventaire : " + ", ".join(sorted(set(noms) ^ set(inventaire))))
            break

    photos = {}
    images_utilisees = set()

    for nom in noms:
        # Recherche la photo correspondant au fromage.
        ligne = inventaire.get(nom, {})
        image = dossier / ligne.get("fichier_image", nom + ".jpg").strip()

        # Vérifie que le fichier existe dans le dossier des photos.
        if not image.is_file() or not image.resolve().is_relative_to(dossier.resolve()):
            raise FileNotFoundError(f"Photo de {nom} introuvable : {image.name}")

        # Vérifie que la même photo n'est pas attribuée deux fois.
        if image.resolve() in images_utilisees:
            raise ValueError(f"Photo utilisée plusieurs fois : {image.name}")

        # Vérifie que QGIS peut lire l'image.
        if QImageReader(str(image)).read().isNull():
            raise ValueError(f"Image illisible : {image.name}")

        images_utilisees.add(image.resolve())

        # Distingue les illustrations des photographies selon le CSV.
        synthetique = "synthéti" in ligne.get("provenance", "").lower()

        photos[nom] = (
            image,
            "Illustration de synthèse" if synthetique else "Photographie"
        )
    return photos

# Titres des articles français quand le libellé de la feuille Excel diffère.
# Répertoire : fr.wikipedia.org/wiki/Liste_des_AOC_et_AOP_laitières_françaises
# dictionnaire permet de faire correspondre les noms de fromages présents dans mon tableau Excel aux titres des articles Wikipédia.
# Certaines appellations possèdent plusieurs dénominations ou des homonymes. Cette correspondance permet donc d'interroger l'AP
TITRES_WIKIPEDIA = {
    "Abondance": "Abondance (fromage)",
    "Banon": "Banon (fromage)",
    "Beaufort": "Beaufort (fromage)",
    "Bleu de Gex haut Jura ou Bleu de Septmoncel": "Bleu de Gex Haut-Jura",
    "Brocciu ou Brocciu Corse": "Brocciu",
    "Cantal ou Fourme de Cantal": "Cantal (fromage)",
    "Chaource": "Chaource (fromage)",
    "Charolais": "Charolais (fromage)",
    "Chavignol ou Crottin de Chavignol": "Crottin de Chavignol",
    "Comté": "Comté (fromage)",
    "Epoisses": "Époisses (fromage)",
    "Laguiole": "Laguiole (fromage)",
    "Langres": "Langres (fromage)",
    "Livarot": "Livarot (fromage)",
    "Mâconnais": "Mâconnais (fromage)",
    "Maroilles ou Marolles": "Maroilles (fromage)",
    "Mont d'Or ou Vacherin du Haut-Doubs": "Mont d'Or (fromage)",
    "Morbier": "Morbier (fromage)",
    "Munster ou Munster Géromé": "Munster (fromage)",
    "Neufchâtel": "Neufchâtel (fromage)",
    "Pont-l'Évêque": "Pont-l'évêque",
    "Pouligny-Saint-Pierre": "Pouligny-saint-pierre",
    "Reblochon ou Reblochon de Savoie": "Reblochon",
    "Rocamadour": "Rocamadour (fromage)",
    "Roquefort": "Roquefort (fromage)",
    "Saint-Nectaire": "Saint-nectaire",
    "Sainte-Maure de Touraine": "Sainte-maure-de-touraine",
    "Salers": "Salers (fromage)",
    "Selles-sur-Cher": "Selles-sur-cher",
    "Valençay": "Valençay (fromage)",
}


def notice_valide(nom, notice):
    if not isinstance(notice, dict):
        return False
    if not all(isinstance(notice.get(cle), str) for cle in ("titre", "resume", "url")):
        return False
    titre = TITRES_WIKIPEDIA.get(nom, nom)       # fonction de bibliothéque des noms
    try:
        url = urlsplit(notice["url"])
    except ValueError:
        return False
    article = unquote(url.path).removeprefix("/wiki/").replace("_", " ")
    introduction = notice["resume"][:600].casefold()
    return (notice["titre"] == titre and article == titre
            and url.scheme == "https" and url.netloc == "fr.wikipedia.org" and url.path.startswith("/wiki/")
            and any(mot in introduction for mot in ("fromag", "lait", "lactosérum")))


def lire_cache(chemin):             #permet de concerver localement les descriptions wikipédia
    if chemin.is_file():
        try:
            cache = json.loads(chemin.read_text(encoding="utf-8-sig"))
            if isinstance(cache, dict):
                return cache
        except (ValueError, OSError) as erreur:
            print(f"Cache Wikipédia illisible : {erreur}")
    return {}


def interroger_wikipedia(nom):                  #permet de récupérer une courte description grâce a l'API
    titre = TITRES_WIKIPEDIA.get(nom, nom)
    parametres = urlencode({                     #information demandé par wikipédia
        "action": "query", "format": "json", "formatversion": 2, "titles": titre,
        "prop": "extracts|info|pageprops", "ppprop": "disambiguation", "inprop": "url",
        "exintro": 1, "explaintext": 1, "exsentences": 3, "redirects": 1,
    })
    requete = QNetworkRequest(QUrl(API_WIKIPEDIA + "?" + parametres))           #prépare la demande HTTP
    requete.setRawHeader(b"User-Agent", b"AtlasAOP-M2/1.0 (educational PyQGIS atlas)") #identifie l'application auprès de wikipedia
    reponse = QgsNetworkAccessManager.instance().get(requete)                    # utilise le gestionnaire réseau de QGIS pour effectuer la requête.
    boucle = QEventLoop()                                            #tout cela permet la gestion des réponses
    delai = QTimer()
    delai.setSingleShot(True)
    delai.timeout.connect(reponse.abort)
    reponse.finished.connect(boucle.quit)
    delai.start(DELAI_RESEAU_MS)
    try:
        if not reponse.isFinished():
            boucle.exec_()
        if reponse.error() != QNetworkReply.NoError:
            raise OSError(reponse.errorString())
        resultat = json.loads(bytes(reponse.readAll()))
    finally:
        delai.stop()
        reponse.deleteLater()
    if "error" in resultat:                      #vérifie que c'est bien en correspondance avec le fromage
        raise OSError(str(resultat["error"]))
    page = resultat["query"]["pages"][0]
    if "missing" in page or "disambiguation" in page.get("pageprops", {}):
        return {}
    notice = {"titre": page.get("title", ""), "url": page.get("fullurl", ""), #construit la description du fromage, titre, url, resume
              "resume": " ".join(page.get("extract", "").split())}
    return notice if notice_valide(nom, notice) else {}


def obtenir_notice(nom, cache, chemin_cache, en_ligne): #
    notice = cache.get(nom)                                     # Recherche si la description du fromage existe déjà dans le cache.
    if notice_valide(nom, notice):               # si elle existe la réutilise
        return notice, "cache"
    if not en_ligne:
        return {}, "réseau indisponible"
    try:                    # Interroge Wikipédia pour récupérer une description du fromage.
        notice = interroger_wikipedia(nom)
    except (OSError, ValueError, KeyError, IndexError, TypeError) as erreur:
        print(f"Wikipédia indisponible pour {nom} : {erreur}", flush=True)
        return {}, "réseau indisponible"
    if not notice:
        return {}, "article non confirmé"
    cache[nom] = notice                          # Enregistre la nouvelle description dans le dictionnaire du cache.
    temporaire = chemin_cache.with_suffix(".json.tmp")
    temporaire.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    temporaire.replace(chemin_cache)
    return notice, "trouvé"



def echelle_et_emprise(rectangle):
                                  # Calcule automatiquement l'échelle et l'emprise de chaque carte AOP.

                                            # Vérifie que le territoire possède une emprise.
    if rectangle.isEmpty():
        raise ValueError("Emprise de l'AOP vide")

                                                        # Convertit les dimensions de la carte de millimètres en mètres.
    largeur_m, hauteur_m = LARGEUR_CARTE / 1000, HAUTEUR_CARTE / 1000

                                                        # Adapte l'échelle à l'étendue géographique de chaque AOP.
                                                        # L'échelle cible est conservée si le territoire tient dans la carte.
                                                        # Sinon, le programme dézoome pour afficher l'ensemble de l'AOP.
    besoin = max(ECHELLE_CIBLE, rectangle.width() * MARGE_AOP / largeur_m,
                 rectangle.height() * MARGE_AOP / hauteur_m)

                                                            # Arrondit l'échelle au multiple de 10 000 supérieur.
    echelle = math.ceil(besoin / 10_000) * 10_000

                                                            # Calcule le centre du rectangle englobant le territoire AOP.
    centre = rectangle.center()

                                                             # Calcule les dimensions géographiques nécessaires à l'échelle retenue.
    dx, dy = largeur_m * echelle / 2, hauteur_m * echelle / 2

                                                                        # Construit l'emprise finale centrée sur l'AOP.
    emprise = QgsRectangle(centre.x() - dx, centre.y() - dy,
                           centre.x() + dx, centre.y() + dy)

                                                                         # Renvoie l'échelle calculée et l'emprise de la carte.
    return echelle, emprise


def rendre_image(reglages, couches, avec_reseau=False):
    reglages.setLayers(couches)                      # Définit les couches QGIS qui doivent apparaître sur l'image.
    rendu = QgsMapRendererSequentialJob(reglages)
    boucle = QEventLoop()                               #crée une boucle
    delai = QTimer()
    delai.setSingleShot(True)
    delai.timeout.connect(rendu.cancelWithoutBlocking)
    rendu.finished.connect(boucle.quit)
    if avec_reseau:
        delai.start(DELAI_RENDU_MS)
    rendu.start()               # Lance le rendu cartographique.
    if rendu.isActive():
        boucle.exec_()
    expire = avec_reseau and not delai.isActive()
    delai.stop()
    if expire:
        raise TimeoutError(f"Délai de rendu dépassé : {couches[0].name()}")
    erreurs = rendu.errors()
    if erreurs:
        raise RuntimeError("Rendu QGIS : " + " / ".join(e.message for e in erreurs))
    positions = []
    if not avec_reseau:
        resultat = rendu.takeLabelingResults()
        etiquettes = [e for e in resultat.allLabels() if not e.isUnplaced] if resultat else []
        positions = [e.labelRect for e in etiquettes]
        couches_etiquetees = {e.layerID for e in etiquettes}
        for couche in couches:
            if couche.labelsEnabled() and couche.id() not in couches_etiquetees:
                raise RuntimeError(f"Aucune étiquette placée pour {couche.name()}")
    image = rendu.renderedImage()                                       # Récupère l'image produite par QGIS.
    if image.isNull():                                                  # Vérifie que l'image n'est pas vide.
        raise RuntimeError(f"Rendu vide : {couches[0].name()}")
    return image, positions                                         # Renvoie l'image et les positions des étiquettes.



def position_fleche(emprise, etiquettes):

                                    # Calcule combien de mètres sur le terrain correspondent à 1 mm sur la carte.
    metre_par_mm = emprise.width() / LARGEUR_CARTE

                                        # Recherche une position en commençant à droite de la carte.
                                            # Se déplace progressivement vers la gauche, par pas de 18 mm.
    for x in range(int(X_NORD), 0, -18):

                                             # Teste différentes positions verticales, de haut en bas,
                                         # avec un déplacement de 4 mm à chaque essai.
        for y in range(int(Y_NORD), int(HAUTEUR_CARTE - HAUTEUR_NORD), 4):

                                                    # Convertit la position de la flèche en coordonnées géographiques.
            gauche = emprise.xMinimum() + x * metre_par_mm
            haut = emprise.yMaximum() - y * metre_par_mm

                                             # Crée un rectangle correspondant à l'espace occupé
                                              # par la flèche nord, avec une petite marge de sécurité.
            cadre = QgsRectangle(
                gauche - metre_par_mm,
                haut - (HAUTEUR_NORD + 1) * metre_par_mm,
                gauche + (LARGEUR_NORD + 1) * metre_par_mm,
                haut + metre_par_mm
            )

                        # Vérifie que le rectangle de la flèche ne touche aucune étiquette.
                                # Dès qu'un emplacement libre est trouvé, il est retenu.
            if not any(cadre.intersects(nom) for nom in etiquettes):
                return x, y

    # Si aucun emplacement libre n'est trouvé, une erreur est déclenchée.
    raise ValueError("Aucune place pour la flèche nord entre les étiquettes")


#permet la génération du rendu carto en image
def rendre_carte(projet, departements, fromage, osm, emprise, geometrie, chemin):
    reglages = QgsMapSettings()
    reglages.setDestinationCrs(projet.crs())
    reglages.setTransformContext(projet.transformContext())
    reglages.setExtent(emprise) #    # Convertit les dimensions de la carte (mm) en pixels selon la résolution DPI.
    reglages.setOutputSize(QSize(round(LARGEUR_CARTE / 25.4 * DPI_CARTE),
                                 round(HAUTEUR_CARTE / 25.4 * DPI_CARTE)))
    reglages.setOutputDpi(DPI_CARTE)                #résolution carte
    reglages.setBackgroundColor(QColor(Qt.transparent))
    reglages.setFlag(Qgis.MapSettingsFlag.DrawLabeling, True)
    contexte = QgsExpressionContext()
    contexte.appendScopes([QgsExpressionContextUtils.globalScope(), QgsExpressionContextUtils.projectScope(projet),
                           QgsExpressionContextUtils.mapSettingsScope(reglages)])
    reglages.setExpressionContext(contexte)
    # Contrôler le fond avant d'y superposer les polygones : une AOP colorée peut
    # masquer l'absence de tuiles dans un rendu unique de toutes les couches.
    fond, _ = rendre_image(reglages, [osm], avec_reseau=True)
    rgba = fond.convertToFormat(QImage.Format_RGBA8888)
    alpha = rgba.constBits().asstring(rgba.sizeInBytes())[3::4]
    if alpha.count(255) < 0.99 * len(alpha):
        raise RuntimeError("Fond OpenStreetMap incomplet. Vérifier la connexion puis reprendre les exports.")

    vecteurs, etiquettes = rendre_image(reglages, [departements, fromage])
    point = reglages.mapToPixel().transform(geometrie.pointOnSurface().asPoint())
    x, y = round(point.x()), round(point.y())
    if not any(vecteurs.pixelColor(i, j).alpha() for i in range(max(0, x-1), min(vecteurs.width(), x+2))
               for j in range(max(0, y-1), min(vecteurs.height(), y+2))):
        raise RuntimeError(f"Aire AOP absente du rendu : {fromage.subsetString()}")
    image = QImage(fond.size(), QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor("#F8FAFB"))
    peintre = QPainter(image)
    peintre.drawImage(0, 0, fond)
    peintre.drawImage(0, 0, vecteurs)
    peintre.end()
    if not image.save(str(chemin), "PNG"):                               # Enregistre la carte finale au format PNG.
        raise OSError(f"Écriture de la carte PNG impossible : {chemin}")
    return position_fleche(emprise, etiquettes)     # Calcule une position libre pour la flèche du nord.

 #fonction qui permet de placer des éléments dans ma page.
def placer(layout, objet, x, y, largeur, hauteur):
    layout.addLayoutItem(objet)
    objet.attemptMove(QgsLayoutPoint(x, y))
    objet.attemptResize(QgsLayoutSize(largeur, hauteur))
    return objet

#fonction pour l'ajout de texte comme les titres
def ajouter_texte(layout, contenu, x, y, largeur, hauteur, taille=9, gras=False, couleur="#15263A"):
    etiquette = QgsLayoutItemLabel(layout)
    etiquette.setText(contenu)
    etiquette.setTextFormat(format_texte(taille, gras, couleur))
    return placer(layout, etiquette, x, y, largeur, hauteur)

#rectangle de symbologie et autre
def ajouter_rectangle(layout, x, y, largeur, hauteur, fond, contour):
    forme = QgsLayoutItemShape(layout)
    forme.setShapeType(QgsLayoutItemShape.Rectangle)
    forme.setSymbol(QgsFillSymbol.createSimple({
        "color": fond, "outline_color": contour, "outline_width": "0.25",
    }))
    return placer(layout, forme, x, y, largeur, hauteur)

#permet d'ajouter des images
def ajouter_image(layout, chemin, x, y, largeur, hauteur):
    image = QgsLayoutItemPicture(layout)
    image.setResizeMode(QgsLayoutItemPicture.Zoom)
    placer(layout, image, x, y, largeur, hauteur)
    image.setPicturePath(str(chemin))
    if image.isMissingImage():
        raise ValueError(f"Image illisible dans la mise en page : {chemin}")
    return image

#affichage de l'échelle
def ajouter_echelle(layout, echelle):
    segment = 100
    for seuil, km in [(400_000, 5), (900_000, 10), (2_500_000, 25), (6_000_000, 50)]:
        if echelle < seuil:
            segment = km
            break
    longueur = segment * 1_000_000 / echelle
    x = 19
    ajouter_texte(layout, f"Échelle : 1:{echelle:,}".replace(",", " "), x, 173, 95, 8, 9, True)
    ajouter_rectangle(layout, x, 183, longueur, 3, "#172A3A", "#172A3A")
    ajouter_rectangle(layout, x + longueur, 183, longueur, 3, "white", "#172A3A")
    ajouter_texte(layout, "0", x - 1, 187, 12, 6, 7)
    ajouter_texte(layout, str(segment), x + longueur - 3, 187, 18, 6, 7)
    ajouter_texte(layout, f"{2 * segment} km", x + 2 * longueur - 4, 187, 30, 6, 7)

# créer automatiquement une flèche d'orientation vers le nord au format SVG qui sera ensuite intégrée aux cartes de ton atlas des 47 fromages AOP.
def ecrire_fleche(dossier):
    chemin = dossier / "nord.svg"
    chemin.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="105" viewBox="0 0 80 105">'
        '<text x="40" y="24" text-anchor="middle" font-size="22" font-family="Arial" '
        'fill="#15263A" font-weight="bold">N</text>'
        '<path d="M40 30 L62 90 L40 76 L18 90 Z" fill="#15263A" stroke="#15263A" stroke-width="2"/>'
        '<path d="M40 30 L40 76 L18 90 Z" fill="white" stroke="#15263A" stroke-width="1.5"/></svg>',
        encoding="utf-8")
    return chemin



def texte_court(texte_long, maximum):

                                                                        # Supprime les espaces et les retours à la ligne inutiles.
                                                                        # Découpe ensuite le texte en lignes d'environ 34 caractères,
                                                                        # sans couper les mots.
    lignes = textwrap.wrap(" ".join(texte_long.split()), width=34,
                           break_long_words=False, break_on_hyphens=False)

                                                                        # Vérifie si le nombre de lignes dépasse la limite autorisée.
    if len(lignes) > maximum:

                                                                        # Conserve uniquement le nombre de lignes demandé.
        lignes = lignes[:maximum]


        lignes[-1] = lignes[-1].rstrip(" .,:;!?")

                                                                        # Assemble les lignes avec des retours à la ligne.
    return "\n".join(lignes)


#fonction de mise en page
def composer_page(projet, nom, couleur, echelle, carte_png, photo, fleche, position_nord, notice):

    layout = QgsPrintLayout(projet)
    layout.initializeDefaults()
    layout.setName("AOP - " + nom)

    # Crée une mise en page A4 au format paysage.
    layout.pageCollection().page(0).setPageSize(QgsLayoutSize(297, 210))

    # Adapte automatiquement la taille du titre selon la longueur du nom de l'appellation.
    taille = 23 if len(nom) <= 25 else 19 if len(nom) <= 40 else 15

    # Ajoute le titre du fromage et le sous-titre.
    ajouter_texte(layout, nom, 12, 6, 273, 15, taille, True)
    ajouter_texte(layout, "Aire géographique de l'AOP -Précision de représentation à l'échelle communale",
                  12, 23, 273, 8, couleur="#526273")

    # Ajoute la carte géographique et son encadrement.
    ajouter_image(layout, carte_png, X_CARTE, Y_CARTE, LARGEUR_CARTE, HAUTEUR_CARTE)
    ajouter_rectangle(layout, X_CARTE, Y_CARTE, LARGEUR_CARTE, HAUTEUR_CARTE, "255,255,255,0", "#D3DAE0")

    # Positionne la flèche du nord et ajoute l'échelle graphique.
    x_nord, y_nord = position_nord
    ajouter_image(layout, fleche, X_CARTE + x_nord, Y_CARTE + y_nord, LARGEUR_NORD, HAUTEUR_NORD)
    ajouter_echelle(layout, echelle)

    # Crée la légende avec le rectangle de symbologie de l'AOP.
    ajouter_texte(layout, "Légende", 238, 40, 50, 8, 11, True)
    ajouter_rectangle(layout, 238, 54, 8, 6, couleur, "#34495E")
    libelle = ajouter_texte(layout, "Aire AOP", 249, 53, 38, 8)
    libelle.setVAlign(Qt.AlignVCenter)
    libelle.setMargin(0)

    # Adapte l'espace disponible dans la légende selon la longueur du nom du fromage.
    lignes = textwrap.wrap(nom, width=27, break_long_words=False, break_on_hyphens=False)
    hauteur = max(8, len(lignes) * 5)
    ajouter_texte(layout, "\n".join(lignes), 238, 64, 48, hauteur, couleur="#526273")

    # Ajoute la symbologie des limites départementales à la légende.
    y_limites = 64 + hauteur + 5
    ajouter_rectangle(layout, 238, y_limites, 8, 6, "255,255,255,0", "black")
    libelle = ajouter_texte(layout, "Limites départementales", 249, y_limites - 1, 40, 8, 8)
    libelle.setVAlign(Qt.AlignVCenter)
    libelle.setMargin(0)

    # Adapte automatiquement la position de la photographie selon la place occupée par la légende.
    y_photo = max(110, y_limites + 18)

    # Ajoute la photographie du fromage et son encadrement.
    image, titre_image = photo
    ajouter_texte(layout, titre_image, 238, y_photo - 9, 48, 7, 9, True)
    ajouter_rectangle(layout, 238, y_photo, 48, 44, "white", "#D2D8E0")
    ajouter_image(layout, image, 239.2, y_photo + 1.2, 45.6, 41.6)

    # Ajoute la partie descriptive Wikipédia.
    ajouter_texte(layout, "Wikipédia · présentation", 238, y_photo + 46, 49, 7, 9, True)

    # Calcule l'espace disponible pour afficher la description Wikipédia.
    y_texte = y_photo + 53
    hauteur = 191 - y_texte
    contenu = "Notice Wikipédia fiable indisponible pour cette appellation."

    # Adapte la longueur de la description à l'espace disponible.
    if notice:
        contenu = texte_court(notice["resume"], max(1, min(6, int(hauteur / 4.3))))
        ajouter_texte(layout, "Source : Wikipédia (fr)", 238, 191.5, 49, 5, 7, couleur="#526273")

    bloc = ajouter_texte(layout, contenu, 238, y_texte, 49, hauteur, 8, couleur="#354459")
    bloc.setVAlign(Qt.AlignTop)
    bloc.setMargin(0)

    # Ajoute les sources cartographiques en bas de la fiche.
    ajouter_texte(layout, "Sources : données communales AOP ; fond © contributeurs OpenStreetMap",
                  12, 198, 269, 7, 8, couleur="#526273")

    # Renvoie une fiche complète avec une présentation homogène pour les 47 fromages,
    # malgré des territoires, des noms et des descriptions différents.
    return layout


def pdf_termine(chemin): #vérification de la structure des pdf
    if not chemin.is_file() or chemin.stat().st_size < 5000:
        return False
    with chemin.open("rb") as flux:
        if flux.read(5) != b"%PDF-":
            return False
        flux.seek(-1024, os.SEEK_END)
        fin = re.search(rb"startxref\s+(\d+)\s+%%EOF\s*$", flux.read())
        if not fin or int(fin[1]) >= chemin.stat().st_size:
            return False
        flux.seek(int(fin[1]))
        debut_index = flux.read(32)
        return bool(debut_index.startswith(b"xref") or re.match(rb"\d+\s+\d+\s+obj", debut_index))



                                                        # Définit les colonnes du CSV qui récapitule les cartes PDF exportées.
                                                        # Il permet de retrouver le fromage, l'échelle utilisée et le nom du fichier PDF.
CHAMPS_EXPORT = ("fromage", "echelle", "fichier_pdf")

                                                        # Définit les colonnes du CSV qui suit les descriptions Wikipédia.
                                                        # Il conserve le nom du fromage, le statut de la recherche,
                                                        # le titre de l'article, son URL et le résumé récupéré.
CHAMPS_WIKI = ("fromage", "statut", "titre_article", "url_wikipedia", "extrait")


                                                            # Cette fonction permet de relire les fichiers CSV de suivi de mon atlas.
                                                            # Elle vérifie que les colonnes sont conformes à celles attendues,
                                                            # puis organise les informations dans un dictionnaire où chaque fromage est associé à ses données
def lire_controle(chemin, champs):
    if not chemin.is_file():
        return {}
    with chemin.open(encoding="utf-8-sig", newline="") as flux:
        lecteur = csv.DictReader(flux, delimiter=";")
        entete = tuple(lecteur.fieldnames or [])
        # Accepter l'ancien CSV à quatre colonnes, avec empreinte SHA-256.
        ancien_export = champs == CHAMPS_EXPORT and entete == champs + ("empreinte_entrees",)
        if entete != champs and not ancien_export:
            raise ValueError(f"En-tête inattendu dans {chemin}")
        return {ligne["fromage"]: [ligne.get(c, "") for c in champs] for ligne in lecteur}


                                                    # fonction automatise la génération des fichiers CSV de contrôle.
                                                    # Elle écrit les en-têtes et les informations de chaque fromage dans l'ordre alphabétique.
def ecrire_controle(chemin, champs, lignes):
    temporaire = chemin.with_suffix(".csv.tmp")
    with temporaire.open("w", encoding="utf-8-sig", newline="") as flux:
        sortie = csv.writer(flux, delimiter=";")
        sortie.writerow(champs)
        for nom in sorted(lignes, key=str.casefold):
            sortie.writerow(lignes[nom])
    temporaire.replace(chemin)


def exporter_atlas(projet, perimetres, departements, osm, couleurs, photos, selection, data, dossier):
    fichier_export = dossier / "controle_exports.csv"  #chemin de controle CSV pour carte
    fichier_wiki = dossier / "controle_wikipedia_AOP.csv" ##chemin de controle CSV pour descriptions
    presents = {nom for nom in couleurs if pdf_termine(dossier / nom_pdf(nom))}
    exports = {nom: ligne for nom, ligne in lire_controle(fichier_export, CHAMPS_EXPORT).items() if nom in presents}
    sources = {nom: ligne for nom, ligne in lire_controle(fichier_wiki, CHAMPS_WIKI).items() if nom in presents}
    for nom, ligne in exports.items():
        ligne[2] = str(dossier / nom_pdf(nom))
    chemin_cache = data / "cache_wikipedia_AOP.json"
    cache = lire_cache(chemin_cache)
    en_ligne = True
    parametres = QgsLayoutExporter.PdfExportSettings()
    parametres.dpi = DPI_PDF
    parametres.textRenderFormat = Qgis.TextRenderFormat.AlwaysText

    # Parcourt les fromages AOP un par un et isole leur perimètre geographique  et calcule ensuite une échelle adaptée et récupère les informations wikipedia
    courante = perimetres.clone()
    with TemporaryDirectory(prefix="rendu_aop_", dir=dossier) as temporaire:
        travail = Path(temporaire)
        fleche = ecrire_fleche(travail)
        for i, nom in enumerate(selection, 1):
            chemin = dossier / nom_pdf(nom)
            print(f"[{i}/{len(selection)}] {nom}", flush=True)
                                                                     # La reprise conserve les PDF valides déjà présents, sans calcul de signature.
            if REPRISE_EXPORTS and nom in presents:
                exports.setdefault(nom, [nom, "non consignée", str(chemin)])
                sources.setdefault(nom, [nom, "PDF existant, source non consignée", "", "", ""])
                print("  PDF conservé")
            else:
                filtre = QgsExpression.createFieldEqualityExpression("fromage", nom)
                if not courante.setSubsetString(filtre) or courante.featureCount() != 1:
                    raise ValueError(f"Le filtre doit isoler exactement un périmètre : {nom}")
                entite = next(courante.getFeatures())
                if entite["fromage"] != nom:
                    raise ValueError(f"Le filtre a renvoyé une autre appellation : {nom}")
                geometrie = entite.geometry()
                echelle, emprise = echelle_et_emprise(geometrie.boundingBox())
                                                                        # Un nom de PNG par page évite de relire l'image précédente dans le cache de QGIS.
                carte_png = travail / f"carte_{i}.png"          #
                nord = rendre_carte(projet, departements, courante, osm, emprise, geometrie, carte_png)
                notice, statut = obtenir_notice(nom, cache, chemin_cache, en_ligne)
                if statut == "réseau indisponible":
                    en_ligne = False
                page = composer_page(projet, nom, couleurs[nom], echelle, carte_png, photos[nom], fleche, nord, notice) # Assemble tous les éléments fiche A4 paysage
                provisoire = travail / "page.pdf"
                resultat = QgsLayoutExporter(page).exportToPdf(str(provisoire), parametres)
                if resultat != QgsLayoutExporter.Success or not pdf_termine(provisoire):
                    raise OSError(f"Échec de l'export PDF : {nom} (code {resultat})")
                provisoire.replace(chemin)
                del page
                carte_png.unlink()
                exports[nom] = [nom, echelle, str(chemin)]
                sources[nom] = [nom, statut, notice.get("titre", ""), notice.get("url", ""), notice.get("resume", "")]
                print(f"  1:{echelle:,} | Wikipédia : {statut} | {chemin.name}", flush=True)
            ecrire_controle(fichier_export, CHAMPS_EXPORT, exports)
            ecrire_controle(fichier_wiki, CHAMPS_WIKI, sources)


# THÈME 7 — Contrôle et finalisation
#appel des fonction pour finalisation atlas
def produire_atlas(projet, racine):
    data = racine / "data"               # Définit le dossier des données sources et celui des exports PDF
    dossier = racine / "export"
    projet.setCrs(QgsCoordinateReferenceSystem.fromEpsgId(2154)) #coordonées du projet ici lambert 93
    if not projet.crs().isValid():
        raise ValueError("SCR EPSG:2154 indisponible")
    projet.setFileName(str(racine / "projet" / f"projet_qgis_{datetime.now():%Y%m%d_%H%M%S_%f}.qgz")) # Attribue un nom unique au projet QGIS à partir de la date et de l'heure.
    dossier.mkdir(parents=True, exist_ok=True)

    communes, excel, departements = charger_sources(data)
    associations, effectifs = lire_associations(excel)
    selection = choisir_fromages(effectifs)
    photos = associer_photos(effectifs, data / "fromage_photo" / "fromages_AOP_47")
    perimetres = produire_couches(data, communes, associations, effectifs, projet)
    del communes, excel, associations

    osm, couleurs = preparer_carte(projet, perimetres, departements, effectifs)
    # Les mises en page servent aux PDF. Le .qgz contient les trois couches permanentes.
    if not projet.write():
        raise OSError(f"Impossible d'enregistrer {projet.fileName()}")
    print(f"Projet enregistré : {projet.fileName()}", flush=True)
    exporter_atlas(projet, perimetres, departements, osm, couleurs, photos, selection, data, dossier)
    if not all(pdf_termine(dossier / nom_pdf(nom)) for nom in selection):
        raise RuntimeError("La sélection contient des PDF incomplets")
    print(f"{len(selection)} PDF contrôlés dans {dossier}", flush=True)


def main():
    QgsApplication.setPrefixPath(str(PREFIXE), True)
    application = QgsApplication([], False)
    application.initQgis()
    projet = QgsProject.instance()
    delai_initial = QgsNetworkAccessManager.timeout()
    try:
        from processing.core.Processing import Processing
        Processing.initialize()
        QgsNetworkAccessManager.setTimeout(DELAI_RESEAU_MS)
        if os.name == "nt":
            police = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf"
            if police.is_file():
                QFontDatabase.addApplicationFont(str(police))
        print(f"QGIS {Qgis.QGIS_VERSION} | Python {sys.version.split()[0]}", flush=True)
        dossier_projet = RACINE / "projet"                      # Crée le dossier d'enregistrement des projets QGIS.
        dossier_projet.mkdir(parents=True, exist_ok=True)
        verrou = QLockFile(str(dossier_projet / "atlas_aop.lock"))
        verrou.setStaleLockTime(0)
        if not verrou.tryLock(0):
            raise RuntimeError(f"Une autre génération utilise ce projet : {dossier_projet}")    #empêcher les erreurs
        try:                                                         # Lance l'ensemble de la production de l'atlas des fromages AOP.
            produire_atlas(projet, RACINE)
        finally:         # Libère le verrou même si une erreur survient pendant la production.
            verrou.unlock()
        code = 0        # terminé correctement
    except KeyboardInterrupt:
        print("Génération interrompue. Les PDF terminés peuvent être repris.", file=sys.stderr)
        code = 130
    except Exception:       # Affiche les informations détaillées en cas d'erreur.
        traceback.print_exc()
        code = 1
    finally:     # Nettoie les ressources, que le programme réussisse ou rencontre une erreur.
        QgsNetworkAccessManager.setTimeout(delai_initial)   # Rétablit le délai réseau initial.
        projet.clear()   # Vide le projet QGIS et libère ses couches.
        application.exitQgis()  # Ferme proprement l'application QGIS.
    return code     # Renvoie le code indiquant le résultat de l'exécution.


# permettent de déclencher l'exécution de mon programme lorsque je lance directement le script Python.
# Elles appellent la fonction principale et transmettent au système le résultat de l'exécution.
if __name__ == "__main__":
    sys.exit(main())
