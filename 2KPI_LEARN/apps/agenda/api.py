"""API publique lue par le site vitrine : catalogue des formations et sessions ouvertes.

GET /api/catalogue/ - formations « au catalogue », avec leur état, leurs sessions ouvertes et la session en
cours (dates, semaine courante, effectif), mise en valeur sur la vitrine.

GET /api/sessions/ - promotions publiées sur la vitrine et réservables (inscriptions ouvertes ou prêtes, non
closes), au format attendu par
VITRINE_2KPI/js/sessions-data.js. Lecture seule, données publiques ; CORS limité à
settings.VITRINE_ORIGINS, jamais mis en cache pour que les places restent exactes.
"""
import datetime as dt
from django.db.models import Count, Max, Min, Q
from django.http import JsonResponse
from django.utils import timezone
from django.utils.formats import date_format
from django.views.decorators.http import require_http_methods
from apps.comptes.api import _cors
from .models import Promotion


def fiche(p, inscrits):
    restantes = max(0, p.places_total - inscrits - p.places_hors_plateforme)
    # Une date de début passée n'est jamais annoncée : la session reste ouverte, date à confirmer.
    a_confirmer = not p.date_affichage and p.date_debut < timezone.localdate()
    return {
        "id": p.code_vitrine,
        "titre": p.nom,
        "domaine": p.domaine,
        "mode": p.mode,
        "dateAffichage": p.date_affichage or ("Date à confirmer" if a_confirmer else date_format(p.date_debut, "j F Y")),
        "dateAConfirmer": a_confirmer,
        "dateDebut": p.date_debut.isoformat(),
        "horaire": p.horaire,
        "duree": p.duree,
        "lieu": p.lieu or ("En ligne (visioconférence)" if p.mode == Promotion.Mode.EN_LIGNE else ""),
        "placesTotal": p.places_total,
        "placesRestantes": restantes,
        "inscriptionsCloses": p.inscriptions_closes,
        "prix": p.prix if p.afficher_prix else "",  # affiché seulement si l'administration le décide
        "description": p.description_vitrine or p.formation.description[:300],
    }


@require_http_methods(["GET", "HEAD", "OPTIONS"])
def sessions(request):
    if request.method == "OPTIONS":
        return _cors(request, JsonResponse({}, status=204))
    promos = (Promotion.objects.filter(statut__in=Promotion.STATUTS_PUBLIABLES, publiee_vitrine=True,
                                       inscriptions_closes=False)  # formulaire d'inscription : réservables seulement
              .exclude(code_vitrine="")
              .select_related("formation")
              .annotate(nb_inscrits=Count("inscriptions", filter=~Q(inscriptions__statut="abandon")))
              .order_by("date_debut", "nom"))
    reponse = JsonResponse({"sessions": [fiche(p, p.nb_inscrits) for p in promos]},
                           json_dumps_params={"ensure_ascii": False})
    reponse["Cache-Control"] = "no-cache"  # places restantes exactes à chaque affichage
    return _cors(request, reponse)


def fiche_en_cours(p, aujourd_hui=None):
    """Session qui se déroule : dates, semaine courante et effectif (données agrégées, publiques)."""
    from .models import Evenement
    aujourd_hui = aujourd_hui or timezone.localdate()
    dates = (p.evenements.exclude(statut=Evenement.Statut.ANNULE)
             .aggregate(debut=Min("date_debut"), fin=Max("date_debut")))
    debut = timezone.localdate(dates["debut"]) if dates["debut"] else p.date_debut
    fin = timezone.localdate(dates["fin"]) if dates["fin"] else None
    lundi = debut - dt.timedelta(days=debut.weekday())
    semaines = (fin - lundi).days // 7 + 1 if fin else None
    semaine = max(1, (aujourd_hui - lundi).days // 7 + 1)
    if semaines:
        semaine = min(semaine, semaines)
    return {
        "dateDebut": debut.isoformat(),
        "dateFin": fin.isoformat() if fin else "",
        "debutAffichage": date_format(debut, "j F Y"),
        "finAffichage": date_format(fin, "j F Y") if fin else "",
        "semaine": semaine,
        "semaines": semaines,
        "progression": round(100 * semaine / semaines) if semaines else None,
        "apprenants": p.nb_apprenants,
        "mode": p.mode,
        "lieu": p.lieu or ("En ligne (visioconférence)" if p.mode == Promotion.Mode.EN_LIGNE else ""),
    }


def _fiche_formation(f, sessions, en_cours=None):
    """Une formation du catalogue et son état : « ouverte » (sessions réservables), « en_cours »
    (une session se déroule, la prochaine reste à annoncer) ou « a_venir ». `en_cours` : fiche de la
    session qui se déroule (fiche_en_cours), affichée en surbrillance sur la vitrine."""
    return {
        "id": f.slug,
        "titre": f.titre,
        "domaine": f.domaine,
        "mode": f.mode,
        "duree": f.duree_type,
        "resume": f.resume or f.description[:300],
        "prix": f.prix_indicatif if f.afficher_prix else "",
        "etat": "ouverte" if sessions else ("en_cours" if en_cours else "a_venir"),
        "sessions": sessions,
        "enCours": en_cours,
    }


@require_http_methods(["GET", "HEAD", "OPTIONS"])
def catalogue(request):
    """GET /api/catalogue/ - formations affichées au catalogue, chacune avec ses sessions ouvertes."""
    from apps.formation.models import Formation
    if request.method == "OPTIONS":
        return _cors(request, JsonResponse({}, status=204))
    ouvertes = (Promotion.objects.filter(statut__in=Promotion.STATUTS_PUBLIABLES, publiee_vitrine=True)
                .exclude(code_vitrine="").select_related("formation")
                .annotate(nb_inscrits=Count("inscriptions", filter=~Q(inscriptions__statut="abandon")))
                .order_by("date_debut", "nom"))
    par_formation = {}
    for p in ouvertes:
        par_formation.setdefault(p.formation_id, []).append(fiche(p, p.nb_inscrits))
    en_cours = {}  # la session démarrée le plus récemment, par formation
    for p in (Promotion.objects.filter(statut__in=Promotion.STATUTS_DEMARREE)
              .annotate(nb_apprenants=Count("inscriptions", filter=Q(inscriptions__statut="en_cours")))
              .order_by("date_debut")):
        en_cours[p.formation_id] = p
    # « Au catalogue » est une décision distincte de « active » (utilisable sur la plateforme) : une formation
    # peut être annoncée, avec « Être prévenu(e) », avant d'être montée dans 2KPI Learn.
    formations = Formation.objects.filter(catalogue=True).order_by("titre")
    fiches = [_fiche_formation(f, par_formation.get(f.pk, []),
                               fiche_en_cours(en_cours[f.pk]) if f.pk in en_cours else None) for f in formations]
    fiches.sort(key=lambda x: x["etat"] != "ouverte")  # tri stable : les formations ouvertes d'abord
    reponse = JsonResponse({"formations": fiches}, json_dumps_params={"ensure_ascii": False})
    reponse["Cache-Control"] = "no-cache"
    return _cors(request, reponse)
