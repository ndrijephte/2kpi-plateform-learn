from django.urls import path
from . import views

app_name = "core"
urlpatterns = [
    path("", views.accueil, name="parametres"),
    path("formations/", views.formations, name="formations"),
    path("formations/<int:pk>/", views.formation, name="formation"),
    path("formations/<int:pk>/excel/", views.formation_excel, name="formation_excel"),
    path("formations/<int:pk>/dupliquer/", views.formation_dupliquer, name="formation_dupliquer"),
    path("formations/<int:pk>/exercices/excel/", views.exercices_excel, name="exercices_excel"),
    path("formations/<int:pk>/exercices/importer/", views.exercices_import, name="exercices_import"),
    path("formations/modele-excel/", views.formation_excel, name="formation_modele"),
    path("formations/importer/", views.formations_import, name="formations_import"),
    path("modules/<int:pk>/", views.module, name="module"),
    path("calendrier/", views.calendrier, name="calendrier"),
    path("quiz/", views.quiz_liste, name="quiz_liste"),
    path("quiz/<int:pk>/", views.quiz, name="quiz"),
    path("quiz/<int:quiz_pk>/questions/ajouter/", views.question, name="question_ajouter"),
    path("quiz/<int:quiz_pk>/questions/<int:pk>/", views.question, name="question"),
    path("modifier/<str:modele>/<int:pk>/", views.modifier, name="modifier"),
    path("supprimer/<str:modele>/<int:pk>/", views.supprimer, name="supprimer"),
    path("<slug:section>/", views.section, name="section"),
]
