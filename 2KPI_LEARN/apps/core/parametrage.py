"""Voyants du paramétrage : état d'une formation, d'un module ou d'une séance en un coup d'œil.

Un voyant est vert (ok), orange (à compléter), rouge (bloquant) ou gris (sans objet / information) ;
il porte une explication (infobulle) et, si possible, le lien qui permet d'y remédier."""
from dataclasses import dataclass

from django.db.models import Count, OuterRef, Q, Subquery, Sum
from django.urls import reverse

from apps.formation.models import CritereEvaluation, Formation, Module


@dataclass
class Voyant:
    libelle: str
    etat: str = "ok"          # ok | warn | ko | off
    detail: str = ""
    url: str = ""


def _pluriel(n, mot, pluriel=None):
    return f"{n} {mot if n == 1 else (pluriel or mot + 's')}"


def _sous_requete(qs, champ="pk", agregat=Count):
    return Subquery(qs.values("formation").annotate(n=agregat(champ)).values("n")[:1])


def formations_avec_bilan():
    """Formations annotées des compteurs nécessaires à leurs voyants."""
    seances = "modules__seances"
    return Formation.objects.annotate(
        nb_modules=Count("modules", distinct=True),
        nb_seances=Count(seances, distinct=True),
        nb_seances_theme=Count(seances, filter=~Q(modules__seances__theme=""), distinct=True),
        nb_seances_objectifs=Count(seances, filter=Q(modules__seances__objectifs_seance__actif=True), distinct=True),
        nb_competences=Count("modules__competences", distinct=True),
        nb_promos=Count("promotions", distinct=True),
        nb_modules_vides=_sous_requete(Module.objects.filter(formation=OuterRef("pk"), seances__isnull=True)),
        poids_grille=_sous_requete(CritereEvaluation.objects.filter(formation=OuterRef("pk")), "poids", Sum),
        nb_prerequis=Count("prerequis", distinct=True),
    )


def modules_avec_bilan(formation):
    s = "seances"
    return formation.modules.annotate(
        nb_seances=Count(s, distinct=True),
        nb_seances_theme=Count(s, filter=~Q(seances__theme=""), distinct=True),
        nb_seances_objectifs=Count(s, filter=Q(seances__objectifs_seance__actif=True), distinct=True),
        nb_competences=Count("competences", distinct=True),
    ).order_by("ordre", "code")


def _voyants_seances(o, url_seances, url_competences):
    """Voyants communs à une formation et à un module annotés (nb_seances, …)."""
    sans_theme = o.nb_seances - o.nb_seances_theme
    sans_objectif = o.nb_seances - o.nb_seances_objectifs
    if not o.nb_seances:
        seances = Voyant("Séances", "ko", "Aucune séance : rien à dater dans l'agenda des sessions.", url_seances)
    elif sans_theme:
        seances = Voyant(_pluriel(o.nb_seances, "séance"), "warn",
                         f"{_pluriel(sans_theme, 'séance')} sans thème.", url_seances)
    else:
        seances = Voyant(_pluriel(o.nb_seances, "séance"), "ok", "Toutes les séances ont un thème.", url_seances)
    if not o.nb_seances:
        objectifs = Voyant("Objectifs", "off", "Pas encore de séance.", url_seances)
    elif sans_objectif:
        objectifs = Voyant("Objectifs", "warn", f"{_pluriel(sans_objectif, 'séance')} sans objectif "
                                                 "d'auto-évaluation.", url_seances)
    else:
        objectifs = Voyant("Objectifs", "ok", "Chaque séance a ses objectifs d'auto-évaluation.", url_seances)
    if o.nb_competences:
        competences = Voyant(_pluriel(o.nb_competences, "compétence"), "ok", "Référentiel de compétences renseigné.",
                             url_competences)
    else:
        competences = Voyant("Compétences", "warn", "Aucune compétence : le bilan de compétences restera vide.",
                             url_competences)
    return [seances, objectifs, competences]


def voyants_formation(f):
    url = reverse("core:formation", args=[f.pk])
    if not f.nb_modules:
        modules = Voyant("Modules", "ko", "Aucun module : ajoute-les ou importe un classeur.", url + "#modules")
    elif f.nb_modules_vides:
        modules = Voyant(_pluriel(f.nb_modules, "module"), "warn",
                         f"{_pluriel(f.nb_modules_vides, 'module')} sans séance.", url + "#modules")
    else:
        modules = Voyant(_pluriel(f.nb_modules, "module"), "ok", "Chaque module a ses séances.", url + "#modules")
    voyants = [modules] + _voyants_seances(f, url + "#modules", url + "#modules")
    if f.poids_grille == 100:
        grille = Voyant("Grille", "ok", "Grille d'évaluation du projet complète (100 %).", url + "#grille")
    elif f.poids_grille:
        grille = Voyant("Grille", "ko", f"Les poids totalisent {f.poids_grille} % au lieu de 100 %.", url + "#grille")
    elif f.poids_projet:
        grille = Voyant("Grille", "warn", f"Le projet compte pour {f.poids_projet} % de la note finale, "
                                          "mais aucune grille n'est définie.", url + "#grille")
    else:
        grille = Voyant("Grille", "off", "Pas de projet noté dans cette formation.", url + "#grille")
    voyants.append(grille)
    return voyants


def voyants_module(m):
    url = reverse("core:module", args=[m.pk])
    return _voyants_seances(m, url + "#seances", url + "#competences")


def voyants_seance(s, nb_objectifs):
    url = reverse("core:modifier", args=["seance", s.pk])
    return [
        Voyant("Thème", "ok" if s.theme else "warn", s.theme or "Thème à renseigner.", url),
        Voyant(_pluriel(nb_objectifs, "objectif") if nb_objectifs else "Objectifs", "ok" if nb_objectifs else "warn",
               "Objectifs d'auto-évaluation renseignés." if nb_objectifs else "Aucun objectif d'auto-évaluation.", url),
        Voyant("Déroulé", "ok" if s.objectifs else "off",
               "Présentation et déroulé rédigés." if s.objectifs else "Présentation facultative, non rédigée.", url),
    ]


def progression(voyants):
    """Part des voyants au vert parmi ceux qui comptent (les gris sont sans objet), en %."""
    utiles = [v for v in voyants if v.etat != "off"]
    return round(100 * sum(v.etat == "ok" for v in utiles) / len(utiles)) if utiles else 100
