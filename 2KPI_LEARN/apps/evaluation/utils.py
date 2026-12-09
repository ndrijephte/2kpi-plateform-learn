from django.db.models import Max
from .models import Inscription, TentativeQuiz


def inscriptions_suivies(user):
    """Inscriptions actives (confirmées ou en cours) rattachées à une promotion : les sessions que
    l'apprenant suit en parallèle, de la plus récente à la plus ancienne."""
    if not user.is_authenticated:
        return Inscription.objects.none()
    return (Inscription.objects.filter(apprenant=user, statut__in=Inscription.STATUTS_ACTIFS, promotion__isnull=False)
            .select_related("formation", "promotion").order_by("-id"))


def inscription_courante(user):
    """Inscription de référence de l'utilisateur (ou None). Celle qu'il a choisie dans le sélecteur de
    l'en-tête si elle est toujours active ; sinon la plus récente parmi celles confirmées ou en cours
    et rattachées à une promotion ; à défaut, la plus récente. Une candidature acceptée ou une
    inscription terminée plus récente ne masque donc pas la formation que l'apprenant suit."""
    if not user.is_authenticated:
        return None
    from django.db.models import Case, IntegerField, Q, Value, When
    choisie_id = getattr(getattr(user, "profil", None), "inscription_choisie_id", None)
    if choisie_id:
        choisie = inscriptions_suivies(user).filter(pk=choisie_id).first()
        if choisie:
            return choisie
    return (Inscription.objects.filter(apprenant=user)
            .annotate(active=Case(When(Q(statut__in=Inscription.STATUTS_ACTIFS, promotion__isnull=False), then=Value(1)),
                                  default=Value(0), output_field=IntegerField()))
            .select_related("formation", "promotion").order_by("-active", "-id").first())


def meilleurs_scores(inscription):
    """{quiz_id: meilleur score /20} pour une inscription."""
    if not inscription:
        return {}
    return dict(TentativeQuiz.objects.filter(inscription=inscription)
                .values("quiz").annotate(best=Max("score")).values_list("quiz", "best"))
