"""Contrôle des fichiers déposés (ressources formateur, livrables apprenant)."""
from pathlib import Path
from urllib.parse import urlsplit
from django.core.exceptions import ValidationError
from .models import Parametres

# Jamais servis depuis /media : exécutables ou contenus interprétés par le navigateur.
INTERDITES = {"exe", "bat", "cmd", "sh", "ps1", "msi", "com", "scr", "js", "html", "htm",
              "svg", "php", "phtml", "jsp", "asp", "aspx", "cgi", "jar", "dll", "so"}

TYPES = {  # extension -> type de ressource
    "pdf": "pdf",
    "ipynb": "notebook", "py": "code", "r": "code",
    "zip": "archive", "rar": "archive", "7z": "archive", "tar": "archive", "gz": "archive", "tgz": "archive",
    "docx": "document", "doc": "document", "odt": "document", "txt": "document", "md": "document",
    "pptx": "presentation", "ppt": "presentation", "odp": "presentation",
    "xlsx": "donnees", "xls": "donnees", "csv": "donnees", "ods": "donnees", "json": "donnees",
    "geojson": "donnees", "kml": "donnees", "kmz": "donnees", "gpkg": "donnees", "shp": "donnees",
    "dbf": "donnees", "shx": "donnees", "prj": "donnees", "tif": "donnees", "tiff": "donnees",
    "qgz": "donnees", "qgs": "donnees",
    "png": "image", "jpg": "image", "jpeg": "image", "webp": "image",
    "mp4": "video",
}


# hôte du lien -> type de ressource (classe virtuelle, notebook en ligne, vidéo)
HOTES = {
    "meet.google.com": "visio", "zoom.us": "visio", "teams.microsoft.com": "visio", "teams.live.com": "visio",
    "meet.jit.si": "visio", "whereby.com": "visio", "webex.com": "visio",
    "colab.research.google.com": "notebook",
    "youtube.com": "video", "youtu.be": "video", "vimeo.com": "video",
}


def extension(nom):
    return Path(nom or "").suffix.lower().lstrip(".")


def type_depuis_nom(nom):
    return TYPES.get(extension(nom), "autre")


def type_depuis_lien(url):
    """Type déduit de l'hôte (sous-domaines compris : us02web.zoom.us → visio) ; « lien » à défaut."""
    hote = (urlsplit(url or "").hostname or "").removeprefix("www.")
    for domaine, type_ in HOTES.items():
        if hote == domaine or hote.endswith("." + domaine):
            return type_
    return "lien"


def valider_fichier(fichier):
    """Lève ValidationError si l'extension ou la taille ne respecte pas le paramétrage."""
    p = Parametres.charger()
    ext = extension(fichier.name)
    if not ext or ext in INTERDITES or ext not in p.extensions:
        raise ValidationError(
            f"Type de fichier « .{ext or '?'} » non autorisé. Formats acceptés : {', '.join(p.extensions)}.")
    if fichier.size > p.taille_max_mo * 1024 * 1024:
        raise ValidationError(f"Fichier trop volumineux (max {p.taille_max_mo} Mo).")


# ---------- Aperçu dans la page (PDF, images) ----------

APERCU = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
          "gif": "image/gif", "webp": "image/webp"}


def apercu_possible(nom):
    """Le fichier peut-il s'afficher dans la visionneuse intégrée ? (jamais de SVG/HTML : contenu actif)"""
    return Path(nom or "").suffix.lstrip(".").lower() in APERCU


def servir(request, fichier, nom):
    """Réponse fichier : en ligne (?apercu=1, visionneuse intégrée, même origine uniquement) pour les
    PDF et images, en téléchargement sinon."""
    from django.http import FileResponse, Http404
    ext = Path(nom).suffix.lstrip(".").lower()
    apercu = request.GET.get("apercu") == "1" and ext in APERCU
    try:
        reponse = FileResponse(fichier.open("rb"), as_attachment=not apercu, filename=nom,
                               **({"content_type": APERCU[ext]} if apercu else {}))
    except FileNotFoundError:
        raise Http404
    if apercu:  # affichable dans la visionneuse de la plateforme, pas ailleurs
        reponse["X-Frame-Options"] = "SAMEORIGIN"
        reponse["Content-Security-Policy"] = "frame-ancestors 'self'"
        reponse["Cache-Control"] = "private, max-age=300"
    return reponse
