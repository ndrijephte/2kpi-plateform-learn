"""Paramétrage d'une formation par classeur Excel : export (modèle prêt à remplir) et import.

Le classeur reprend tout ce qui se saisit dans Paramètres › Formations & séances, une feuille par
rubrique : la formation, ses modules, ses séances (créneau et objectifs), ses compétences, ses
prérequis et sa grille d'évaluation. L'import passe par les formulaires de l'interface (mêmes
contrôles, mêmes messages) ; il est d'abord simulé pour présenter un aperçu, puis appliqué d'un bloc.

Règles : la formation est reconnue par son identifiant, sinon par son titre (réimporter un classeur
exporté met à jour, sans doublon) ; modules, séances et compétences par leur code / numéro ;
une feuille absente ou vide n'est pas touchée ; rien n'est retiré sans l'option « retirer les
absents », qui épargne toujours ce qui porte déjà des données d'apprenants."""
import datetime as dt
import io
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.forms import modelform_factory
from django.forms.models import model_to_dict
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from apps.formation.forms import MAX_OBJECTIFS
from apps.formation.models import Competence, CritereEvaluation, Formation, Module, PrerequisFormation, Seance
from .forms import CompetenceForm, FormationForm, ModuleForm, SeanceForm

TAILLE_MAX = 2 * 1024 * 1024
MAX_LIGNES = 2000  # par feuille : garde-fou contre un classeur aberrant
TYPE_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _norm(texte):
    """Clé de comparaison : sans accents, sans casse, espaces réduits, sans astérisque."""
    s = unicodedata.normalize("NFKD", str(texte).replace("’", "'")).encode("ascii", "ignore").decode().lower()
    return " ".join(s.replace("*", " ").replace("_", " ").split())


# ---------- Lecture des cellules : chaque lecteur rend la valeur du formulaire, ou None = « ne pas toucher » ----------

def _texte(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _oui_non(v):
    t = _norm(_texte(v))
    if not t:
        return None
    if t in ("non", "n", "0", "faux", "false", "no"):
        return False
    if t in ("oui", "o", "x", "1", "vrai", "true", "yes"):
        return True
    raise ValueError(f"« {v} » : réponds Oui ou Non.")


def _choix(choices):
    par_cle = {}
    for valeur, libelle in choices:
        par_cle[_norm(valeur)] = par_cle[_norm(libelle)] = valeur

    def lire(v):
        t = _texte(v)
        if not t:
            return None
        if _norm(t) in par_cle:
            return par_cle[_norm(t)]
        raise ValueError(f"« {t} » inconnu (attendu : {', '.join(str(l) for _, l in choices)}).")
    return lire


def _heure(v):
    if v is None or _texte(v) == "":
        return None
    if isinstance(v, dt.datetime):
        v = v.time()
    if isinstance(v, dt.time):
        return v.strftime("%H:%M")
    if isinstance(v, (int, float)) and 0 <= v < 1:  # fraction de journée (cellule au format nombre)
        minutes = round(v * 24 * 60)
        return f"{minutes // 60:02d}:{minutes % 60:02d}"
    m = re.fullmatch(r"(\d{1,2})\s*[:hH.]\s*(\d{0,2})", _texte(v))
    if m and int(m[1]) < 24 and int(m[2] or 0) < 60:
        return f"{int(m[1]):02d}:{int(m[2] or 0):02d}"
    raise ValueError(f"Heure « {v} » illisible (ex. 21:30 ou 8h).")


def _nombre(v):
    t = _texte(v).replace(",", ".").replace(" ", "")
    if not t:
        return None
    try:
        return str(Decimal(t).normalize()) if "." in t else str(int(Decimal(t)))
    except InvalidOperation:
        raise ValueError(f"« {v} » n'est pas un nombre.") from None


def _objectifs(v):
    lignes = [l.strip(" \t-•*·").strip() for l in re.split(r"[\n;]", _texte(v))]
    return "\n".join(l for l in lignes if l)


@dataclass
class Colonne:
    entete: str
    cle: str
    lire: object = _texte
    largeur: int = 18
    aide: str = ""
    liste: tuple = ()          # valeurs proposées en liste déroulante
    format: str = ""           # format de nombre Excel


JOURS = [libelle for _, libelle in Seance.Jour.choices]
OUI_NON = ("Oui", "Non")

FORMATION = [
    Colonne("Titre *", "titre", aide="Nom de la formation (obligatoire)."),
    Colonne("Identifiant", "slug", aide="Sert à reconnaître la formation à la réimportation. "
                                        "Vide = déduit du titre."),
    Colonne("Description", "description"),
    Colonne("Active", "active", _oui_non, liste=OUI_NON),
    Colonne("Afficher au catalogue du site", "catalogue", _oui_non, liste=OUI_NON),
    Colonne("Domaine", "domaine", _choix(Formation.Domaine.choices),
            liste=tuple(l for _, l in Formation.Domaine.choices)),
    Colonne("Mode habituel", "mode", _choix(Formation.Mode.choices),
            liste=tuple(l for _, l in Formation.Mode.choices)),
    Colonne("Durée habituelle", "duree_type", aide="Ex. « 5 jours », « 4 samedis »."),
    Colonne("Résumé (catalogue)", "resume", aide="Deux lignes affichées sur le site (400 caractères max)."),
    Colonne("Prix indicatif", "prix_indicatif", aide="Ex. « 150 000 FCFA »."),
    Colonne("Afficher le prix", "afficher_prix", _oui_non, liste=OUI_NON),
    Colonne("Assiduité minimale (%)", "seuil_assiduite", _nombre),
    Colonne("Note minimale (/20)", "note_minimale", _nombre),
    Colonne("Poids du contrôle continu (%)", "poids_continu", _nombre, aide="Les trois poids totalisent 100."),
    Colonne("Poids du projet (%)", "poids_projet", _nombre),
    Colonne("Poids de la soutenance (%)", "poids_soutenance", _nombre, aide="0 = pas de soutenance."),
]
MODULES = [
    Colonne("Code *", "code", largeur=10, aide="Unique dans la formation : M1, M2…"),
    Colonne("Titre *", "titre", largeur=60),
    Colonne("Ordre", "ordre", _nombre, largeur=9,
            aide="Position du module ; sert aussi de semaine par défaut de ses séances. Vide = ordre des lignes."),
]
SEANCES = [
    Colonne("Module *", "module", largeur=10, aide="Code d'un module de la feuille Modules."),
    Colonne("N°", "ordre", _nombre, largeur=6,
            aide="Numéro de la séance dans le module. Vide = à la suite de la ligne précédente."),
    Colonne("Thème", "theme", largeur=42),
    Colonne("Semaine", "semaine", _nombre, largeur=9,
            aide="1 = semaine de démarrage de la session. Vide = ordre du module."),
    Colonne("Jour", "jour", _choix(Seance.Jour.choices), largeur=11, liste=tuple(JOURS),
            aide="Vide = Lundi (ou valeur actuelle)."),
    Colonne("Heure", "heure_debut", _heure, largeur=8, format="hh:mm", aide="Ex. 21:30. Vide = 21:30 (ou valeur actuelle)."),
    Colonne("Durée (h)", "duree_prevue_h", _nombre, largeur=9, format="0.0", aide="Ex. 1,5. Vide = 1,5 (ou valeur actuelle)."),
    Colonne("Mode", "mode", _choix(Seance.Mode.choices), largeur=12,
            liste=tuple(l for _, l in Seance.Mode.choices), aide="Vide = En ligne (ou valeur actuelle)."),
    Colonne("Lieu", "lieu", largeur=20),
    Colonne("Présentation & déroulé", "objectifs", largeur=45, aide="Texte libre affiché aux apprenants."),
    Colonne("Objectifs d'auto-évaluation", "objectifs_liste", _objectifs, largeur=55,
            aide=f"Un objectif par ligne (Alt+Entrée) ou séparés par « ; ». {MAX_OBJECTIFS} au maximum. "
                 "Formulés comme une action : « Calculer un NDVI »."),
]
COMPETENCES = [
    Colonne("Module *", "module", largeur=10, aide="Code d'un module de la feuille Modules."),
    Colonne("Code *", "code", largeur=10, aide="Unique dans le module : C1.1, C1.2…"),
    Colonne("Libellé *", "libelle", largeur=70),
    Colonne("Niveau visé", "niveau_vise", _nombre, largeur=12, liste=("1", "2", "3", "4"),
            aide="1 Découverte · 2 Accompagné · 3 Autonome guidé · 4 Autonome expert. Vide = 3."),
]
PREREQUIS = [
    Colonne("Prérequis *", "libelle", largeur=60, aide="Compte, logiciel, matériel…"),
    Colonne("Obligatoire", "obligatoire", _oui_non, largeur=12, liste=OUI_NON,
            aide="Oui = doit être « OK » pour confirmer l'inscription."),
]
GRILLE = [
    Colonne("Critère *", "libelle", largeur=50),
    Colonne("Poids (%) *", "poids", _nombre, largeur=11, aide="Les poids de la grille totalisent 100."),
]

# Feuilles dans l'ordre du classeur : (nom, colonnes)
FEUILLES = [("Formation", FORMATION), ("Modules", MODULES), ("Séances", SEANCES),
            ("Compétences", COMPETENCES), ("Prérequis", PREREQUIS), ("Grille d'évaluation", GRILLE)]


# ---------- Export ----------

ENTETE = dict(font=Font(bold=True, color="FFFFFF"), fill=PatternFill("solid", fgColor="16324A"),
              alignment=Alignment(vertical="center", wrap_text=True))


def _style_entete(cellule, aide=""):
    for attr, valeur in ENTETE.items():
        setattr(cellule, attr, valeur)
    if aide:
        cellule.comment = Comment(aide, "2KPI", width=260, height=90)


def _liste_deroulante(ws, lettre, valeurs=None, formule=None, derniere=500):
    dv = DataValidation(type="list", formula1=formule or '"' + ",".join(valeurs) + '"', allow_blank=True,
                        showErrorMessage=True, errorTitle="Valeur non prévue",
                        error="Choisis une valeur dans la liste.")
    dv.add(f"{lettre}2:{lettre}{derniere}")
    ws.add_data_validation(dv)


def _feuille_tableau(ws, colonnes, lignes, formules=None):
    """`formules` : listes déroulantes tirées d'une plage ou d'une liste Excel, par clé de colonne."""
    formules = {"module": "Modules!$A$2:$A$200"} if formules is None else formules
    for i, col in enumerate(colonnes, 1):
        _style_entete(ws.cell(1, i, col.entete), col.aide)
        lettre = get_column_letter(i)
        ws.column_dimensions[lettre].width = col.largeur
        if col.liste:
            _liste_deroulante(ws, lettre, col.liste)
        elif formules.get(col.cle):
            _liste_deroulante(ws, lettre, formule=formules[col.cle])
    for ligne in lignes:
        ws.append(ligne)
    for i, col in enumerate(colonnes, 1):
        for (cellule,) in ws.iter_rows(min_row=2, min_col=i, max_col=i):
            cellule.alignment = Alignment(vertical="top", wrap_text=col.largeur >= 40)
            if col.format:
                cellule.number_format = col.format
    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 30


def _valeur_formation(f, col):
    v = getattr(f, col.cle) if f else ""
    if isinstance(v, bool):
        return "Oui" if v else "Non"
    if col.cle == "domaine" and f:
        return f.get_domaine_display()
    if isinstance(v, Decimal):
        return float(v)
    return v


def _mode_emploi(ws):
    ws.column_dimensions["A"].width = 110
    lignes = [
        ("Paramétrer une formation avec ce classeur", "titre"),
        ("Remplis les feuilles dans l'ordre des onglets, puis importe le fichier dans 2KPI Learn : "
         "Paramètres › Formations & séances › Importer un classeur Excel.", ""),
        ("", ""),
        ("1. Formation : le titre suffit ; les autres réglages ont une valeur par défaut.", ""),
        ("2. Modules : un code unique par module (M1, M2…). L'ordre sert de semaine par défaut à ses séances.", ""),
        ("3. Séances : une ligne par séance. Le créneau (semaine, jour, heure, durée) date l'agenda des sessions. "
         "Jour, heure, durée et mode laissés vides prennent la valeur par défaut (Lundi, 21:30, 1,5 h, En ligne).", ""),
        ("    Objectifs d'auto-évaluation : un par ligne dans la cellule (Alt+Entrée) ou séparés par « ; ».", ""),
        ("4. Compétences : rattachées à un module, niveau visé de 1 à 4.", ""),
        ("5. Prérequis et grille d'évaluation : les poids de la grille totalisent 100 %.", ""),
        ("", ""),
        ("Bon à savoir", "titre"),
        ("• Les en-têtes portent une bulle d'aide (survole-les). Les colonnes marquées * sont obligatoires.", ""),
        ("• Rien n'est enregistré avant ta confirmation : l'import affiche d'abord un aperçu et les erreurs, "
         "ligne par ligne.", ""),
        ("• Un classeur exporté depuis la plateforme se réimporte pour mettre à jour la formation, sans doublon : "
         "modules et compétences sont reconnus par leur code, séances par leur module et leur numéro.", ""),
        ("• Une feuille vide ou supprimée n'est pas modifiée. Une ligne retirée du classeur n'est supprimée que si "
         "tu coches « Retirer ce qui n'est plus dans le classeur » ; ce qui porte déjà des données "
         "d'apprenants (présences, livrables, auto-évaluations, ressources, notes) est toujours conservé.", ""),
        ("• Pour créer une nouvelle formation à partir d'une existante, change le titre et vide l'identifiant.", ""),
    ]
    for texte, style in lignes:
        ws.append([texte])
        c = ws.cell(ws.max_row, 1)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        if style == "titre":
            c.font = Font(bold=True, size=13, color="16324A")


def exporter(formation=None):
    """Classeur de la formation (ou modèle vierge), en octets."""
    wb = Workbook()
    _mode_emploi(wb.active)
    wb.active.title = "Mode d'emploi"

    ws = wb.create_sheet("Formation")
    _style_entete(ws.cell(1, 1, "Rubrique"))
    _style_entete(ws.cell(1, 2, "Valeur"))
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 32, 70
    for n, col in enumerate(FORMATION, 2):
        rubrique = ws.cell(n, 1, col.entete)
        rubrique.font = Font(bold=True)
        if col.aide:
            rubrique.comment = Comment(col.aide, "2KPI", width=260, height=70)
        ws.cell(n, 2, _valeur_formation(formation, col)).alignment = Alignment(wrap_text=True, vertical="top",
                                                                              horizontal="left")
        if col.liste:
            dv = DataValidation(type="list", formula1='"' + ",".join(col.liste) + '"', allow_blank=True)
            dv.add(f"B{n}")
            ws.add_data_validation(dv)
    if formation is None:  # valeurs par défaut d'une nouvelle formation
        neuve = Formation()
        for n, col in enumerate(FORMATION, 2):
            if col.cle not in ("titre", "slug", "description"):
                ws.cell(n, 2, _valeur_formation(neuve, col))
    ws.freeze_panes = "A2"

    modules = list(formation.modules.order_by("ordre", "code")) if formation else []
    seances = (Seance.objects.filter(module__formation=formation).select_related("module")
               .prefetch_related("objectifs_seance") if formation else [])
    competences = (Competence.objects.filter(module__formation=formation).select_related("module")
                   if formation else [])
    _feuille_tableau(wb.create_sheet("Modules"), MODULES, [[m.code, m.titre, m.ordre] for m in modules])
    _feuille_tableau(wb.create_sheet("Séances"), SEANCES, [
        [s.module.code, s.ordre, s.theme, s.semaine, s.get_jour_display(), s.heure_debut, float(s.duree_prevue_h),
         s.get_mode_display(), s.lieu, s.objectifs,
         "\n".join(o.libelle for o in s.objectifs_seance.all() if o.actif)] for s in seances])
    _feuille_tableau(wb.create_sheet("Compétences"), COMPETENCES,
                     [[c.module.code, c.code, c.libelle, c.niveau_vise] for c in competences])
    _feuille_tableau(wb.create_sheet("Prérequis"), PREREQUIS, [
        [p.libelle, "Oui" if p.obligatoire else "Non"] for p in (formation.prerequis.all() if formation else [])])
    _feuille_tableau(wb.create_sheet("Grille d'évaluation"), GRILLE,
                     [[c.libelle, c.poids] for c in (formation.criteres.all() if formation else [])])

    tampon = io.BytesIO()
    wb.save(tampon)
    return tampon.getvalue()


def nom_fichier(formation=None):
    from django.utils.text import slugify
    return f"parametrage-{slugify(formation.titre) if formation else 'modele'}.xlsx"


# ---------- Import ----------

@dataclass
class Rapport:
    """Résultat d'un import (simulé ou appliqué) : bilan par rubrique, erreurs et avertissements."""
    titre: str = ""
    creation: bool = False
    formation_id: int = None
    applique: bool = False
    bilan: dict = field(default_factory=dict)          # rubrique -> {crees, modifies, inchanges, retires}
    erreurs: list = field(default_factory=list)        # (feuille, ligne, message)
    avertissements: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.erreurs

    @property
    def nb_changements(self):
        return sum(b["crees"] + b["modifies"] + b["retires"] for b in self.bilan.values())

    def compter(self, rubrique, quoi):
        b = self.bilan.setdefault(rubrique, {"crees": 0, "modifies": 0, "inchanges": 0, "retires": 0})
        b[quoi] += 1

    def erreur(self, feuille, ligne, message):
        self.erreurs.append((feuille, ligne, message))

    def avertir(self, feuille, ligne, message):
        self.avertissements.append((feuille, ligne, message))


class _Feuille:
    """Lignes d'une feuille sous forme {clé de colonne: valeur brute}, avec leur numéro Excel."""

    def __init__(self, ws, colonnes):
        self.nom = ws.title
        par_entete = {_norm(c.entete): c for c in colonnes}
        par_entete.update({_norm(c.cle): c for c in colonnes})
        lignes = ws.iter_rows(values_only=True)
        entetes = next(lignes, ()) or ()
        self.colonnes = {i: par_entete.get(_norm(e)) for i, e in enumerate(entetes) if e is not None}
        self.colonnes = {i: c for i, c in self.colonnes.items() if c}
        self.presentes = {c.cle for c in self.colonnes.values()}
        self.lignes = []
        for num, valeurs in enumerate(lignes, 2):
            if not any(_texte(v) for v in valeurs):
                continue
            if len(self.lignes) >= MAX_LIGNES:
                raise ValueError(f"Feuille « {self.nom} » : plus de {MAX_LIGNES} lignes.")
            self.lignes.append((num, {c.cle: valeurs[i] for i, c in self.colonnes.items() if i < len(valeurs)}))

    def lire(self, num, brut, rapport):
        """Valeurs converties pour le formulaire ; None si une cellule est illisible (erreur notée)."""
        valeurs, ok = {}, True
        for c in self.colonnes.values():
            try:
                valeurs[c.cle] = c.lire(brut.get(c.cle))
            except ValueError as e:
                rapport.erreur(self.nom, num, f"{c.entete.rstrip(' *')} : {e}")
                ok = False
        return valeurs if ok else None


def _feuilles(classeur):
    trouvees = {}
    par_nom = {_norm(ws.title): ws for ws in classeur.worksheets}
    for nom, colonnes in FEUILLES:
        ws = par_nom.get(_norm(nom)) or (par_nom.get("grille") if nom.startswith("Grille") else None)
        if ws is not None and nom != "Formation":
            trouvees[nom] = _Feuille(ws, colonnes)
        elif ws is not None:
            trouvees[nom] = ws
    return trouvees


def _erreurs_form(form):
    messages = []
    for champ, erreurs in form.errors.items():
        libelle = form.fields[champ].label if champ in form.fields else ""
        messages.append((f"{libelle} : " if libelle else "") + " ".join(erreurs))
    return " · ".join(messages)


def _enregistrer(form, rubrique, feuille, num, rapport):
    if not form.is_valid():
        rapport.erreur(feuille, num, _erreurs_form(form))
        return None
    if form.instance.pk is None:
        objet = form.save()
        rapport.compter(rubrique, "crees")
    elif form.has_changed():
        objet = form.save()
        rapport.compter(rubrique, "modifies")
    else:
        objet = form.instance
        rapport.compter(rubrique, "inchanges")
    return objet


def _donnees(instance, champs, valeurs, defauts=None):
    """Données du formulaire : valeurs actuelles (ou par défaut), remplacées par celles du classeur
    (une valeur None laisse la valeur actuelle)."""
    data = model_to_dict(instance, fields=champs)
    data.update(defauts or {})
    data.update({k: v for k, v in valeurs.items() if v is not None and k in champs})
    return {k: v for k, v in data.items() if v is not None}


def _formation(ws, rapport):
    par_rubrique = {_norm(c.entete): c for c in FORMATION}
    valeurs = {}
    for num, ligne in enumerate(ws.iter_rows(values_only=True), 1):
        if num == 1 or not ligne or not _texte(ligne[0]):
            continue
        col = par_rubrique.get(_norm(ligne[0]))
        if not col:
            rapport.avertir("Formation", num, f"Rubrique « {_texte(ligne[0])} » inconnue : ignorée.")
            continue
        try:
            valeurs[col.cle] = col.lire(ligne[1] if len(ligne) > 1 else None)
        except ValueError as e:
            rapport.erreur("Formation", num, f"{col.entete.rstrip(' *')} : {e}")
    titre = valeurs.get("titre")
    if not titre:
        rapport.erreur("Formation", None, "Le titre de la formation est obligatoire.")
        return None
    rapport.titre = titre
    f = (Formation.objects.filter(slug=valeurs["slug"]).first() if valeurs.get("slug") else None) \
        or Formation.objects.filter(titre__iexact=titre).first()
    rapport.creation = f is None
    instance = f or Formation()
    form = FormationForm(_donnees(instance, FormationForm._meta.fields, valeurs), instance=instance)
    return _enregistrer(form, "Formation", "Formation", None, rapport)


def _modules(f, feuille, rapport):
    existants = {m.code: m for m in f.modules.all()}
    vus = set()
    for position, (num, brut) in enumerate(feuille.lignes, 1):
        valeurs = feuille.lire(num, brut, rapport)
        if valeurs is None:
            continue
        code = (valeurs.get("code") or "").upper()
        if not code:
            rapport.erreur(feuille.nom, num, "Code du module manquant.")
            continue
        if code in vus:
            rapport.erreur(feuille.nom, num, f"Module {code} présent deux fois.")
            continue
        vus.add(code)
        instance = existants.get(code) or Module(formation=f)
        valeurs["code"] = code
        data = _donnees(instance, ["code", "titre", "ordre"], valeurs,
                        defauts=None if instance.pk else {"ordre": position})
        _enregistrer(ModuleForm(data, instance=instance), "Modules", feuille.nom, num, rapport)
    for code in sorted(set(existants) - vus):
        rapport.avertir(feuille.nom, None, f"Module {code} absent du classeur : conservé "
                                           "(un module se supprime depuis l'interface).")


def _module_de(modules, valeurs, feuille, num, rapport):
    code = (valeurs.get("module") or "").upper()
    if not code:
        rapport.erreur(feuille.nom, num, "Code du module manquant.")
        return None
    if code not in modules:
        rapport.erreur(feuille.nom, num, f"Module {code} introuvable : ajoute-le dans la feuille Modules.")
        return None
    return modules[code]


def _seance_protegee(s):
    """Motif de conservation d'une séance porteuse de données d'apprenants (ou de supports)."""
    from apps.evaluation.models import AutoEvaluation, Livrable, Presence
    if Livrable.objects.filter(seance=s).exists() or Presence.objects.filter(seance=s).exists():
        return "des livrables ou présences y sont rattachés"
    if AutoEvaluation.objects.filter(objectif__seance=s).exists():
        return "des apprenants s'y sont auto-évalués"
    if s.ressources.exists():
        return "des ressources y sont déposées"
    return None


def _seances(f, feuille, rapport, retirer):
    modules = {m.code: m for m in f.modules.all()}
    existantes = {(s.module.code, s.ordre): s for s in Seance.objects.filter(module__formation=f)
                  .select_related("module").prefetch_related("objectifs_seance")}
    vues, dernier = set(), {}
    champs = SeanceForm._meta.fields + ["objectifs_liste"]
    for num, brut in feuille.lignes:
        valeurs = feuille.lire(num, brut, rapport)
        if valeurs is None:
            continue
        m = _module_de(modules, valeurs, feuille, num, rapport)
        if m is None:
            continue
        ordre = int(Decimal(valeurs["ordre"])) if valeurs.get("ordre") else dernier.get(m.code, 0) + 1
        dernier[m.code] = ordre
        if (m.code, ordre) in vues:
            rapport.erreur(feuille.nom, num, f"Séance n° {ordre} du module {m.code} présente deux fois.")
            continue
        vues.add((m.code, ordre))
        valeurs["ordre"] = ordre
        if "semaine" in feuille.presentes and valeurs.get("semaine") is None:
            valeurs["semaine"] = ""  # vide = ordre du module
        instance = existantes.get((m.code, ordre)) or Seance(module=m, ordre=ordre)
        actuels = "\n".join(o.libelle for o in instance.objectifs_seance.all() if o.actif) if instance.pk else ""
        data = _donnees(instance, champs, valeurs)
        data.setdefault("objectifs_liste", actuels)
        if isinstance(data.get("heure_debut"), dt.time):
            data["heure_debut"] = data["heure_debut"].strftime("%H:%M")
        form = SeanceForm(data, instance=instance)
        form.initial["objectifs_liste"] = actuels  # comparaison texte à texte (has_changed)
        _enregistrer(form, "Séances", feuille.nom, num, rapport)
    if retirer:
        for cle, s in existantes.items():
            if cle in vues:
                continue
            motif = _seance_protegee(s)
            if motif:
                rapport.avertir(feuille.nom, None, f"Séance {s.module.code} n° {s.ordre} conservée : {motif}.")
            else:
                s.delete()
                rapport.compter("Séances", "retires")


def _competences(f, feuille, rapport, retirer):
    modules = {m.code: m for m in f.modules.all()}
    existantes = {(c.module.code, c.code): c for c in Competence.objects.filter(module__formation=f)
                  .select_related("module")}
    vues = set()
    for num, brut in feuille.lignes:
        valeurs = feuille.lire(num, brut, rapport)
        if valeurs is None:
            continue
        m = _module_de(modules, valeurs, feuille, num, rapport)
        if m is None:
            continue
        code = (valeurs.get("code") or "").upper()
        if not code:
            rapport.erreur(feuille.nom, num, "Code de la compétence manquant.")
            continue
        if (m.code, code) in vues:
            rapport.erreur(feuille.nom, num, f"Compétence {code} du module {m.code} présente deux fois.")
            continue
        vues.add((m.code, code))
        valeurs["code"] = code
        instance = existantes.get((m.code, code)) or Competence(module=m)
        data = _donnees(instance, ["code", "libelle", "niveau_vise"], valeurs)
        _enregistrer(CompetenceForm(data, instance=instance), "Compétences", feuille.nom, num, rapport)
    if retirer:
        for cle, c in existantes.items():
            if cle in vues:
                continue
            if c.evaluations.exists():
                rapport.avertir(feuille.nom, None, f"Compétence {c.code} conservée : des apprenants y sont évalués.")
            else:
                c.delete()
                rapport.compter("Compétences", "retires")


def _liste_simple(f, feuille, rapport, retirer, Model, champs, rubrique, relation, protegee=None):
    """Prérequis et grille : lignes reconnues par leur libellé, ordre = ordre des lignes."""
    Form = modelform_factory(Model, fields=champs + ["ordre"])
    existants = {_norm(o.libelle): o for o in getattr(f, relation).all()}
    vus = set()
    for position, (num, brut) in enumerate(feuille.lignes, 1):
        valeurs = feuille.lire(num, brut, rapport)
        if valeurs is None:
            continue
        cle = _norm(valeurs.get("libelle") or "")
        if not cle:
            rapport.erreur(feuille.nom, num, "Libellé manquant.")
            continue
        if cle in vus:
            rapport.erreur(feuille.nom, num, f"« {valeurs['libelle']} » présent deux fois.")
            continue
        vus.add(cle)
        instance = existants.get(cle) or Model(formation=f)
        valeurs["ordre"] = position
        data = _donnees(instance, champs + ["ordre"], valeurs)
        _enregistrer(Form(data, instance=instance), rubrique, feuille.nom, num, rapport)
    if retirer:
        for cle, o in existants.items():
            if cle in vus:
                continue
            motif = protegee(o) if protegee else None
            if motif:
                rapport.avertir(feuille.nom, None, f"« {o.libelle} » conservé : {motif}.")
            else:
                o.delete()
                rapport.compter(rubrique, "retires")


def importer(contenu, retirer_absents=False, appliquer=False):
    """Lit le classeur et l'applique dans une transaction, annulée s'il s'agit d'un aperçu
    (appliquer=False) ou si une erreur est relevée. Retourne le Rapport."""
    rapport = Rapport()
    try:
        classeur = load_workbook(io.BytesIO(contenu), read_only=True, data_only=True)
        feuilles = _feuilles(classeur)
    except ValueError as e:
        rapport.erreur("Classeur", None, str(e))
        return rapport
    except Exception:  # zip invalide, autre format… : message unique pour l'utilisateur
        rapport.erreur("Classeur", None, "Fichier illisible : enregistre-le au format Excel (.xlsx).")
        return rapport
    if "Formation" not in feuilles:
        rapport.erreur("Classeur", None, "Feuille « Formation » introuvable : pars du modèle téléchargeable.")
        return rapport

    with transaction.atomic():
        f = _formation(feuilles["Formation"], rapport)
        if f is not None:
            remplies = {nom: fe for nom, fe in feuilles.items() if nom != "Formation" and fe.lignes}
            if "Modules" in remplies:
                _modules(f, remplies["Modules"], rapport)
            if "Séances" in remplies:
                _seances(f, remplies["Séances"], rapport, retirer_absents)
            if "Compétences" in remplies:
                _competences(f, remplies["Compétences"], rapport, retirer_absents)
            if "Prérequis" in remplies:
                _liste_simple(f, remplies["Prérequis"], rapport, retirer_absents, PrerequisFormation,
                              ["libelle", "obligatoire"], "Prérequis", "prerequis")
            if "Grille d'évaluation" in remplies:
                _liste_simple(f, remplies["Grille d'évaluation"], rapport, retirer_absents, CritereEvaluation,
                              ["libelle", "poids"], "Grille d'évaluation", "criteres",
                              protegee=lambda c: "des notes y sont attribuées" if c.notes.exists() else None)
                total = sum(f.criteres.values_list("poids", flat=True))
                if total and total != 100:
                    rapport.erreur(remplies["Grille d'évaluation"].nom, None,
                                   f"Les poids des critères doivent totaliser 100 % (ici {total} %).")
        if rapport.erreurs or not appliquer:
            transaction.set_rollback(True)
        else:
            rapport.applique, rapport.formation_id = True, f.pk
    return rapport
