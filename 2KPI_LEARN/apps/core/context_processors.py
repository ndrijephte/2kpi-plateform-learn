"""Données globales de l'interface : paramètres (logo, nom…), rôle, notifications, rubrique active."""
from django.templatetags.static import static
from .models import Parametres
from .permissions import ADMIN, APPRENANT, FORMATEUR, role_de

LIBELLES_ROLE = {APPRENANT: "Apprenant", FORMATEUR: "Formateur", ADMIN: "Administrateur"}

# url_name (ou app_name) -> rubrique de la barre latérale
RUBRIQUES = {
    "tableau_bord": "accueil",
    "formation": "cours",
    "evaluation": "cours",
    "evaluation:livrables": "livrables",
    "evaluation:mes_acquis": "acquis",
    "evaluation:autoevaluations": "promotions",
    "comptes": "profil",
    "comptes:utilisateurs": "utilisateurs",
    "comptes:utilisateur_editer": "utilisateurs",
    "comptes:candidatures": "candidatures",
    "comptes:mes_sessions": "sessions",
    "comptes:mes_prerequis": "prerequis",
    "evaluation:prerequis_a_verifier": "prerequis",
    "core": "parametres",
    "formation:ressources": "ressources",
    "formation:ressource_ajouter": "ressources",
    "formation:ressource_modifier": "ressources",
    "agenda:mon_agenda": "agenda",
    "agenda:notifications": "notifications",
    "agenda:envoyer": "envoyer",
    "agenda:promotions": "promotions",
    "agenda:planning": "promotions",
    "agenda:presences": "promotions",
    "agenda:acces": "promotions",
    "exercices": "exercices",
}


def _rubrique(request):
    match = getattr(request, "resolver_match", None)
    if not match:
        return ""
    return RUBRIQUES.get(f"{match.app_name}:{match.url_name}") or RUBRIQUES.get(match.app_name, "")


def _identite():
    p = Parametres.charger()
    return {
        "parametres": p,
        "site_nom": f"{p.nom_plateforme} {p.suffixe}".strip(),
        # Logo officiel 2KPI par défaut ; un logo déposé dans Paramètres › Identité le remplace.
        "logo_url": p.logo.url if p.logo else static("img/logo-2kpi.png"),
        "favicon_url": p.logo.url if p.logo else static("img/favicon-2kpi.png"),
        "image_connexion_url": p.image_connexion.url if p.image_connexion else static("img/connexion.jpg"),
    }


def interface(request):
    user = request.user
    ctx = _identite()
    if not user.is_authenticated:
        return {**ctx, "notifs_non_lues": 0, "role": None, "rubrique": ""}
    from apps.agenda.models import Notification
    role = role_de(user)
    if role == ADMIN:
        from apps.comptes.models import Candidature
        from apps.evaluation.models import Inscription
        from apps.agenda.models import Promotion
        # Admissions : demandes à traiter + inscriptions admises à confirmer
        ctx["candidatures_nouvelles"] = (
            Candidature.objects.filter(statut=Candidature.Statut.NOUVELLE).count()
            + Inscription.objects.filter(statut=Inscription.Statut.ADMISE,
                                         promotion__statut__in=Promotion.STATUTS_ADMISSION).count())
    if role in (ADMIN, FORMATEUR):
        # Session de travail : sélecteur dans l'en-tête, suivi par les listes (cours, ressources, exercices…)
        from .session_travail import session_travail, sessions_travail
        ctx["session_travail"] = session_travail(request)
        ctx["sessions_travail"] = list(sessions_travail(user))
        from apps.evaluation.views import declarations_en_attente
        ctx["prerequis_a_verifier"] = declarations_en_attente(user).count()
    if role == APPRENANT:
        # Plusieurs sessions suivies : sélecteur dans l'en-tête ; session en pause : bandeau
        from apps.evaluation.utils import inscription_courante, inscriptions_suivies
        courante = inscription_courante(user)
        suivies = list(inscriptions_suivies(user))
        ctx["sessions_suivies"] = suivies if len(suivies) > 1 else []
        ctx["session_courante"] = courante
        from apps.evaluation.prerequis_apprenant import a_declarer
        ctx["prerequis_a_declarer"] = a_declarer(user)
        if courante and courante.promotion_id and courante.promotion.statut == "en_pause":
            ctx["session_en_pause"] = courante.promotion
    return {**ctx,
        "notifs_non_lues": Notification.objects.filter(destinataire=user, lu=False).count(),
        "role": role,
        "role_libelle": LIBELLES_ROLE.get(role, ""),
        "est_apprenant": role == APPRENANT,
        "est_formateur": role in (FORMATEUR, ADMIN),
        "est_admin": role == ADMIN,
        "rubrique": _rubrique(request),
    }
