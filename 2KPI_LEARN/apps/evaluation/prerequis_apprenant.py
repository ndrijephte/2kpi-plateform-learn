"""Compteurs côté apprenant pour les prérequis à déclarer (menu, tableau de bord)."""
from .models import Inscription


def a_declarer(user):
    """Prérequis des inscriptions en cours d'admission / actives que l'apprenant n'a ni déclarés ni vus validés."""
    S = Inscription.Statut
    n = 0
    for insc in (Inscription.objects.filter(apprenant=user, statut__in=[S.ADMISE, S.CONFIRMEE, S.EN_COURS])
                 .select_related("formation").prefetch_related("formation__prerequis", "prerequis")):
        faits = {pi.prerequis_id: pi for pi in insc.prerequis.all()}
        n += sum(1 for p in insc.formation.prerequis.all()
                 if (pi := faits.get(p.pk)) is None or pi.etape in ("a_faire", "refuse"))
    return n
