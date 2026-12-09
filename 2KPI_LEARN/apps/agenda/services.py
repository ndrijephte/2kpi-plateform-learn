"""Génération du calendrier d'une promotion + envoi de notifications."""
import datetime as dt
import logging
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

logger = logging.getLogger(__name__)



def _indisponibilites(promotion):
    """Jours non travaillés propres à la promotion + ceux communs à toutes (promotion vide)."""
    from django.db.models import Q
    from .models import Indisponibilite
    return list(Indisponibilite.objects.filter(Q(promotion=promotion) | Q(promotion__isnull=True)))


def _pauses(promotion):
    """Pauses terminées avec décalage des séances, dans l'ordre chronologique."""
    return list(promotion.pauses.filter(fin__isnull=False, decalage_semaines__gt=0).order_by("debut", "id"))


def _creneau(promotion, seance, base_lundi, indispos, pauses=()):
    """Date/heure d'une séance pour une promotion : décalée des pauses qui la précèdent, en évitant
    les jours non travaillés."""
    jour = base_lundi + dt.timedelta(weeks=seance.semaine_effective - 1, days=seance.jour)
    for pause in pauses:
        if jour >= pause.debut:
            jour += dt.timedelta(weeks=pause.decalage_semaines)
    for _ in range(6):  # décalage d'une semaine, 6 essais max
        if any(i.couvre(jour) for i in indispos):
            jour += dt.timedelta(weeks=1)
        else:
            break
    naive = dt.datetime.combine(jour, seance.heure_debut)
    return timezone.make_aware(naive) if settings.USE_TZ else naive


def synchroniser_agenda(promotion):
    """Applique le paramétrage actuel des séances aux événements encore « planifiés »
    (les séances confirmées, réalisées, reportées ou annulées ne bougent pas),
    puis crée les événements des nouvelles séances. Retourne (recalés, créés)."""
    from .models import Evenement
    base_lundi = promotion.date_debut - dt.timedelta(days=promotion.date_debut.weekday())
    indispos, pauses = _indisponibilites(promotion), _pauses(promotion)
    recales = 0
    for ev in (promotion.evenements.filter(statut=Evenement.Statut.PLANIFIE, seance__isnull=False)
               .select_related("seance__module")):
        s = ev.seance
        cible = _creneau(promotion, s, base_lundi, indispos, pauses)
        if (ev.date_debut, ev.duree_h, ev.mode, ev.lieu) != (cible, s.duree_prevue_h, s.mode, s.lieu):
            ev.date_debut, ev.duree_h, ev.mode, ev.lieu = cible, s.duree_prevue_h, s.mode, s.lieu
            ev.save(update_fields=["date_debut", "duree_h", "mode", "lieu"])
            recales += 1
    return recales, generer_agenda(promotion)


def generer_agenda(promotion):
    """Crée les événements manquants à partir du créneau paramétré de chaque séance
    (semaine, jour, heure, durée, mode, lieu). Semaine 1 = semaine contenant la date de début.
    Idempotent : ne recrée pas un événement déjà présent (par séance)."""
    from apps.formation.models import Seance
    from .models import Evenement

    base_lundi = promotion.date_debut - dt.timedelta(days=promotion.date_debut.weekday())
    indispos, pauses = _indisponibilites(promotion), _pauses(promotion)
    crees = 0
    seances = Seance.objects.filter(module__formation=promotion.formation).select_related("module")
    deja = set(Evenement.objects.filter(promotion=promotion, seance__isnull=False)
               .values_list("seance_id", flat=True))
    for s in seances:
        if s.id in deja:
            continue
        Evenement.objects.create(
            promotion=promotion, seance=s,
            date_debut=_creneau(promotion, s, base_lundi, indispos, pauses),
            duree_h=s.duree_prevue_h, mode=s.mode, lieu=s.lieu,
        )
        crees += 1
    return crees


def apprenants_de(promotion):
    return [i.apprenant for i in promotion.inscriptions.select_related("apprenant")]


def notifier(destinataires, titre, message, evenement=None, type="info", envoyer_email=True,
             expediteur=None, annonce=None, module=None, lien=""):
    """Crée une notification in-app pour chaque destinataire, + e-mail si possible.
    `expediteur` : admin/formateur à l'origine du message (None = message automatique).
    `lien` : page ouverte au clic ; à défaut, la séance de l'événement ou le `module` concerné
    (déduit de la séance si absent). `message` peut être mis en forme (texte riche)."""
    from apps.core.texte_riche import en_texte, est_riche, rendre
    from .models import Notification
    if module is None and evenement is not None and evenement.seance_id:
        module = evenement.seance.module
    texte, html = en_texte(message), (rendre(message) if est_riche(message) else None)
    crees = []
    for u in destinataires:
        crees.append(Notification.objects.create(
            destinataire=u, titre=titre, message=message, evenement=evenement, type=type,
            expediteur=expediteur, annonce=annonce, module=module, lien=lien))
        if envoyer_email and getattr(u, "email", ""):
            try:
                send_mail(titre, texte, settings.DEFAULT_FROM_EMAIL, [u.email], html_message=html)
            except Exception:  # l'e-mail est un plus : la notification in-app est déjà créée
                logger.warning("Échec d'envoi de l'e-mail « %s » à %s", titre, u.email, exc_info=True)
    return crees


# ---------- Présences ----------

STATUTS_A_POINTER = ("planifie", "confirme", "reporte")  # séances passées sans feuille validée


def inscriptions_a_pointer(promotion):
    """Inscriptions dont la présence se relève : confirmées ou en cours (ni admises, ni sorties)."""
    from apps.evaluation.models import Inscription
    return promotion.inscriptions.filter(statut__in=Inscription.STATUTS_ACTIFS)


def presences_manquantes(evenement):
    """Nombre d'apprenants à pointer qui n'ont pas encore de présence pour cette séance."""
    return inscriptions_a_pointer(evenement.promotion).exclude(presences__evenement=evenement).count()


def seances_a_pointer(queryset, maintenant=None):
    """Séances commencées mais pas encore réalisées (feuille de présence non validée) d'une promotion en cours."""
    from .models import Promotion
    return queryset.filter(date_debut__lte=maintenant or timezone.now(), statut__in=STATUTS_A_POINTER,
                           promotion__statut=Promotion.Statut.EN_COURS)


def formateurs_de(evenement):
    """Formateurs qui animent la séance : référent de la promotion et affectés au module."""
    from django.db.models import Q
    promo = evenement.promotion
    formateurs = {promo.formateur} if promo.formateur_id else set()
    affectations = promo.affectations.select_related("formateur")
    if evenement.seance_id:
        affectations = affectations.filter(Q(tous_les_modules=True) | Q(modules=evenement.seance.module_id))
    formateurs.update(a.formateur for a in affectations)
    return list(formateurs)
