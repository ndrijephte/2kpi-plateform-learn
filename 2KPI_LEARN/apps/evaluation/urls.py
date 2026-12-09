from django.urls import path
from . import views

app_name = "evaluation"
urlpatterns = [
    path("quiz/<int:quiz_id>/", views.quiz, name="quiz"),
    path("quiz/<int:quiz_id>/resultats/", views.quiz_resultats, name="quiz_resultats"),
    path("livrables/", views.livrables, name="livrables"),
    path("livrables/<int:pk>/fichier/", views.livrable_fichier, name="livrable_fichier"),
    path("mes-acquis/", views.mes_acquis, name="mes_acquis"),
    path("prerequis/", views.prerequis_a_verifier, name="prerequis_a_verifier"),
    path("prerequis/<int:pk>/justificatif/", views.prerequis_justificatif, name="prerequis_justificatif"),
    path("promotions/<int:promo_id>/auto-evaluations/", views.autoevaluations, name="autoevaluations"),
    path("promotions/<int:promo_id>/evaluation/", views.evaluation_promotion, name="evaluation_promotion"),
    path("attestation/<int:inscription_id>.pdf", views.attestation_pdf, name="attestation_pdf"),
]
