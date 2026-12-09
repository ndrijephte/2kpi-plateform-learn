from django import forms
from apps.agenda.models import Indisponibilite
from apps.formation.forms import ObjectifsMixin
from apps.formation.models import Competence, CritereEvaluation, Formation, Module, PrerequisFormation, Seance
from .models import Parametres

SECTIONS = {
    "identite": ("Identité & logo", ["nom_plateforme", "suffixe", "logo", "slogan", "email_contact"]),
    "connexion": ("Page de connexion", ["image_connexion", "titre_connexion", "texte_connexion"]),
    "fichiers": ("Fichiers déposés", ["extensions_autorisees", "taille_max_mo"]),
    "attestations": ("Attestations", ["organisme", "signataire_nom", "signataire_fonction", "lieu_signature"]),
}


def parametres_form(section):
    champs = SECTIONS[section][1]

    class _Form(forms.ModelForm):
        class Meta:
            model = Parametres
            fields = champs
            widgets = {"texte_connexion": forms.Textarea(attrs={"rows": 3}),
                       "extensions_autorisees": forms.Textarea(attrs={"rows": 3})}
    return _Form


class FormationForm(forms.ModelForm):
    GROUPES = [
        ("Identité", "book-open", ["titre", "slug", "description", "active"]),
        ("Catalogue du site vitrine", "globe", ["catalogue", "domaine", "mode", "duree_type", "resume",
                                                "prix_indicatif", "afficher_prix"]),
        ("Validation et note finale", "award", ["seuil_assiduite", "note_minimale", "poids_continu", "poids_projet",
                                                "poids_soutenance"]),
    ]

    def groupes(self):
        """Champs rangés par thème pour l'affichage : (titre, icône, champs liés)."""
        return [(titre, icone, [self[c] for c in champs if c in self.fields]) for titre, icone, champs in self.GROUPES]

    class Meta:
        model = Formation
        fields = ["titre", "slug", "description", "active", "catalogue", "domaine", "mode", "duree_type", "resume",
                  "prix_indicatif", "afficher_prix", "seuil_assiduite", "note_minimale",
                  "poids_continu", "poids_projet", "poids_soutenance"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3}), "resume": forms.Textarea(attrs={"rows": 2})}
        help_texts = {"slug": "Identifiant d'URL ; laissé vide, il est déduit du titre."}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["slug"].required = False

    def clean(self):
        d = super().clean()
        poids = [d.get(c) for c in ("poids_continu", "poids_projet", "poids_soutenance")]
        if None not in poids and sum(poids) != 100:
            raise forms.ValidationError(f"Les poids de la note finale doivent totaliser 100 % (ici {sum(poids)} %).")
        return d


class ModuleForm(forms.ModelForm):
    """Module ; à la création, ses séances peuvent être générées d'emblée (créneaux du module précédent)."""
    nb_seances = forms.IntegerField(
        label="Séances à créer", min_value=0, max_value=30, required=False,
        help_text="Créées d'emblée avec les créneaux (jour, heure, durée, mode, lieu) du module précédent, "
                  "thèmes et objectifs à compléter ensuite. 0 = aucune.")

    class Meta:
        model = Module
        fields = ["code", "titre", "ordre"]
        help_texts = {"ordre": "Sert aussi de semaine par défaut des séances du module."}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        if self.instance.pk:
            del self.fields["nb_seances"]
        else:
            precedent = self._modele_seances()
            self.fields["nb_seances"].initial = precedent.seances.count() if precedent else 0

    def _modele_seances(self):
        """Module dont les créneaux servent de modèle : le précédent (par ordre) qui a des séances."""
        modules = (Module.objects.filter(formation_id=self.instance.formation_id, seances__isnull=False)
                   .exclude(pk=self.instance.pk).distinct().order_by("-ordre"))
        return next((m for m in modules if m.ordre <= (self.instance.ordre or 0)), modules.first())

    def save(self, commit=True):
        nouveau = self.instance.pk is None
        modele = self._modele_seances() if nouveau else None
        module = super().save(commit)
        n = self.cleaned_data.get("nb_seances") or 0
        if commit and nouveau and n:
            creneaux = list(modele.seances.order_by("ordre")) if modele else []
            seances = []
            for i in range(n):
                if creneaux:
                    c = creneaux[i % len(creneaux)]
                    seances.append(Seance(module=module, ordre=i + 1, jour=c.jour, heure_debut=c.heure_debut,
                                          duree_prevue_h=c.duree_prevue_h, mode=c.mode, lieu=c.lieu))
                else:  # aucun modèle : créneau par défaut, un jour après l'autre
                    seances.append(Seance(module=module, ordre=i + 1, jour=i % 7))
            Seance.objects.bulk_create(seances)
        return module

    def clean_code(self):  # unicité (formation, code) : la formation est fixée par la vue
        code = self.cleaned_data["code"].strip().upper()
        if Module.objects.filter(formation_id=self.instance.formation_id, code=code).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Ce code existe déjà dans la formation.")
        return code


class SeanceForm(ObjectifsMixin, forms.ModelForm):
    class Meta:
        model = Seance
        fields = ["theme", "ordre", "semaine", "jour", "heure_debut", "duree_prevue_h", "mode", "lieu", "objectifs"]
        widgets = {"heure_debut": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
                   "objectifs": forms.Textarea(attrs={"rows": 4})}
        labels = {"objectifs": "Présentation & déroulé"}
        help_texts = {"objectifs": "Texte libre affiché aux apprenants (contexte, étapes, consignes). "
                                   "Les objectifs d'auto-évaluation se saisissent ligne par ligne ci-dessous."}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.instance_seance = self.instance
        self.init_objectifs()

    def save(self, commit=True):
        seance = super().save(commit)
        if commit:
            from apps.evaluation.autoevaluation import annoncer_objectifs
            annoncer_objectifs(seance, self.enregistrer_objectifs(seance), par=None)
        return seance


class CompetenceForm(forms.ModelForm):
    class Meta:
        model = Competence
        fields = ["code", "libelle", "niveau_vise"]

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        if Competence.objects.filter(module_id=self.instance.module_id, code=code).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Ce code existe déjà dans le module.")
        return code

    def clean_niveau_vise(self):
        n = self.cleaned_data["niveau_vise"]
        if not 1 <= n <= 4:
            raise forms.ValidationError("Niveau entre 1 et 4.")
        return n


class IndisponibiliteForm(forms.ModelForm):
    class Meta:
        model = Indisponibilite
        fields = ["date_debut", "date_fin", "motif", "promotion"]
        widgets = {"date_debut": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "date_fin": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}
        labels = {"date_debut": "Du", "date_fin": "Au (optionnel)", "promotion": "Promotion (vide = toutes)"}

    def clean(self):
        d = super().clean()
        if d.get("date_fin") and d.get("date_debut") and d["date_fin"] < d["date_debut"]:
            self.add_error("date_fin", "La date de fin précède la date de début.")
        return d


# ---------- Quiz ----------
from django.forms import inlineformset_factory  # noqa: E402
from apps.evaluation.models import Choix, Question, Quiz  # noqa: E402


class _ModuleChoix(forms.ModelChoiceField):
    def label_from_instance(self, m):
        return f"{m.formation.titre} · {m.code} - {m.titre}"


class QuizForm(forms.ModelForm):
    module = _ModuleChoix(queryset=Module.objects.select_related("formation")
                          .order_by("formation__titre", "ordre"))

    class Meta:
        model = Quiz
        fields = ["module", "titre", "bareme"]
        labels = {"bareme": "Barème"}


AIDE_TYPES = {
    "qcm": "Coche la ou les bonnes réponses (plusieurs cochées = QCM à réponses multiples).",
    "vf": "Deux réponses « Vrai » et « Faux », une seule cochée comme correcte.",
    "court": "Réponses acceptées séparées par « | » (ex. : 8 | huit). Casse ignorée.",
    "num": "Valeur attendue, avec tolérance optionnelle : « 5000:1500 » accepte 3500 à 6500.",
    "appariement": "Une ligne par paire, au format « élément -> correspondance ».",
}


class QuestionForm(forms.ModelForm):
    class Meta:
        model = Question
        fields = ["intitule", "type", "reponse_courte", "categorie"]
        labels = {"intitule": "Énoncé", "reponse_courte": "Réponse attendue (réponse courte / numérique)",
                  "categorie": "Catégorie (optionnel)"}
        widgets = {"intitule": forms.Textarea(attrs={"rows": 3})}


def choix_formset(question):
    """Réponses proposées : lignes ajoutées et retirées à la volée (partials/choix_ligne.html, js/choix.js) ;
    deux lignes vides pour commencer une question sans réponses."""
    extra = 0 if question.pk and question.choix.exists() else 2
    return inlineformset_factory(
        Question, Choix, fields=["texte", "correct"], extra=extra, can_delete=True,
        labels={"texte": "Réponse", "correct": "Correcte"},
        widgets={"texte": forms.TextInput(attrs={"placeholder": "Saisis une réponse", "aria-label": "Réponse"}),
                 "correct": forms.CheckboxInput(attrs={"aria-label": "Réponse correcte"})})


def verifier_question(type_q, reponse, choix):
    """Cohérence question/réponses. `choix` = [(texte, correct)] non supprimés. Retourne des erreurs."""
    erreurs = []
    if type_q in ("qcm", "vf"):
        if len(choix) < 2:
            erreurs.append("Il faut au moins deux réponses proposées.")
        nb_ok = sum(1 for _, ok in choix if ok)
        if nb_ok == 0:
            erreurs.append("Coche au moins une réponse correcte.")
        if type_q == "vf" and (len(choix) != 2 or nb_ok != 1):
            erreurs.append("Vrai/Faux : exactement deux réponses dont une seule correcte.")
    elif type_q == "appariement":
        if len(choix) < 2:
            erreurs.append("Il faut au moins deux paires.")
        if any("->" not in t for t, _ in choix):
            erreurs.append("Chaque paire doit être au format « élément -> correspondance ».")
    elif type_q == "court":
        if not [a for a in reponse.split("|") if a.strip()]:
            erreurs.append("Indique au moins une réponse acceptée.")
    elif type_q == "num":
        try:
            [float(x.replace(",", ".")) for x in reponse.split(":")[:2]]
            if not reponse.strip():
                raise ValueError
        except ValueError:
            erreurs.append("Réponse numérique attendue, ex. « 12.5 » ou « 5000:1500 ».")
    return erreurs


class GiftForm(forms.Form):
    fichier = forms.FileField(label="Fichier GIFT (.gift ou .txt)")
    remplacer = forms.BooleanField(label="Remplacer les questions existantes", required=False)

    def clean_fichier(self):
        f = self.cleaned_data["fichier"]
        if not f.name.lower().endswith((".gift", ".txt")):
            raise forms.ValidationError("Format attendu : .gift ou .txt")
        if f.size > 2 * 1024 * 1024:
            raise forms.ValidationError("Fichier trop volumineux (2 Mo max).")
        try:
            self.texte = f.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise forms.ValidationError("Le fichier doit être encodé en UTF-8.")
        return f


class _LignesFormSet(forms.BaseInlineFormSet):
    def lignes(self):
        """Formulaires conservés (remplis et non supprimés)."""
        return [f for f in self.forms if f.has_changed() or f.instance.pk
                if not (self.can_delete and self._should_delete_form(f))]


class _CriteresFormSet(_LignesFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        for f in self.forms:
            if self._should_delete_form(f) and f.instance.pk and f.instance.notes.exists():
                raise forms.ValidationError(f"« {f.instance.libelle} » a déjà des notes : renomme-le plutôt que de le retirer.")
        lignes = self.lignes()
        total = sum(f.cleaned_data.get("poids") or 0 for f in lignes)
        if lignes and total != 100:
            raise forms.ValidationError(f"Les poids des critères doivent totaliser 100 % (ici {total} %).")


PrerequisFormSet = inlineformset_factory(
    Formation, PrerequisFormation, formset=_LignesFormSet, fields=["libelle", "obligatoire", "justificatif", "aide", "ordre"],
    extra=3, can_delete=True, labels={"libelle": "Prérequis", "obligatoire": "Obligatoire", "justificatif": "Preuve",
                                      "aide": "Comment le remplir"})
CriteresFormSet = inlineformset_factory(
    Formation, CritereEvaluation, formset=_CriteresFormSet, fields=["libelle", "poids", "ordre"],
    extra=3, can_delete=True, labels={"libelle": "Critère", "poids": "Poids (%)"})


class ImportClasseurForm(forms.Form):
    fichier = forms.FileField(label="Classeur Excel (.xlsx)",
                              widget=forms.ClearableFileInput(attrs={"accept": ".xlsx"}))
    retirer = forms.BooleanField(
        label="Retirer ce qui n'est plus dans le classeur", required=False,
        help_text="Séances, compétences, prérequis et critères absents du fichier sont supprimés, sauf s'ils "
                  "portent déjà des données d'apprenants. Décoché : le classeur ne fait qu'ajouter et modifier.")

    def clean_fichier(self):
        from .classeur import TAILLE_MAX
        f = self.cleaned_data["fichier"]
        if not f.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("Format attendu : classeur Excel .xlsx (Fichier › Enregistrer sous › .xlsx).")
        if f.size > TAILLE_MAX:
            raise forms.ValidationError("Fichier trop volumineux (2 Mo max).")
        return f


class ImportExercicesForm(ImportClasseurForm):
    retirer = forms.BooleanField(
        label="Retirer ce qui n'est plus dans le classeur", required=False,
        help_text="Exercices et questions absents du fichier sont supprimés, sauf un exercice déjà planifié ou "
                  "auquel des apprenants ont répondu. Décoché : le classeur ne fait qu'ajouter et modifier.")
