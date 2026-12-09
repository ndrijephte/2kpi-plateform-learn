from django.urls import path
from . import views

app_name = "comptes"
urlpatterns = [
    path("profil/", views.profil, name="profil"),
    path("profil/modifier/", views.profil_modifier, name="profil_modifier"),
    path("utilisateurs/", views.utilisateurs, name="utilisateurs"),
    path("utilisateurs/<int:pk>/", views.utilisateur_modifier, name="utilisateur_modifier"),
    path("utilisateurs/<int:pk>/editer/", views.utilisateur_editer, name="utilisateur_editer"),
    path("candidatures/", views.candidatures, name="candidatures"),
    path("mes-sessions/", views.mes_sessions, name="mes_sessions"),
    path("mes-sessions/choisir/", views.choisir_session, name="choisir_session"),
    path("mes-prerequis/", views.mes_prerequis, name="mes_prerequis"),
]
