"""Session de travail : chaque liste opérationnelle (cours, ressources, exercices, livrables) est
rattachée à une session (promotion) précise, jamais « en vrac ».

- Apprenant : sa session courante (evaluation.utils.inscription_courante).
- Formateur / admin : la session choisie dans l'en-tête, mémorisée dans la session HTTP ; à défaut la
  plus pertinente (en cours, puis en pause, prête, inscriptions, brouillon, terminée).
"""
from django.db.models import Case, IntegerField, Value, When
from .permissions import APPRENANT, interventions, promotions_visibles, role_de

CLE = "session_travail"
ORDRE = ["en_cours", "en_pause", "prete", "inscriptions", "planifiee", "cloturee"]


def sessions_travail(user):
    """Sessions que l'utilisateur peut prendre comme contexte (hors archivées), les plus actives d'abord."""
    from apps.agenda.models import Promotion
    rang = Case(*[When(statut=s, then=Value(i)) for i, s in enumerate(ORDRE)], default=Value(99),
                output_field=IntegerField())
    return (promotions_visibles(user).exclude(statut=Promotion.Statut.ARCHIVEE).select_related("formation")
            .annotate(rang=rang).order_by("rang", "-date_debut"))


def session_travail(request):
    """Session affichée pour cette requête (ou None si l'utilisateur n'en a aucune)."""
    user = request.user
    if not user.is_authenticated:
        return None
    if hasattr(request, "_session_travail"):
        return request._session_travail
    if role_de(user) == APPRENANT:
        from apps.evaluation.utils import inscription_courante
        insc = inscription_courante(user)
        promo = insc.promotion if insc and insc.promotion_id else None
    else:
        qs = sessions_travail(user)
        pk = request.GET.get("session") or request.session.get(CLE)
        promo = qs.filter(pk=pk).first() if str(pk or "").isdigit() else None
        if promo is None:
            promo = qs.first()
        if promo is not None and request.session.get(CLE) != promo.pk:
            request.session[CLE] = promo.pk
    request._session_travail = promo
    return promo


def modules_de_session(user, promo):
    """Modules de la formation de la session que l'utilisateur peut voir dans cette session."""
    from apps.formation.models import Module
    if promo is None:
        return Module.objects.none()
    qs = Module.objects.filter(formation_id=promo.formation_id)
    perimetre = interventions(user)
    if perimetre is None or role_de(user) == APPRENANT:
        return qs
    if promo.pk not in perimetre:
        return Module.objects.none()
    return qs if perimetre[promo.pk] is None else qs.filter(pk__in=perimetre[promo.pk])


def dates_seances(promo):
    """{seance_id: Evenement} : quand chaque séance a lieu dans cette session."""
    from apps.agenda.models import Evenement
    if promo is None:
        return {}
    return {e.seance_id: e for e in Evenement.objects.filter(promotion=promo, seance__isnull=False)
            .order_by("date_debut")}
